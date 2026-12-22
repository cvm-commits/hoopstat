"""
HoopStat 리깅(포즈 추정 + 선수 트래킹) + 유니폼 색상 + 공 감지 + LLM 교차검수 프로토타입

목적:
- 기존 AI 영상 분석에서 '미상'이 많이 발생한 경기(예: game_id=14, 성북삼성 vs 전주LG, 미상 156/156)를
  YOLOv8-Pose(17개 관절 뼈대) + ByteTrack(선수 ID 추적) + 공 감지로 먼저 분석한다.
- 각 트랙 ID별로 가장 선명한 상의(등번호) 크롭 이미지를 모은 시트를 만들어
  LLM(Claude/Codex/Gemini)이 "트랙 ID ↔ 팀·등번호"를 교차 검수할 수 있는 패키지를 생성한다.

실행 예시 (집 PC):
  pip install ultralytics opencv-python-headless numpy psycopg2-binary yt-dlp pillow
  python prototype_pose_track.py --game-id 14 --sample-fps 3 --max-minutes 10
  python prototype_pose_track.py --game-id 14 --sample-fps 5   # 전체 경기
"""

import argparse
import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

DEFAULT_DSN = os.environ.get(
    "DATABASE_URL",
    "postgresql://postgres:HoopStat2026!PgSql@8.230.7.212:5432/postgres?sslmode=require",
)


def fetch_game_info(game_id: int) -> dict:
    """Cloud SQL에서 대상 경기 정보와 기존 '미상' 이벤트 수를 조회한다."""
    import psycopg2

    conn = psycopg2.connect(DEFAULT_DSN)
    c = conn.cursor()
    c.execute(
        """
        SELECT g.id, g.game_date, g.category, g.tournament, g.team_a, g.team_b, g.youtube_url,
               count(e.id) AS total_ev,
               count(*) FILTER (
                   WHERE p.jersey_no::text IN ('미상','?','00','999','-1','')
                      OR p.jersey_no IS NULL OR e.player_id IS NULL
               ) AS unk_ev
        FROM games g
        LEFT JOIN events e ON e.game_id = g.id AND e.source = 'HoopStat AI 영상분석'
        LEFT JOIN players p ON p.id = e.player_id
        WHERE g.id = %s
        GROUP BY g.id, g.game_date, g.category, g.tournament, g.team_a, g.team_b, g.youtube_url
        """,
        (game_id,),
    )
    row = c.fetchone()
    conn.close()
    if not row:
        raise ValueError(f"game_id={game_id} 를 DB에서 찾을 수 없습니다.")
    return {
        "game_id": row[0],
        "game_date": str(row[1]),
        "category": row[2],
        "tournament": row[3],
        "team_a": row[4],
        "team_b": row[5],
        "youtube_url": row[6],
        "prev_total_events": row[7],
        "prev_unknown_events": row[8],
    }


def download_video(youtube_url: str, out_path: Path) -> Path:
    """yt-dlp로 720p~1080p 분석용 영상을 내려받는다."""
    if out_path.exists() and out_path.stat().st_size > 1_000_000:
        print(f"[다운로드] 기존 영상 재사용: {out_path}")
        return out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "-f", "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best",
        "--merge-output-format", "mp4",
        "-o", str(out_path),
        youtube_url,
    ]
    print(f"[다운로드] 시작: {youtube_url}")
    subprocess.run(cmd, check=True)
    return out_path


