"""
HoopStat 농구 영상 분석 오픈소스 6종 통합 벤치마크 (로컬/집 PC용)
+ 7번째 초대형 모델(NVIDIA 63GB)은 colab_nvidia_basketball_test.ipynb 에서 실행

대상 영상: 기본 game_id=14 (2026-12-06 성북삼성 vs 전주LG, 기존 AI 판독 미상 156/156)

테스트 대상 6종:
  [HF-1] koppolusameer/yolo11n-basketball-court-keypoints (7.6MB, 48-키포인트 코트 감지)
  [HF-2] koppolusameer/rfdetr-basketball-player-ball-referee-detection (115MB, 선수/공/심판 감지)
  [GH-1] avishah3/AI-Basketball-Shot-Detection-Tracker (공+림 추적, 슛 성공/실패)
  [GH-2] chonyy/basketball-shot-detection (슛 포즈 + 슛 판정)
  [GH-3] mkoshkina/jersey-number-pipeline (등번호 인식 파이프라인)
  [GH-4] GabrieleGiudic/E-BARD (농구 선수/팀/동작 멀티태스크)

실행 방법:
  pip install ultralytics transformers huggingface_hub opencv-python-headless pillow yt-dlp psycopg2-binary timm
  python benchmark_7_models.py --game-id 14 --minutes 3
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from prototype_pose_track import download_video, fetch_game_info

BASE_DIR = Path("benchmarks")
REPOS_DIR = BASE_DIR / "repos"

GH_REPOS = [
    ("GH-1_avishah3_shot", "https://github.com/avishah3/AI-Basketball-Shot-Detection-Tracker.git"),
    ("GH-2_chonyy_shot", "https://github.com/chonyy/basketball-shot-detection.git"),
    ("GH-3_mkoshkina_jersey", "https://github.com/mkoshkina/jersey-number-pipeline.git"),
    ("GH-4_ebard_multitask", "https://github.com/GabrieleGiudic/E-BARD.git"),
]


def load_hf_token() -> str | None:
    """환경변수 또는 로컬 .env에서 HF_TOKEN을 읽는다."""
    if os.environ.get("HF_TOKEN"):
        return os.environ["HF_TOKEN"]
    env_file = Path(".env")
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("HF_TOKEN="):
                return line.split("=", 1)[1].strip()
    return None


def extract_sample_frames(video_path: Path, out_dir: Path, minutes: float, sample_fps: float = 1.0) -> list[tuple[float, Path]]:
    """벤치마크용 동일 구간의 프레임을 추출한다."""
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(video_path))
    orig_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, int(round(orig_fps / sample_fps)))
    max_frame = int(minutes * 60 * orig_fps)
    saved = []
    idx = 0
    while cap.isOpened() and idx < max_frame:
        ret, frame = cap.read()
        if not ret:
            break
        if idx % step == 0:
            ts = round(idx / orig_fps, 1)
            fp = frames_dir / f"f_{idx:06d}.jpg"
            if not fp.exists():
                cv2.imwrite(str(fp), frame)
            saved.append((ts, fp))
        idx += 1
    cap.release()
    return saved


def test_hf1_court_keypoints(frames: list[tuple[float, Path]], out_dir: Path, token: str | None) -> dict:
    """[HF-1] YOLO11 농구 코트 48-키포인트 모델 벤치마크."""
    from huggingface_hub import hf_hub_download
    from ultralytics import YOLO

    t0 = time.time()
    weights = hf_hub_download("koppolusameer/yolo11n-basketball-court-keypoints", "best.pt", token=token)
    model = YOLO(weights)

    detected_frames = 0
    total_kpts = 0
    sample_saved = None
    for i, (ts, fp) in enumerate(frames):
        res = model(str(fp), verbose=False)[0]
        if res.keypoints is not None and res.keypoints.conf is not None and len(res.keypoints.conf) > 0:
            confs = res.keypoints.conf[0].cpu().numpy()
            good = int((confs >= 0.4).sum())
            if good >= 4:
                detected_frames += 1
            total_kpts += good
            if sample_saved is None and good >= 6:
                vis = res.plot()
                sp = out_dir / "vis_hf1_court_keypoints.jpg"
                cv2.imwrite(str(sp), vis)
                sample_saved = str(sp)

    dt = time.time() - t0
    return {
        "name": "HF-1: yolo11n-basketball-court-keypoints (7.6MB)",
        "status": "OK",
        "frames_tested": len(frames),
        "frames_with_4plus_kpts": detected_frames,
        "avg_kpts_per_frame": round(total_kpts / max(len(frames), 1), 1),
        "elapsed_sec": round(dt, 1),
        "fps": round(len(frames) / max(dt, 0.1), 2),
        "sample_image": sample_saved,
    }


def test_hf2_rfdetr_player_ball_ref(frames: list[tuple[float, Path]], out_dir: Path, token: str | None) -> dict:
    """[HF-2] RF-DETR 농구 선수·공·심판 감지 모델 벤치마크."""
    import torch
    from transformers import AutoImageProcessor, AutoModelForObjectDetection

    t0 = time.time()
    repo_id = "koppolusameer/rfdetr-basketball-player-ball-referee-detection"
    device = "cuda" if torch.cuda.is_available() else "cpu"
    processor = AutoImageProcessor.from_pretrained(repo_id, token=token)
    model = AutoModelForObjectDetection.from_pretrained(repo_id, token=token).to(device)
    model.eval()
    id2label = model.config.id2label

    # 속도를 위해 최대 60프레임 샘플링
    sub_frames = frames[:60]
    counts = {}
    ball_frames = 0
    sample_saved = None

    for ts, fp in sub_frames:
        img = Image.open(fp).convert("RGB")
        inputs = processor(images=img, return_tensors="pt").to(device)
        with torch.no_grad():
            outputs = model(**inputs)
        target_sizes = torch.tensor([img.size[::-1]], device=device)
        res = processor.post_process_object_detection(outputs, threshold=0.35, target_sizes=target_sizes)[0]
        has_ball = False
        draw = ImageDraw.Draw(img)
        for score, label_id, box in zip(res["scores"], res["labels"], res["boxes"]):
            lbl = str(id2label.get(int(label_id), int(label_id)))
            counts[lbl] = counts.get(lbl, 0) + 1
            if "ball" in lbl.lower():
                has_ball = True
            b = [float(x) for x in box.cpu().tolist()]
            color = (255, 80, 0) if "ball" in lbl.lower() else (0, 220, 120)
            draw.rectangle(b, outline=color, width=3)
            draw.text((b[0], max(0, b[1] - 14)), f"{lbl} {float(score):.2f}", fill=color)
        if has_ball:
            ball_frames += 1
            if sample_saved is None:
                sp = out_dir / "vis_hf2_rfdetr.jpg"
                img.save(sp, quality=90)
                sample_saved = str(sp)

    dt = time.time() - t0
    return {
        "name": "HF-2: rfdetr-basketball-player-ball-referee (115MB)",
        "status": "OK",
        "device": device,
        "frames_tested": len(sub_frames),
        "ball_detected_frames": ball_frames,
        "label_counts": counts,
        "elapsed_sec": round(dt, 1),
        "fps": round(len(sub_frames) / max(dt, 0.1), 2),
        "sample_image": sample_saved,
    }


def clone_and_inspect_github_repos() -> list[dict]:
    """GitHub 4개 저장소를 benchmarks/repos/ 아래로 자동 클론하고 가중치·실행 진입점을 점검한다."""
    REPOS_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for folder, url in GH_REPOS:
        dest = REPOS_DIR / folder
        if not dest.exists():
            print(f"[GitHub 클론] {folder} <- {url}")
            subprocess.run(["git", "clone", "--depth", "1", url, str(dest)], check=False)
        py_files = [str(p.relative_to(dest)) for p in dest.rglob("*.py")][:12] if dest.exists() else []
        weights = [
            f"{p.relative_to(dest)} ({p.stat().st_size/1024/1024:.1f}MB)"
            for p in dest.rglob("*")
            if p.is_file() and p.suffix.lower() in (".pt", ".pth", ".onnx", ".h5", ".weights")
        ] if dest.exists() else []
        req_file = dest / "requirements.txt"
        results.append({
            "name": folder,
            "url": url,
            "cloned": dest.exists(),
            "included_weights": weights,
            "has_requirements": req_file.exists(),
            "entry_py_files": py_files[:6],
        })
    return results


def try_run_avishah3_weights(frames: list[tuple[float, Path]], out_dir: Path) -> dict:
    """[GH-1] avishah3 저장소에 포함된 YOLO 공/림 가중치(best.pt 등)가 있으면 바로 추론 테스트한다."""
    from ultralytics import YOLO

    repo = REPOS_DIR / "GH-1_avishah3_shot"
    pt_files = list(repo.rglob("*.pt")) if repo.exists() else []
    if not pt_files:
        return {"name": "GH-1: avishah3 shot/rim weights", "status": "NO_WEIGHTS_IN_REPO"}

    t0 = time.time()
    model = YOLO(str(pt_files[0]))
    counts = {}
    sample_saved = None
    sub_frames = frames[:60]
    for ts, fp in sub_frames:
        res = model(str(fp), conf=0.25, verbose=False)[0]
        if res.boxes is not None and len(res.boxes) > 0:
            for c in res.boxes.cls.int().cpu().tolist():
                lbl = str(model.names.get(c, c))
                counts[lbl] = counts.get(lbl, 0) + 1
            if sample_saved is None and len(res.boxes) >= 2:
                sp = out_dir / "vis_gh1_avishah3_rim_ball.jpg"
                cv2.imwrite(str(sp), res.plot())
                sample_saved = str(sp)
    dt = time.time() - t0
    return {
        "name": f"GH-1: avishah3 ({pt_files[0].name})",
        "status": "OK",
        "frames_tested": len(sub_frames),
        "label_counts": counts,
        "elapsed_sec": round(dt, 1),
        "sample_image": sample_saved,
    }


def main():
    parser = argparse.ArgumentParser(description="HoopStat 농구 모델 6종 로컬 벤치마크")
    parser.add_argument("--game-id", type=int, default=14)
    parser.add_argument("--minutes", type=float, default=3.0, help="앞부분 N분 벤치마크 (기본 3분)")
    parser.add_argument("--sample-fps", type=float, default=1.0, help="초당 추출 프레임 수 (기본 1fps)")
    args = parser.parse_args()

    token = load_hf_token()
    game_info = fetch_game_info(args.game_id)
    out_dir = BASE_DIR / f"game_{args.game_id}"
    out_dir.mkdir(parents=True, exist_ok=True)

    video_path = Path("pose_prototype_out") / f"game_{args.game_id}" / f"game_{args.game_id}.mp4"
    download_video(game_info["youtube_url"], video_path)
    frames = extract_sample_frames(video_path, out_dir, args.minutes, args.sample_fps)
    print(f"[샘플 추출 완료] {len(frames)}프레임 ({args.minutes}분 @ {args.sample_fps}fps)")

    report = {"game": game_info, "models": [], "github_repos": []}

    # 1) HF-1 코트 키포인트
    try:
        r1 = test_hf1_court_keypoints(frames, out_dir, token)
        print("[완료]", r1)
        report["models"].append(r1)
    except Exception as e:
        report["models"].append({"name": "HF-1", "status": f"ERR: {e}"})

    # 2) HF-2 RF-DETR 선수/공/심판
    try:
        r2 = test_hf2_rfdetr_player_ball_ref(frames, out_dir, token)
        print("[완료]", r2)
        report["models"].append(r2)
    except Exception as e:
        report["models"].append({"name": "HF-2", "status": f"ERR: {e}"})

    # 3) GitHub 4개 저장소 클론 및 점검
    gh_info = clone_and_inspect_github_repos()
    report["github_repos"] = gh_info

    # 4) GH-1 가중치 자동 추론
    try:
        r3 = try_run_avishah3_weights(frames, out_dir)
        print("[완료]", r3)
        report["models"].append(r3)
    except Exception as e:
        report["models"].append({"name": "GH-1", "status": f"ERR: {e}"})

    # JSON & 마크다운 성적표 저장
    json_path = out_dir / "benchmark_result.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        f"# HoopStat 모델 벤치마크 성적표 (game_id={args.game_id})",
        f"- 대상: {game_info['game_date']} {game_info['team_a']} vs {game_info['team_b']} ({game_info['category']})",
        f"- 기존 판독: 총 {game_info['prev_total_events']}건 중 미상 {game_info['prev_unknown_events']}건",
        "",
        "## 1. 모델 실행 결과",
    ]
    for m in report["models"]:
        md_lines.append(f"- **{m.get('name')}**: `{json.dumps(m, ensure_ascii=False)}`")
    md_lines.append("\n## 2. GitHub 4종 클론 & 포함 가중치")
    for g in gh_info:
        md_lines.append(f"- **{g['name']}** ({g['url']}): 가중치={g['included_weights']}, 주요파일={g['entry_py_files'][:4]}")

    md_path = out_dir / "benchmark_report.md"
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"\n=== 벤치마크 종료 ===\n성적표: {md_path}")


if __name__ == "__main__":
    main()
