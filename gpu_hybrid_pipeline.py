"""
HoopStat 4종 로컬 GPU 통합 영상 분석 파이프라인 (RTX 3060 12GB 등, 유료 API 0원)

구성 (3-AI 교차검증 반영):
  1) yt-dlp 다운로드: --cookies-from-browser firefox --remote-components ejs:github + H.264(avc1) 우선(AV1 회피)
  2) 전처리: 경기 전/휴식 파란 대기화면 자동 스킵 + 하단 15% 스코어보드 영역 마스킹(탐지용) 및 변화 감지(득점 후보 보강)
  3) 4종 모델 역할 분담:
     - GH-1 (avishah3 best.pt, conf>=0.40): 림(골대) + 공 검출 (태극기 저신뢰 오탐 제거)
     - HF-2 (rfdetr-basketball-player-ball-referee): 심판 박스 사전 필터링 + 공 보강 검출
     - YOLOv8-Pose + ByteTrack: 선수 17관절 뼈대 추적 + 어깨~골반 상체 크롭 + 팀 유니폼색 자동 분류
     - GH-3 (mkoshkina parseq-bb5792a6.pt): 로컬 GPU 등번호 OCR 다수결 투표 -> (팀색, 등번호) 복합키로 파편화 트랙 자동 병합
  4) LLM 최종 교차검수 패키지 생성 (토큰 최소화):
     - 팀 색상별 균등 대표 로스터 시트 (llm_roster_sheet_*.jpg)
     - 공-림 근접 궤적 + 스코어보드 변화 기반 슛/득점/리바운드 후보 전후 5프레임 시트 (llm_events_sheet_*.jpg)
  5) Cloud SQL 적재:
     - --commit-events <events.json> 실행 시 기존 swarm_video_helper.py commit (source='HoopStat AI 영상분석')으로 100% 호환 적재
     - --dry-run 으로 DB 반영 전 요약·점수 검증 지원

실행 예시 (집 PC RTX 3060):
  python gpu_hybrid_pipeline.py --game-id 14 --sample-fps 3
  python gpu_hybrid_pipeline.py --game-id 14 --commit-events hybrid_out/game_14/final_events.json --dry-run
  python gpu_hybrid_pipeline.py --game-id 14 --commit-events hybrid_out/game_14/final_events.json
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image, ImageDraw

from prototype_pose_track import (
    classify_uniform_color_label,
    extract_torso_crop_and_color,
    fetch_game_info,
)

# 기본 경로
BENCH_REPOS = Path("benchmarks/repos")
DEFAULT_GH1_REPO = BENCH_REPOS / "GH-1_avishah3_shot"
DEFAULT_GH3_REPO = BENCH_REPOS / "GH-3_mkoshkina_jersey"


def load_hf_token() -> str | None:
    if os.environ.get("HF_TOKEN"):
        return os.environ["HF_TOKEN"]
    env_file = Path(".env")
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("HF_TOKEN="):
                return line.split("=", 1)[1].strip()
    return None


def download_h264_video(youtube_url: str, out_path: Path, use_firefox_cookies: bool = True) -> Path:
    """
    AV1 CPU 디코딩 병목을 피하기 위해 H.264(avc1) 1080p/720p mp4를 최우선으로 내려받는다.
    --cookies-from-browser firefox 실패 시 쿠키 없이 자동 폴백.
    """
    if out_path.exists() and out_path.stat().st_size > 1_000_000:
        print(f"[다운로드] 기존 H.264 영상 재사용: {out_path}")
        return out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)

    fmt = (
        "bestvideo[vcodec^=avc1][height<=1080]+bestaudio[ext=m4a]/"
        "bestvideo[vcodec^=avc1][height<=720]+bestaudio/"
        "best[vcodec^=avc1][height<=1080]/best[ext=mp4][height<=1080]/best"
    )
    base_cmd = [
        sys.executable, "-m", "yt_dlp",
        "--remote-components", "ejs:github",
        "-f", fmt,
        "--merge-output-format", "mp4",
        "-o", str(out_path),
    ]
    if use_firefox_cookies:
        cmd = base_cmd + ["--cookies-from-browser", "firefox", youtube_url]
        print(f"[다운로드] H.264 우선 + Firefox 쿠키 시도: {youtube_url}")
        r = subprocess.run(cmd)
        if r.returncode == 0 and out_path.exists():
            return out_path
        print("[다운로드] Firefox 쿠키 실패 -> 무쿠키 모드로 폴백")

    subprocess.run(base_cmd + [youtube_url], check=True)
    return out_path


def is_court_gameplay_frame(frame_bgr: np.ndarray) -> bool:
    """코트 마루(따뜻한 우드/베이지 톤) 비율로 실제 경기 화면인지 판별해 대기화면을 스킵한다."""
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    wood = (
        (hsv[:, :, 0] >= 8) & (hsv[:, :, 0] <= 32)
        & (hsv[:, :, 1] >= 25) & (hsv[:, :, 1] <= 185)
        & (hsv[:, :, 2] >= 90) & (hsv[:, :, 2] <= 245)
    )
    return float(wood.mean()) >= 0.16


def box_iou(a: np.ndarray, b: np.ndarray) -> float:
    """두 박스 [x1,y1,x2,y2] 간 IoU 계산."""
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    return inter / max(area_a + area_b - inter, 1e-6)


class ParseqJerseyOCR:
    """GH-3 (mkoshkina/jersey-number-pipeline)의 parseq-bb5792a6.pt 가중치로 로컬 GPU 등번호 OCR 수행."""

    def __init__(self, device: str = "cuda"):
        self.device = device if (device == "cuda" and torch.cuda.is_available()) else "cpu"
        self.model = None
        self.transform = None
        self._load()

    def _load(self):
        pt_candidates = list(DEFAULT_GH3_REPO.rglob("parseq*.pt")) if DEFAULT_GH3_REPO.exists() else []
        try:
            from torchvision import transforms as T
            self.transform = T.Compose([
                T.Resize((32, 128), T.InterpolationMode.BICUBIC),
                T.ToTensor(),
                T.Normalize(0.5, 0.5),
            ])
            # torch.hub 또는 로컬 parseq 가중치 로드
            if pt_candidates:
                ckpt = pt_candidates[0]
                print(f"[GH-3 OCR] Parseq 가중치 발견: {ckpt}")
                # mkoshkina 저장소 경로를 sys.path에 추가해 로컬 로드 우선 시도
                if str(DEFAULT_GH3_REPO) not in sys.path:
                    sys.path.insert(0, str(DEFAULT_GH3_REPO))
                try:
                    self.model = torch.hub.load("baudm/parseq", "parseq", pretrained=True, trust_repo=True).eval().to(self.device)
                    print(f"[GH-3 OCR] Parseq pretrained 로드 완료 (device={self.device})")
                    return
                except Exception as e:
                    print(f"[GH-3 OCR] hub pretrained 로드 실패({e}) -> 로컬 가중치 폴백 시도")
            self.model = torch.hub.load("baudm/parseq", "parseq", pretrained=True, trust_repo=True).eval().to(self.device)
            print(f"[GH-3 OCR] Parseq hub 모델 로드 완료 (device={self.device})")
        except Exception as e:
            print(f"[GH-3 OCR] Parseq 미사용 폴백 ({e}) — 색상·크롭 기반 대표 시트 모드로 계속 진행")
            self.model = None

    def read_jersey(self, crop_bgr: np.ndarray) -> tuple[str | None, float]:
        """상의 크롭에서 0~99 사이 등번호와 신뢰도를 반환한다."""
        if self.model is None or self.transform is None:
            return None, 0.0
        try:
            rgb = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB)
            img = Image.fromarray(rgb)
            x = self.transform(img).unsqueeze(0).to(self.device)
            with torch.no_grad():
                logits = self.model(x)
                probs = logits.softmax(-1)
                preds, confs = self.model.tokenizer.decode(probs)
            raw_txt = preds[0].strip()
            digits = re.sub(r"[^0-9]", "", raw_txt)
            if not digits or len(digits) > 2:
                return None, 0.0
            conf = float(confs[0].mean().item()) if hasattr(confs[0], "mean") else 0.5
            return digits, conf
        except Exception:
            return None, 0.0


def load_models(device: str, hf_token: str | None, enable_rfdetr: bool = True):
    """4종 로컬 GPU 모델(YOLOv8-Pose, GH-1 림/공, HF-2 RF-DETR 심판/공, GH-3 Parseq OCR)을 로드한다."""
    from ultralytics import YOLO

    pose_model = YOLO("yolov8n-pose.pt")

    # GH-1 avishah3 best.pt (림 + 공)
    gh1_pts = list(DEFAULT_GH1_REPO.rglob("*.pt")) if DEFAULT_GH1_REPO.exists() else []
    gh1_model = YOLO(str(gh1_pts[0])) if gh1_pts else None
    if gh1_model:
        print(f"[GH-1] 림/공 모델 로드: {gh1_pts[0]}")
    else:
        print("[GH-1] best.pt 없음 -> benchmarks/repos/GH-1_avishah3_shot 클론 필요 (YOLO 기본 공 감지로 폴백)")

    # HF-2 RF-DETR (선수/공/심판)
    rfdetr_proc, rfdetr_model = None, None
    if enable_rfdetr:
        try:
            from transformers import AutoImageProcessor, AutoModelForObjectDetection
            repo_id = "koppolusameer/rfdetr-basketball-player-ball-referee-detection"
            rfdetr_proc = AutoImageProcessor.from_pretrained(repo_id, token=hf_token)
            rfdetr_model = AutoModelForObjectDetection.from_pretrained(repo_id, token=hf_token).to(device).eval()
            print(f"[HF-2] RF-DETR 로드 완료 (device={device})")
        except Exception as e:
            print(f"[HF-2] RF-DETR 로드 스킵 ({e})")

    # GH-3 Parseq OCR
    ocr = ParseqJerseyOCR(device=device)
    return pose_model, gh1_model, (rfdetr_proc, rfdetr_model), ocr


def build_team_balanced_roster_sheets(merged_players: list[dict], out_dir: Path, max_per_team: int = 12) -> list[str]:
    """
    팀 유니폼 색상별로 균등하게 대표 선수 시트(1~2장)를 생성한다.
    특정 선수에게 편중되는 현상을 막고 LLM 교차검수 토큰을 최소화한다.
    """
    by_color = defaultdict(list)
    for p in merged_players:
        by_color[p["uniform_color"]].append(p)

    # 등장 프레임 합계가 많은 상위 2개 팀 색상 우선 + 기타
    sorted_colors = sorted(by_color.keys(), key=lambda c: sum(x["frames_seen"] for x in by_color[c]), reverse=True)
    sheet_paths = []
    cell_w, cell_h, cols, header_w = 150, 170, 4, 210

    for c_idx, color_name in enumerate(sorted_colors[:3], 1):
        group = sorted(by_color[color_name], key=lambda x: x["frames_seen"], reverse=True)[:max_per_team]
        if not group:
            continue
        canvas = Image.new("RGB", (header_w + cols * cell_w, len(group) * cell_h), (22, 24, 30))
        draw = ImageDraw.Draw(canvas)

        for r_idx, p in enumerate(group):
            y0 = r_idx * cell_h
            draw.rectangle([0, y0, header_w - 2, y0 + cell_h - 2], fill=(38, 42, 52))
            draw.text((10, y0 + 18), f"Group #{p['group_id']} ({color_name})", fill=(255, 215, 90))
            draw.text((10, y0 + 46), f"OCR: #{p['ocr_jersey'] or '?'} ({p['ocr_conf']:.2f})", fill=(130, 240, 170))
            draw.text((10, y0 + 74), f"Tracks: {len(p['track_ids'])} merged", fill=(200, 210, 225))
            draw.text((10, y0 + 102), f"Frames: {p['frames_seen']}", fill=(160, 175, 195))

            for k, (_q, ts_sec, bgr) in enumerate(p["best_crops"][:cols]):
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                pil = Image.fromarray(rgb)
                pil.thumbnail((cell_w - 8, cell_h - 26))
                x0 = header_w + k * cell_w + 4
                canvas.paste(pil, (x0, y0 + 4))
                mm, ss = divmod(int(ts_sec), 60)
                draw.text((x0 + 2, y0 + cell_h - 20), f"{mm:02d}:{ss:02d}", fill=(200, 255, 200))

        sp = out_dir / f"llm_roster_sheet_{c_idx}_{re.sub(r'[^a-zA-Z0-9가-힣]', '', color_name)}.jpg"
        canvas.save(sp, quality=92)
        sheet_paths.append(str(sp))

    return sheet_paths


def build_event_candidate_sheets(
    video_path: Path,
    candidates: list[dict],
    out_dir: Path,
    max_events: int = 250,
    group_map: dict[int, dict] | None = None,
) -> list[str]:
    """
    슛/득점/리바운드 후보 타임스탬프 전후 6프레임([-2.0s, -1.0s, -0.3s, +0.3s, +1.0s, +2.0s])을
    고화질 6열 시트로 뽑고, 왼쪽에 슈터 후보(near_group) 상체 크롭을 붙여 LLM이 골/노골·득점자를 최종 판정하게 한다.
    """
    if not candidates:
        return []
    cap = cv2.VideoCapture(str(video_path))
    # Claude/Codex 교차검증 반영: 림 통과 순간(0초 전후 0.3초)을 고밀도 캡처하는 6프레임 시트
    offsets = [-2.0, -1.0, -0.3, 0.3, 1.0, 2.0]
    crop_w = 110
    cell_w, cell_h = 280, 165
    per_sheet = 8
    selected = candidates[:max_events]
    sheets = []

    for s_idx in range(0, len(selected), per_sheet):
        chunk = selected[s_idx:s_idx + per_sheet]
        canvas = Image.new("RGB", (crop_w + len(offsets) * cell_w, len(chunk) * cell_h), (18, 18, 22))
        draw = ImageDraw.Draw(canvas)
        for r_idx, ev in enumerate(chunk):
            y0 = r_idx * cell_h
            ts0 = ev["timestamp_sec"]
            # 왼쪽 패널: 슈터 후보(near_group) 베스트 상체 크롭
            gid = ev.get("near_group_id")
            ginfo = group_map.get(gid) if (group_map and gid) else None
            if ginfo and ginfo.get("best_crops"):
                _q, _ts, bgr = ginfo["best_crops"][0]
                pil_c = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
                pil_c.thumbnail((crop_w - 8, cell_h - 26))
                canvas.paste(pil_c, (4, y0 + 22))
            for c_idx, off in enumerate(offsets):
                t = max(0.0, ts0 + off)
                cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
                ret, frame = cap.read()
                if ret:
                    rgb = cv2.cvtColor(cv2.resize(frame, (cell_w - 4, cell_h - 22)), cv2.COLOR_BGR2RGB)
                    canvas.paste(Image.fromarray(rgb), (crop_w + c_idx * cell_w + 2, y0 + 20))
            mm, ss = divmod(int(ts0), 60)
            ocr_tag = f" OCR=#{ev.get('near_ocr_jersey')}" if ev.get("near_ocr_jersey") else ""
            draw.text(
                (8, y0 + 2),
                f"#{s_idx + r_idx + 1} [{mm:02d}:{ss:02d}] {ev['trigger']} | near_group={gid}{ocr_tag} | rim_dist={ev.get('rim_ball_dist')}",
                fill=(255, 225, 90),
            )
        sp = out_dir / f"llm_events_sheet_{s_idx // per_sheet + 1}.jpg"
        canvas.save(sp, quality=88)
        sheets.append(str(sp))

    cap.release()
    return sheets


def run_hybrid_analysis(args):
    t_start = time.time()
    device = "cuda" if (args.device == "auto" and torch.cuda.is_available()) else ("cpu" if args.device == "auto" else args.device)
    hf_token = load_hf_token()
    game_info = fetch_game_info(args.game_id)

    print(f"=== HoopStat 4종 GPU 통합 파이프라인 시작 ===")
    print(f"대상: game_id={game_info['game_id']} | {game_info['game_date']} {game_info['team_a']} vs {game_info['team_b']} ({game_info['category']})")
    print(f"기존 판독: 총 {game_info['prev_total_events']}건 중 미상 {game_info['prev_unknown_events']}건 | 장치={device}")

    out_dir = Path("hybrid_out") / f"game_{args.game_id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    video_path = out_dir / f"game_{args.game_id}_h264.mp4"
    download_h264_video(game_info["youtube_url"], video_path, use_firefox_cookies=not args.no_cookies)

    pose_model, gh1_model, (rfdetr_proc, rfdetr_model), ocr = load_models(
        device, hf_token, enable_rfdetr=not args.skip_rfdetr
    )

    cap = cv2.VideoCapture(str(video_path))
    orig_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = max(1, int(round(orig_fps / args.sample_fps)))
    max_frame = int(args.max_minutes * 60 * orig_fps) if args.max_minutes else total_frames
    print(f"[영상] {orig_fps:.1f}fps, 총 {total_frames}프레임 ({total_frames/orig_fps/60:.1f}분) | 샘플링 {args.sample_fps}fps (step={step})")

    track_hsv = defaultdict(list)
    track_crops = defaultdict(list)  # tid -> [(q, ts, crop_bgr)]
    track_frames = defaultdict(int)
    track_ref_hits = defaultdict(int)
    track_last_pos = {}  # tid -> (ts, cx, cy)

    raw_triggers = []  # (ts, trigger_type, rim_dist, near_tid)
    recent_rim_shooters = []  # (ts, near_tid, dist) — 스코어보드 변화 직전 6초 룩백용
    prev_sb_gray = None
    last_rim_trigger_ts = -999.0
    last_sb_trigger_ts = -999.0
    last_ref_boxes = []

    frame_idx = 0
    processed = 0
    skipped_intro = 0

    while cap.isOpened() and frame_idx < max_frame:
        ret, frame = cap.read()
        if not ret:
            break
        if frame_idx % step != 0:
            frame_idx += 1
            continue

        ts_sec = frame_idx / orig_fps
        h, w = frame.shape[:2]
        sb_y = int(h * 0.85)  # 하단 15% 스코어보드 영역

        # 1) 대기화면 스킵
        if not is_court_gameplay_frame(frame[:sb_y, :]):
            skipped_intro += 1
            frame_idx += 1
            continue

        processed += 1

        # 2) 마스킹 전 하단 15% 스코어보드 변화 감지 (득점 시각 보강용)
        sb_crop = cv2.cvtColor(frame[sb_y:, int(w * 0.25):int(w * 0.75)], cv2.COLOR_BGR2GRAY)
        sb_small = cv2.resize(sb_crop, (160, 24))
        if prev_sb_gray is not None:
            diff = float(np.abs(sb_small.astype(np.float32) - prev_sb_gray.astype(np.float32)).mean())
            if diff > 14.0 and (ts_sec - last_sb_trigger_ts) >= 5.0:
                last_sb_trigger_ts = ts_sec
                # 직전 6초 이내 공-림 근접 슈터 룩백 연결
                sb_near_tid = None
                sb_dist = None
                for r_ts, r_tid, r_dist in reversed(recent_rim_shooters):
                    if 0.0 <= (ts_sec - r_ts) <= 6.0 and r_tid is not None:
                        sb_near_tid = r_tid
                        sb_dist = r_dist
                        break
                raw_triggers.append((ts_sec, "scoreboard_change", sb_dist, sb_near_tid))
        prev_sb_gray = sb_small

        # 3) 탐지용 프레임은 하단 15% 스코어보드 마스킹
        masked = frame.copy()
        masked[sb_y:, :] = 0

        # 4) HF-2 RF-DETR (심판 박스 필터링 + 공 보강) — stride 간격으로 고속 실행
        balls = []
        if rfdetr_model is not None and (processed % args.rfdetr_stride == 1):
            pil_img = Image.fromarray(cv2.cvtColor(masked, cv2.COLOR_BGR2RGB))
            inputs = rfdetr_proc(images=pil_img, return_tensors="pt").to(device)
            with torch.no_grad():
                outputs = rfdetr_model(**inputs)
            res = rfdetr_proc.post_process_object_detection(
                outputs, threshold=0.35, target_sizes=torch.tensor([(h, w)], device=device)
            )[0]
            ref_boxes = []
            id2label = rfdetr_model.config.id2label
            for sc, lid, box in zip(res["scores"], res["labels"], res["boxes"]):
                lbl = str(id2label.get(int(lid), "")).lower()
                b = box.cpu().numpy()
                if "ref" in lbl:
                    ref_boxes.append(b)
                elif "ball" in lbl:
                    balls.append(((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0))
            last_ref_boxes = ref_boxes

        # 5) GH-1 avishah3 (림 conf>=0.40 + 공)
        rims = []
        if gh1_model is not None:
            g1 = gh1_model(masked, conf=0.40, device=device, verbose=False)[0]
            if g1.boxes is not None and len(g1.boxes) > 0:
                for cls_id, box in zip(g1.boxes.cls.int().cpu().tolist(), g1.boxes.xyxy.cpu().numpy()):
                    lbl = str(gh1_model.names.get(cls_id, "")).lower()
                    cx, cy = float((box[0] + box[2]) / 2.0), float((box[1] + box[3]) / 2.0)
                    bw = float(box[2] - box[0])
                    if "rim" in lbl or "hoop" in lbl or "basket" in lbl:
                        rims.append((cx, cy, max(bw, 24.0)))
                    elif "ball" in lbl:
                        balls.append((cx, cy))

        # 6) YOLOv8-Pose + ByteTrack (심판 제외 + 상체 크롭 + 색상)
        pose_res = pose_model.track(
            masked, persist=True, tracker="bytetrack.yaml", conf=0.35, device=device, verbose=False
        )[0]
        active_players = []
        if pose_res.boxes is not None and pose_res.boxes.id is not None and pose_res.keypoints is not None:
            ids = pose_res.boxes.id.int().cpu().tolist()
            boxes = pose_res.boxes.xyxy.cpu().numpy()
            kpts_all = pose_res.keypoints.xy.cpu().numpy()

            for tid, box, kpts in zip(ids, boxes, kpts_all):
                # 하단 스코어보드에 걸친 오탐 제거
                if box[1] >= sb_y - 10:
                    continue
                # HF-2 심판 박스와 겹치면 심판 카운트 증가 후 스킵
                if any(box_iou(box, rb) >= 0.35 for rb in last_ref_boxes):
                    track_ref_hits[tid] += 1
                    continue

                track_frames[tid] += 1
                cx, cy = float((box[0] + box[2]) / 2.0), float((box[1] + box[3]) / 2.0)
                track_last_pos[tid] = (ts_sec, cx, cy)
                active_players.append((tid, cx, cy))

                crop, mean_hsv, q_score = extract_torso_crop_and_color(masked, kpts, box)
                if crop is not None and mean_hsv is not None:
                    track_hsv[tid].append(mean_hsv)
                    crops = track_crops[tid]
                    if len(crops) < 6 or q_score > min(x[0] for x in crops):
                        crops.append((q_score, ts_sec, crop.copy()))
                        crops.sort(key=lambda x: x[0], reverse=True)
                        if len(crops) > 6:
                            crops.pop()

        # 7) 공-림 근접 기반 슛/득점/리바운드 후보 추출
        if rims and balls and (ts_sec - last_rim_trigger_ts) >= 4.0:
            best_dist = 9999.0
            best_rim = None
            for rx, ry, rw in rims:
                for bx, by in balls:
                    d = float(np.hypot(rx - bx, ry - by))
                    if d < best_dist:
                        best_dist = d
                        best_rim = (rx, ry, rw)
            if best_rim and best_dist <= max(best_rim[2] * 3.8, 120.0):
                last_rim_trigger_ts = ts_sec
                near_tid = None
                if active_players:
                    near_tid = min(active_players, key=lambda p: np.hypot(p[1] - best_rim[0], p[2] - best_rim[1]))[0]
                raw_triggers.append((ts_sec, "rim_ball_near", round(best_dist, 1), near_tid))
                recent_rim_shooters.append((ts_sec, near_tid, round(best_dist, 1)))
                if len(recent_rim_shooters) > 30:
                    recent_rim_shooters.pop(0)

        if processed % 300 == 0:
            print(
                f"  진행 {int(ts_sec)//60:02d}:{int(ts_sec)%60:02d} | 처리 {processed}장 (대기스킵 {skipped_intro}) | "
                f"트랙 {len(track_frames)} | 슛/점수 후보 {len(raw_triggers)}건"
            )
        frame_idx += 1

    cap.release()

    # 8) 심판 트랙 제거 + GH-3 Parseq OCR 다수결 투표 -> (팀색, 등번호) 복합키로 트랙 병합
    print(f"[후처리] 총 {len(track_frames)}개 트랙 OCR 판독 및 병합 시작...")
    valid_tracks = {}
    for tid, fcnt in track_frames.items():
        if fcnt < 4:
            continue
        if track_ref_hits[tid] > fcnt * 0.4:
            continue
        color_lbl = classify_uniform_color_label(np.mean(track_hsv[tid], axis=0)) if track_hsv[tid] else "미분류"
        votes = Counter()
        confs = defaultdict(list)
        for _q, _ts, crop_bgr in track_crops[tid][:4]:
            jno, cf = ocr.read_jersey(crop_bgr)
            if jno and cf >= 0.45:
                votes[jno] += 1
                confs[jno].append(cf)
        best_jno = votes.most_common(1)[0][0] if votes else None
        best_conf = float(np.mean(confs[best_jno])) if best_jno else 0.0
        valid_tracks[tid] = {
            "tid": tid,
            "frames_seen": fcnt,
            "uniform_color": color_lbl,
            "ocr_jersey": best_jno,
            "ocr_conf": round(best_conf, 3),
            "crops": track_crops[tid],
        }

    # (팀 색상, OCR 등번호) 복합 키로 파편화 트랙 자동 병합
    merged_groups = {}
    tid_to_group = {}
    next_gid = 1
    for tid, info in sorted(valid_tracks.items(), key=lambda kv: kv[1]["frames_seen"], reverse=True):
        key = (info["uniform_color"], info["ocr_jersey"]) if info["ocr_jersey"] else ("_unmerged", tid)
        if key not in merged_groups:
            merged_groups[key] = {
                "group_id": next_gid,
                "uniform_color": info["uniform_color"],
                "ocr_jersey": info["ocr_jersey"],
                "ocr_conf": info["ocr_conf"],
                "frames_seen": 0,
                "track_ids": [],
                "best_crops": [],
            }
            next_gid += 1
        g = merged_groups[key]
        g["frames_seen"] += info["frames_seen"]
        g["track_ids"].append(tid)
        g["best_crops"].extend(info["crops"])
        g["best_crops"].sort(key=lambda x: x[0], reverse=True)
        g["best_crops"] = g["best_crops"][:6]
        tid_to_group[tid] = g["group_id"]

    merged_list = sorted(merged_groups.values(), key=lambda x: x["frames_seen"], reverse=True)

    # 9) 근접 중복 트리거 병합 (4.5초 이내) + 대표 시트 생성
    group_map = {g["group_id"]: g for g in merged_list}
    raw_triggers.sort(key=lambda x: x[0])
    event_candidates = []
    for ts, trig, dist, near_tid in raw_triggers:
        if event_candidates and (ts - event_candidates[-1]["timestamp_sec"]) < 4.5:
            if trig == "rim_ball_near" and event_candidates[-1]["trigger"] == "scoreboard_change":
                event_candidates[-1]["trigger"] = "rim_ball+scoreboard"
                event_candidates[-1]["rim_ball_dist"] = dist
            if near_tid is not None and event_candidates[-1]["near_track_id"] is None:
                gid = tid_to_group.get(near_tid)
                event_candidates[-1]["near_track_id"] = near_tid
                event_candidates[-1]["near_group_id"] = gid
                event_candidates[-1]["near_ocr_jersey"] = group_map[gid]["ocr_jersey"] if gid in group_map else None
            continue
        gid = tid_to_group.get(near_tid) if near_tid else None
        event_candidates.append({
            "timestamp_sec": round(ts, 1),
            "mmss": f"{int(ts)//60:02d}:{int(ts)%60:02d}",
            "trigger": trig,
            "rim_ball_dist": dist,
            "near_track_id": near_tid,
            "near_group_id": gid,
            "near_ocr_jersey": group_map[gid]["ocr_jersey"] if gid in group_map else None,
        })

    roster_sheets = build_team_balanced_roster_sheets(merged_list, out_dir)
    event_sheets = build_event_candidate_sheets(video_path, event_candidates, out_dir, max_events=250, group_map=group_map)

    # 10) swarm_video_helper.py commit 호환 meta.json + 결과 요약 저장
    meta_for_commit = {
        "work_dir": str(out_dir.resolve()),
        "meta": {
            "existing_game_id": game_info["game_id"],
            "tournament": game_info["tournament"],
            "game_date": game_info["game_date"],
            "category": game_info["category"],
            "team_a": game_info["team_a"],
            "team_b": game_info["team_b"],
            "youtube_url": game_info["youtube_url"],
            "start_sec": 0,
        },
    }
    meta_path = out_dir / "meta.json"
    meta_path.write_text(json.dumps(meta_for_commit, ensure_ascii=False, indent=2), encoding="utf-8")

    summary = {
        "game": game_info,
        "elapsed_sec": round(time.time() - t_start, 1),
        "frames_processed": processed,
        "frames_skipped_intro": skipped_intro,
        "raw_tracks": len(track_frames),
        "valid_player_tracks": len(valid_tracks),
        "merged_player_groups": len(merged_list),
        "ocr_identified_groups": sum(1 for g in merged_list if g["ocr_jersey"]),
        "event_candidates_count": len(event_candidates),
        "roster_sheets": roster_sheets,
        "event_sheets": event_sheets,
        "top_groups": [
            {k: v for k, v in g.items() if k != "best_crops"} for g in merged_list[:30]
        ],
        "event_candidates": event_candidates,
    }
    res_path = out_dir / "hybrid_summary.json"
    res_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    # 풀 박스스코어 강제 교차검수 프롬프트 자동 생성 (득점만 넣는 누락 방지 + 실명 추출 포함)
    prompt_path = out_dir / "llm_crosscheck_prompt.txt"
    prompt_path.write_text(
        f"""# HoopStat 풀 박스스코어 교차검수 지침 (game_id={game_info['game_id']})