def extract_torso_crop_and_color(frame: np.ndarray, kpts: np.ndarray, box: np.ndarray):
    """
    뼈대(관절) 좌표에서 어깨(5,6)~골반(11,12) 사이의 상의(유니폼 몸통) 영역만 잘라낸다.
    배경 노이즈를 줄이고 등번호·유니폼 색상을 정확히 추출하기 위함.
    """
    h, w = frame.shape[:2]
    # COCO 17 관절: 5=왼어깨, 6=오른어깨, 11=왼골반, 12=오른골반
    torso_pts = kpts[[5, 6, 11, 12]]
    valid = torso_pts[(torso_pts[:, 0] > 1) & (torso_pts[:, 1] > 1)]

    if len(valid) >= 3:
        x1 = int(max(0, valid[:, 0].min() - 12))
        y1 = int(max(0, valid[:, 1].min() - 10))
        x2 = int(min(w, valid[:, 0].max() + 12))
        y2 = int(min(h, valid[:, 1].max() + 10))
    else:
        # 관절이 가려졌으면 박스 상반신 중앙으로 대체
        bx1, by1, bx2, by2 = map(int, box)
        bw, bh = bx2 - bx1, by2 - by1
        x1 = max(0, bx1 + int(bw * 0.15))
        x2 = min(w, bx2 - int(bw * 0.15))
        y1 = max(0, by1 + int(bh * 0.18))
        y2 = min(h, by1 + int(bh * 0.62))

    if x2 - x1 < 18 or y2 - y1 < 20:
        return None, None, 0.0

    crop = frame[y1:y2, x1:x2]
    # 선명도(Laplacian 분산) + 크기 점수로 등번호가 잘 보이는 프레임 선별
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    area_bonus = min((x2 - x1) * (y2 - y1) / 2500.0, 4.0)
    quality_score = sharpness * (0.5 + area_bonus)

    # 중앙 60% 영역의 HSV 평균으로 유니폼 색상 추출
    ch, cw = crop.shape[:2]
    inner = crop[int(ch * 0.2):int(ch * 0.8), int(cw * 0.2):int(cw * 0.8)]
    if inner.size == 0:
        inner = crop
    hsv = cv2.cvtColor(inner, cv2.COLOR_BGR2HSV)
    mean_hsv = hsv.reshape(-1, 3).mean(axis=0)
    return crop, mean_hsv, quality_score


def classify_uniform_color_label(mean_hsv: np.ndarray) -> str:
    """평균 HSV 값을 사람이 읽기 쉬운 유니폼 색상명으로 변환한다."""
    h, s, v = mean_hsv
    if v > 175 and s < 55:
        return "흰색/밝은색"
    if v < 65:
        return "검정/어두운색"
    if s < 45:
        return "회색"
    if h < 12 or h >= 165:
        return "빨강"
    if h < 25:
        return "주황"
    if h < 38:
        return "노랑"
    if h < 85:
        return "초록"
    if h < 130:
        return "파랑/남색"
    return "보라"


def is_shooting_pose(kpts: np.ndarray) -> bool:
    """손목(9,10) 중 하나라도 어깨(5,6)보다 뚜렷하게 위로 올라간 슛/리바운드 동작인지 판별한다."""
    l_sh, r_sh = kpts[5], kpts[6]
    l_wr, r_wr = kpts[9], kpts[10]
    sh_y = [p[1] for p in (l_sh, r_sh) if p[1] > 1]
    wr_y = [p[1] for p in (l_wr, r_wr) if p[1] > 1]
    if not sh_y or not wr_y:
        return False
    # 이미지 좌표는 위쪽이 0이므로, 손목 y가 어깨 y보다 작으면 팔이 위로 올라간 상태
    return min(wr_y) < (min(sh_y) - 18)


def save_track_gallery(track_best_crops: dict, track_colors: dict, out_dir: Path, top_n_tracks: int = 20):
    """
    LLM 교차검수용 시트 이미지를 생성한다.
    - 각 트랙 ID당 가장 선명한 상의(등번호) 크롭 4장을 가로로 배치
    - 상위 트랙들을 세로로 모아 1~2장의 고해상도 요약 이미지로 저장
    """
    # 등장 빈도(또는 베스트 크롭 보유 수)가 많은 핵심 선수 트랙 상위 선택
    ranked_tracks = sorted(
        track_best_crops.items(),
        key=lambda kv: (len(kv[1]), max(x[0] for x in kv[1])),
        reverse=True,
    )[:top_n_tracks]

    cell_w, cell_h = 160, 180
    cols = 4
    sheet_paths = []
    chunk_size = 10  # 시트 1장당 10명씩 배치해 LLM이 등번호를 크게 읽을 수 있게 함

    for s_idx in range(0, len(ranked_tracks), chunk_size):
        chunk = ranked_tracks[s_idx:s_idx + chunk_size]
        rows = len(chunk)
        header_w = 180
        canvas = Image.new("RGB", (header_w + cols * cell_w, rows * cell_h), (24, 24, 28))
        draw = ImageDraw.Draw(canvas)

        for r_idx, (tid, crops) in enumerate(chunk):
            y0 = r_idx * cell_h
            color_lbl = track_colors.get(tid, "미분류")
            draw.rectangle([0, y0, header_w - 2, y0 + cell_h - 2], fill=(38, 40, 48))
            draw.text((12, y0 + 24), f"Track #{tid}", fill=(255, 210, 80))
            draw.text((12, y0 + 54), f"Color: {color_lbl}", fill=(220, 220, 230))
            draw.text((12, y0 + 84), f"Best: {len(crops)} imgs", fill=(160, 180, 200))

            top_crops = sorted(crops, key=lambda x: x[0], reverse=True)[:cols]
            for c_idx, (_score, ts_sec, bgr_img) in enumerate(top_crops):
                rgb = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2RGB)
                pil_img = Image.fromarray(rgb)
                pil_img.thumbnail((cell_w - 8, cell_h - 26))
                x0 = header_w + c_idx * cell_w + 4
                canvas.paste(pil_img, (x0, y0 + 4))
                mm, ss = divmod(int(ts_sec), 60)
                draw.text((x0 + 2, y0 + cell_h - 20), f"{mm:02d}:{ss:02d}", fill=(200, 255, 200))

        sheet_path = out_dir / f"llm_crosscheck_tracks_sheet_{s_idx // chunk_size + 1}.jpg"
        canvas.save(sheet_path, quality=92)
        sheet_paths.append(str(sheet_path))

    return sheet_paths