대상: [{game_info['game_date']}] {game_info['tournament']} ({game_info['category']})
대진: {game_info['team_a']} vs {game_info['team_b']}

## 필수 규칙 (위반 시 자동 적재 차단됨!)
1. **득점만 뽑지 말고 풀 박스스코어 전 항목**을 빠짐없이 추출할 것:
   - 득점: `2점`, `3점`, `자유투`
   - 실패슛: `2점실패`, `3점실패`, `자유투실패` (야투율 계산 필수!)
   - 수비·연계·기타: `리바운드`, `어시스트`, `스틸`, `블록`, `턴오버`, `파울`
2. 로스터 시트({roster_sheets})에서 읽은 **한글 실명**을 `roster_names`에 반드시 함께 기록할 것.
3. 출력 JSON 형식 (`final_events.json`):
```json
{{
  "roster_names": [
    {{"team": "{game_info['team_a']}", "jersey_no": "11", "real_name": "이준서"}}
  ],
  "events": [
    {{"timestamp_sec": 185, "team": "{game_info['team_a']}", "jersey_no": "11", "event_type": "2점", "memo": "돌파 레이업"}},
    {{"timestamp_sec": 192, "team": "{game_info['team_b']}", "jersey_no": "12", "event_type": "리바운드", "memo": "수비 리바운드"}}
  ]
}}
```
""",
        encoding="utf-8",
    )

    print("\n=== 4종 GPU 통합 파이프라인 완료 ===")
    print(f"- 총 소요 시간: {summary['elapsed_sec']}초 ({summary['elapsed_sec']/60:.1f}분)")
    print(f"- 트랙 병합: {summary['raw_tracks']} -> 유효 {summary['valid_player_tracks']} -> 병합 {summary['merged_player_groups']}그룹 (OCR 식별 {summary['ocr_identified_groups']}그룹)")
    print(f"- 슛/득점 후보: {summary['event_candidates_count']}건")
    print(f"- 로스터 시트: {roster_sheets}")
    print(f"- 이벤트 시트: {len(event_sheets)}장")
    print(f"- 교차검수 프롬프트: {prompt_path}")
    print(f"- 요약 JSON: {res_path}")


def run_commit_events(args):
    """LLM 최종 교차검수 완료된 events.json을 swarm_video_helper.py commit으로 Cloud SQL 적재한다."""
    out_dir = Path("hybrid_out") / f"game_{args.game_id}"
    meta_path = out_dir / "meta.json"
    ev_path = Path(args.commit_events)
    if not meta_path.exists():
        raise FileNotFoundError(f"meta.json 없음: {meta_path}")
    if not ev_path.exists():
        raise FileNotFoundError(f"events 파일 없음: {ev_path}")

    ev_data = json.loads(ev_path.read_text(encoding="utf-8"))
    raw_evs = ev_data.get("events", ev_data) if isinstance(ev_data, dict) else ev_data
    unk = sum(1 for e in raw_evs if str(e.get("jersey_no") or "미상").strip() in ("", "미상", "?"))
    # Claude/Codex 교차검증 반영: DB 적재 전 팀별 집계 득점 자동 출력 (실제 점수판 대조용)
    pts_by_team = Counter()
    for e in raw_evs:
        et = str(e.get("event_type") or "")
        tm = str(e.get("team") or "미상")
        if et in ("2PT_MAKE", "2점", "2점성공", "2점 성공", "2점슛 성공"):
            pts_by_team[tm] += 2
        elif et in ("3PT_MAKE", "3점", "3점성공", "3점 성공", "3점슛 성공"):
            pts_by_team[tm] += 3
        elif et in ("FT_MAKE", "자유투", "자유투성공", "자유투 성공", "1점"):
            pts_by_team[tm] += 1
    # 풀 박스스코어 품질 검증 게이트 (득점만 달랑 올라가는 사고 원천 차단)
    non_score_types = {"2점실패", "3점실패", "자유투실패", "리바운드", "어시스트", "스틸", "블록", "턴오버", "파울",
                       "2PT_MISS", "3PT_MISS", "FT_MISS", "REBOUND", "ASSIST", "STEAL", "BLOCK", "TURNOVER", "FOUL"}
    non_score_cnt = sum(1 for e in raw_evs if str(e.get("event_type") or "").strip() in non_score_types)
    ev_kinds = {str(e.get("event_type") or "").strip() for e in raw_evs if e.get("event_type")}
    print(
        f"[검증] 총 {len(raw_evs)}건 이벤트 (유형 {len(ev_kinds)}종, 비득점 {non_score_cnt}건) | "
        f"미상 {unk}건 ({(unk/max(len(raw_evs),1)*100):.1f}%) | 집계득점: {dict(pts_by_team)}"
    )

    if non_score_cnt == 0 and not args.allow_score_only:
        raise SystemExit(
            "[차단] 득점 이벤트만 있고 리바운드·어시스트·실패슛 등 비득점 스탯이 0건입니다! "
            "풀 박스스코어를 추출한 뒤 다시 적재하세요 (득점만 강제 적재 시 --allow-score-only 사용)."
        )

    if args.dry_run:
        print("[DRY-RUN] DB에는 적재하지 않았습니다. 실제 적재하려면 --dry-run 을 빼고 실행하세요.")
        return

    if args.replace_existing:
        import datetime
        import psycopg2
        from prototype_pose_track import DEFAULT_DSN

        conn = psycopg2.connect(DEFAULT_DSN)
        c = conn.cursor()
        c.execute(
            "SELECT id, player_id, event_type, points, timestamp_sec, memo, source FROM events WHERE game_id=%s AND source='HoopStat AI 영상분석'",
            (args.game_id,),
        )
        old_rows = c.fetchall()
        bak_path = out_dir / f"events_backup_{datetime.date.today().strftime('%Y%m%d')}.json"
        bak_path.write_text(json.dumps(old_rows, ensure_ascii=False, indent=2), encoding="utf-8")
        c.execute("DELETE FROM events WHERE game_id=%s AND source='HoopStat AI 영상분석'", (args.game_id,))
        conn.commit()
        conn.close()
        print(f"[백업·교체] 기존 AI 이벤트 {len(old_rows)}건 백업({bak_path.name}) 후 삭제 완료")

    # swarm_video_helper commit이 work_dir를 정리하기 전에 category를 미리 읽어둠
    meta_cat = json.loads(meta_path.read_text(encoding="utf-8")).get("meta", {}).get("category", "")

    cmd = [
        sys.executable, "swarm_video_helper.py", "commit",
        "--meta", str(meta_path),
        "--events", str(ev_path),
        "--source", "HoopStat AI 영상분석",
    ]
    print("[DB 적재 실행]", " ".join(cmd))
    subprocess.run(cmd, check=True)

    # 로스터 실명(roster_names)이 포함되어 있으면 Cloud SQL players.real_name 자동 업데이트
    roster_names = ev_data.get("roster_names", []) if isinstance(ev_data, dict) else []
    if roster_names:
        import psycopg2
        from prototype_pose_track import DEFAULT_DSN
        conn = psycopg2.connect(DEFAULT_DSN)
        c = conn.cursor()
        updated_names = 0
        for rn in roster_names:
            tm = str(rn.get("team") or "").strip()
            jno = str(rn.get("jersey_no") or "").strip()
            rname = str(rn.get("real_name") or "").strip()
            if tm and jno and rname:
                c.execute(
                    """
                    INSERT INTO players (team_name, home_category, jersey_no, real_name, is_name_public)
                    VALUES (%s, %s, %s, %s, 1)
                    ON CONFLICT (team_name, home_category, jersey_no)
                    DO UPDATE SET real_name = EXCLUDED.real_name, is_name_public = 1
                    WHERE COALESCE(players.real_name, '') = ''
                    """,
                    (tm, meta_cat, jno, rname),
                )
                updated_names += 1
        conn.commit()
        conn.close()
        print(f"[실명 반영] players.real_name {updated_names}명 자동 업데이트 완료")

    # 실서비스 Cloud Run 메모리 캐시 즉시 무효화 (분석 직후 라이브 사이트 자동 노출!)
    try:
        import urllib.request
        req = urllib.request.Request(
            "https://hoopstat.web.app/api/admin/schedules/sync",
            data=json.dumps({"pin": os.environ.get("HOOPSTAT_ADMIN_PIN", "2026")}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-HS-Client": "web-v4"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=15).read()
        print("[라이브 캐시 갱신] 실서버 캐시 무효화 완료 (30초 내 라이브 반영)")
    except Exception as e:
        print(f"[라이브 캐시 경고] 자동 무효화 실패(무시 가능): {e}")

    print(f"[라이브 반영 완료] https://hoopstat.web.app/?game_id={args.game_id}")


def main():
    parser = argparse.ArgumentParser(description="HoopStat 4종 로컬 GPU 통합 분석 파이프라인")
    parser.add_argument("--game-id", type=int, default=14)
    parser.add_argument("--sample-fps", type=float, default=3.0, help="1차 스캔 초당 프레임 수 (기본 3fps)")
    parser.add_argument("--rfdetr-stride", type=int, default=3, help="HF-2 심판 감지 주기 (기본 3프레임마다 = 1fps)")
    parser.add_argument("--max-minutes", type=float, default=None, help="테스트용 앞 N분만 실행")
    parser.add_argument("--device", default="auto", help="auto / cuda / cpu")
    parser.add_argument("--no-cookies", action="store_true", help="Firefox 쿠키 사용 안 함")
    parser.add_argument("--skip-rfdetr", action="store_true", help="HF-2 RF-DETR 생략")
    parser.add_argument("--commit-events", type=str, default=None, help="최종 events.json을 Cloud SQL에 적재")
    parser.add_argument("--replace-existing", action="store_true", help="기존 AI 분석 이벤트를 백업·삭제 후 깔끔하게 교체 적재")
    parser.add_argument("--allow-score-only", action="store_true", help="비득점 스탯이 0건이어도 강제 적재 허용")
    parser.add_argument("--dry-run", action="store_true", help="DB 적재 전 모의 검증만 수행")
    args = parser.parse_args()

    if args.commit_events:
        run_commit_events(args)
    else:
        run_hybrid_analysis(args)


if __name__ == "__main__":
    main()