def run_pose_tracking(video_path: Path, out_dir: Path, sample_fps: float, max_minutes: float | None, device: str):
    """YOLOv8-Pose + ByteTrack + 공 감지를 실행하고 LLM 교차검수 패키지를 생성한다."""
    from ultralytics import YOLO

    out_dir.mkdir(parents=True, exist_ok=True)
    pose_model = YOLO("yolov8n-pose.pt")
    ball_model = YOLO("yolov8n.pt")  # COCO class 32 = sports ball

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"영상을 열 수 없습니다: {video_path}")

    orig_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = max(1, int(round(orig_fps / sample_fps)))
    max_frame = int(max_minutes * 60 * orig_fps) if max_minutes else total_frames

    print(
        f"[트래킹 시작] 원본 {orig_fps:.1f}fps, 총 {total_frames}프레임 | "
        f"샘플링 {sample_fps}fps (step={step}) | 장치={device}"
    )

    track_hsv_list = defaultdict(list)
    track_best_crops = defaultdict(list)  # tid -> list of (quality_score, ts_sec, crop_bgr)
    track_frame_counts = defaultdict(int)
    shot_candidates = []  # 슛 동작 + 공 근접 후보

    frame_idx = 0
    processed = 0
    last_shot_ts_by_tid = {}

    while cap.isOpened() and frame_idx < max_frame:
        ret, frame = cap.read()
        if not ret:
            break
        if frame_idx % step != 0:
            frame_idx += 1
            continue

        ts_sec = frame_idx / orig_fps
        processed += 1

        # 1) 선수 뼈대 + ByteTrack 추적
        pose_res = pose_model.track(
            frame,
            persist=True,
            tracker="bytetrack.yaml",
            conf=0.35,
            device=device,
            verbose=False,
        )[0]

        # 2) 농구공(class 32) 감지
        ball_res = ball_model.predict(
            frame,
            classes=[32],
            conf=0.20,
            device=device,
            verbose=False,
        )[0]
        balls = []
        if ball_res.boxes is not None and len(ball_res.boxes) > 0:
            for b in ball_res.boxes.xyxy.cpu().numpy():
                balls.append(((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0))

        # 3) 트랙별 상의 크롭·색상·슛 동작 기록
        if pose_res.boxes is not None and pose_res.boxes.id is not None and pose_res.keypoints is not None:
            ids = pose_res.boxes.id.int().cpu().tolist()
            boxes = pose_res.boxes.xyxy.cpu().numpy()
            kpts_all = pose_res.keypoints.xy.cpu().numpy()

            for tid, box, kpts in zip(ids, boxes, kpts_all):
                track_frame_counts[tid] += 1
                crop, mean_hsv, q_score = extract_torso_crop_and_color(frame, kpts, box)
                if crop is not None and mean_hsv is not None:
                    track_hsv_list[tid].append(mean_hsv)
                    # 트랙별 상위 6개 선명 크롭만 유지 (메모리 절약)
                    crops = track_best_crops[tid]
                    if len(crops) < 6 or q_score > min(x[0] for x in crops):
                        crops.append((q_score, ts_sec, crop.copy()))
                        crops.sort(key=lambda x: x[0], reverse=True)
                        if len(crops) > 6:
                            crops.pop()

                # 슛/리바운드 동작 + 공 근접 여부 체크 (트랙당 3초 쿨다운)
                if is_shooting_pose(kpts) and balls:
                    cx = float((box[0] + box[2]) / 2.0)
                    cy = float((box[1] + box[3]) / 2.0)
                    min_dist = min(np.hypot(cx - bx, cy - by) for bx, by in balls)
                    box_h = float(box[3] - box[1])
                    if min_dist < max(box_h * 1.4, 140.0):
                        if ts_sec - last_shot_ts_by_tid.get(tid, -999) >= 3.0:
                            last_shot_ts_by_tid[tid] = ts_sec
                            shot_candidates.append({
                                "timestamp_sec": round(ts_sec, 1),
                                "mmss": f"{int(ts_sec)//60:02d}:{int(ts_sec)%60:02d}",
                                "track_id": tid,
                                "norm_x": round(cx / frame.shape[1], 3),
                                "norm_y": round(cy / frame.shape[0], 3),
                                "ball_dist_px": round(float(min_dist), 1),
                            })

        if processed % 100 == 0:
            print(f"  진행: {int(ts_sec)//60:02d}:{int(ts_sec)%60:02d} | 추적 선수 {len(track_frame_counts)}명 | 슛/액션 후보 {len(shot_candidates)}건")

        frame_idx += 1

    cap.release()

    # 트랙별 대표 유니폼 색상 계산
    track_colors = {}
    track_summary = []
    for tid, cnt in sorted(track_frame_counts.items(), key=lambda x: x[1], reverse=True):
        if tid in track_hsv_list and track_hsv_list[tid]:
            avg_hsv = np.mean(track_hsv_list[tid], axis=0)
            c_lbl = classify_uniform_color_label(avg_hsv)
        else:
            c_lbl = "미분류"
        track_colors[tid] = c_lbl
        track_summary.append({
            "track_id": tid,
            "frames_seen": cnt,
            "uniform_color": c_lbl,
            "best_crops": len(track_best_crops[tid]),
        })

    sheet_paths = save_track_gallery(track_best_crops, track_colors, out_dir)

    result = {
        "video_path": str(video_path),
        "frames_processed": processed,
        "sample_fps": sample_fps,
        "total_tracks_detected": len(track_frame_counts),
        "top_tracks": track_summary[:25],
        "shot_candidates_count": len(shot_candidates),
        "shot_candidates": shot_candidates,
        "llm_crosscheck_sheets": sheet_paths,
    }
    json_path = out_dir / "pose_track_result.json"
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result, json_path


def write_llm_crosscheck_prompt(game_info: dict, result: dict, out_dir: Path) -> Path:
    """트랙별 크롭 시트를 LLM에게 넘겨 등번호·팀 교차검수를 받기 위한 프롬프트 파일을 만든다."""
    prompt = f"""# HoopStat 리깅(포즈 트래킹) ↔ LLM 교차 검수 지침

대상 경기: [{game_info['game_date']}] {game_info['tournament']} ({game_info['category']})
대진: {game_info['team_a']} vs {game_info['team_b']} (game_id={game_info['game_id']})
기존 AI 판독: 총 {game_info['prev_total_events']}건 중 미상 {game_info['prev_unknown_events']}건

## 첨부 이미지 확인
아래 트랙별 베스트 상의(등번호) 시트 이미지를 보고, 각 Track ID의 소속팀과 등번호를 판독해 JSON으로 답하세요.
- 시트 파일: {result['llm_crosscheck_sheets']}

## 교차 검수 규칙
1. 같은 팀(유니폼 색상) + 같은 등번호가 다른 Track ID로 나뉘어 있으면 같은 선수로 병합 표시하세요 (골밑 겹침으로 ID가 끊긴 경우).
2. 등번호가 확실히 보이면 숫자만, 100% 불명확하면 null로 적으세요.
3. 출력 형식:
```json
{{
  "team_colors": {{"{game_info['team_a']}": "유니폼색", "{game_info['team_b']}": "유니폼색"}},
  "track_mapping": [
    {{"track_id": 1, "team": "{game_info['team_a']}", "jersey_no": "11", "confidence": "high", "merge_with": []}}
  ]
}}
```
"""
    p = out_dir / "llm_crosscheck_prompt.txt"
    p.write_text(prompt, encoding="utf-8")
    return p


def main():
    parser = argparse.ArgumentParser(description="HoopStat 리깅(포즈 트래킹) + LLM 교차검수 프로토타입")
    parser.add_argument("--game-id", type=int, default=14, help="Cloud SQL game_id (기본값: 14, 미상 최다 경기)")
    parser.add_argument("--sample-fps", type=float, default=3.0, help="초당 분석 프레임 수 (기본 3fps)")
    parser.add_argument("--max-minutes", type=float, default=None, help="앞부분 N분만 테스트 (생략 시 전체 경기)")
    parser.add_argument("--device", type=str, default="auto", help="cuda:0 / cpu / auto")
    args = parser.parse_args()

    device = args.device
    if device == "auto":
        try:
            import torch
            device = "0" if torch.cuda.is_available() else "cpu"
        except Exception:
            device = "cpu"

    game_info = fetch_game_info(args.game_id)
    print(f"[대상 경기] #{game_info['game_id']} {game_info['team_a']} vs {game_info['team_b']} ({game_info['category']})")
    print(f"  기존 판독: 총 {game_info['prev_total_events']}건 중 미상 {game_info['prev_unknown_events']}건")

    out_dir = Path("pose_prototype_out") / f"game_{args.game_id}"
    video_path = out_dir / f"game_{args.game_id}.mp4"
    download_video(game_info["youtube_url"], video_path)

    result, json_path = run_pose_tracking(video_path, out_dir, args.sample_fps, args.max_minutes, device)
    prompt_path = write_llm_crosscheck_prompt(game_info, result, out_dir)

    print("\n=== 프로토타입 완료 ===")
    print(f"- 감지된 트랙 수: {result['total_tracks_detected']}개")
    print(f"- 슛/액션 후보: {result['shot_candidates_count']}건")
    print(f"- 결과 JSON: {json_path}")
    print(f"- LLM 교차검수 시트: {result['llm_crosscheck_sheets']}")
    print(f"- LLM 교차검수 프롬프트: {prompt_path}")


if __name__ == "__main__":
    main()
