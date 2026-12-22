"""
HoopStat — NVIDIA 농구 전용 초대형 AI 모델(63GB) 공식 추론 코드 기반 A100/H100 실행기

기능:
- --full-game 옵션: 전체 영상을 15초 클립으로 분할하되, 경기 전/휴식 파란 대기 화면은 자동 스킵!
- 결과를 JSONL(--out-jsonl)에 클립마다 실시간 저장하므로 중간에 확인/복구 가능.
"""

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np
import torch
from huggingface_hub import login, snapshot_download
from transformers import AutoConfig, AutoModel, AutoProcessor
from transformers.video_utils import VideoMetadata

REPO_ID = "nvidia/NVIDIA-NemotronLabs-AI-for-Media-Sports-Basketball"
OFFICIAL_QUESTION = (
    "Analyze the basketball video and extract all player actions. For each action, "
    "identify the player's jersey number, jersey colour, and action type, using the "
    'format: "A player with jersey number <n> and jersey_color <colour> made a <action> '
    'which result was made/miss and was assisted by other player with jersey number <n>".'
)


def is_court_gameplay_frame(frame_bgr: np.ndarray) -> bool:
    """
    실제 농구 코트 경기 화면인지 판별한다.
    대회 대기 화면(파란 배너)이나 검은 화면은 코트 바닥(따뜻한 우드/베이지 톤)이 거의 없으므로 자동 스킵.
    """
    hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
    # 농구장 마루(따뜻한 노랑/주황/베이지 톤): H 8~32, S 25~180, V 90~245
    wood_mask = (
        (hsv[:, :, 0] >= 8) & (hsv[:, :, 0] <= 32)
        & (hsv[:, :, 1] >= 25) & (hsv[:, :, 1] <= 185)
        & (hsv[:, :, 2] >= 90) & (hsv[:, :, 2] <= 245)
    )
    wood_ratio = float(wood_mask.mean())
    return wood_ratio >= 0.18


def trim_generated_ids(input_ids, generated_ids):
    if hasattr(generated_ids, "sequences"):
        generated_ids = generated_ids.sequences
    if generated_ids.ndim == 2 and generated_ids.shape[1] >= input_ids.shape[1]:
        if torch.equal(generated_ids[0, : input_ids.shape[1]], input_ids[0]):
            return generated_ids[:, input_ids.shape[1] :]
    return generated_ids


def analyze_clip(clip_path: Path, video_io, processor, model, ffmpeg: str) -> str:
    frame_urls, metadata = video_io.sample_video_frames_to_data_urls(
        str(clip_path), fps=2, nframe_max=32
    )
    frames = [video_io.pil_image_from_base64(url) for url in frame_urls]
    video_metadata = VideoMetadata(
        total_num_frames=metadata.total_num_frames,
        fps=metadata.fps,
        frames_indices=metadata.frames_indices,
    )

    audio_wav = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
    try:
        subprocess.run(
            [
                ffmpeg, "-nostdin", "-y", "-i", str(clip_path),
                "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1", audio_wav,
            ],
            check=True,
            capture_output=True,
        )
        prompt = processor.tokenizer.apply_chat_template(
            [{"role": "user", "content": f"{processor.video_token}\n{processor.audio_token}\n{OFFICIAL_QUESTION}"}],
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        )
        inputs = processor(
            text=[prompt],
            videos=frames,
            audio=[audio_wav],
            return_tensors="pt",
            do_sample_frames=False,
            videos_kwargs={"video_metadata": video_metadata},
            audio_kwargs={"sampling_rate": 16000},
        )
        for key in ("num_patches", "num_tokens", "imgs_sizes"):
            inputs.pop(key, None)
        device = next(model.parameters()).device
        inputs = {k: v.to(device) if isinstance(v, torch.Tensor) else v for k, v in inputs.items()}

        with torch.no_grad():
            generated_ids = model.generate(
                **inputs,
                max_new_tokens=512,
                do_sample=False,
            )
        trimmed = trim_generated_ids(inputs["input_ids"], generated_ids)
        return processor.batch_decode(trimmed, skip_special_tokens=True)[0].strip()
    finally:
        if os.path.exists(audio_wav):
            os.remove(audio_wav)


def main():
    parser = argparse.ArgumentParser(description="NVIDIA 63GB 농구 모델 공식 추론 실행기")
    parser.add_argument("--start", type=int, default=0, help="시작 초")
    parser.add_argument("--clip-sec", type=int, default=15, help="클립당 초 (공식 권장 <=16초)")
    parser.add_argument("--num-clips", type=int, default=3, help="분석할 클립 수 (--full-game 시 무시)")
    parser.add_argument("--full-game", action="store_true", help="영상 전체 분석 (대기화면 자동 스킵)")
    parser.add_argument("--out", default="nvidia_full_result.txt")
    parser.add_argument("--out-jsonl", default="nvidia_full_result.jsonl")
    args = parser.parse_args()

    token = os.environ.get("HF_TOKEN")
    if token:
        login(token=token)

    print(f"[GPU 확인] CUDA={torch.cuda.is_available()} | {torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'}")

    work = Path("nvidia_gpu_work")
    full_mp4 = work / "game_full.mp4"
    if not full_mp4.exists():
        raise FileNotFoundError(f"영상 파일이 없습니다: {full_mp4}")

    cap = cv2.VideoCapture(str(full_mp4))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_dur = int((cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) / fps)
    print(f"[영상 정보] 길이 {total_dur}초 ({total_dur/60:.1f}분)")

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    # 1) 분석할 클립 구간 선정 (full-game 시 대기화면 자동 스킵)
    target_ranges = []
    skipped = 0
    if args.full_game:
        for s in range(args.start, total_dur - 5, args.clip_sec):
            e = min(s + args.clip_sec, total_dur)
            mid_ms = ((s + e) / 2.0) * 1000.0
            cap.set(cv2.CAP_PROP_POS_MSEC, mid_ms)
            ret, frame = cap.read()
            if ret and is_court_gameplay_frame(frame):
                target_ranges.append((s, e))
            else:
                skipped += 1
    else:
        for i in range(args.num_clips):
            s = args.start + i * args.clip_sec
            target_ranges.append((s, min(s + args.clip_sec, total_dur)))
    cap.release()
    print(f"[1/3] 실제 경기 클립 {len(target_ranges)}개 선정 완료 (대기화면 {skipped}개 스킵)")

    # 2) 모델 로드 (캐시 활용)
    t0 = time.time()
    print(f"[2/3] NVIDIA 63GB 모델 로드 중: {REPO_ID}")
    snapshot_dir = snapshot_download(repo_id=REPO_ID, repo_type="model")
    spec = importlib.util.spec_from_file_location("checkpoint_video_io", Path(snapshot_dir) / "video_io.py")
    video_io = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(video_io)

    hub = {"trust_remote_code": True}
    processor = AutoProcessor.from_pretrained(REPO_ID, **hub)
    config = AutoConfig.from_pretrained(REPO_ID, **hub)
    config.video_pruning_rate = 0.0
    model = AutoModel.from_pretrained(
        REPO_ID,
        config=config,
        torch_dtype=torch.bfloat16,
        device_map={"": 0} if torch.cuda.is_available() else None,
        low_cpu_mem_usage=True,
        **hub,
    )
    if hasattr(model, "vision_model") and hasattr(model.vision_model, "radio_model"):
        model.vision_model.radio_model.summary_idxs = None
    model.eval()
    print(f"  로드 완료! ({time.time() - t0:.1f}초)")

    # 3) 클립별 추론 + 실시간 JSONL 기록
    print(f"[3/3] 총 {len(target_ranges)}개 클립 추론 시작...")
    jsonl_path = Path(args.out_jsonl)
    txt_path = Path(args.out)
    jsonl_path.write_text("", encoding="utf-8")
    txt_lines = []

    t_all = time.time()
    for idx, (s, e) in enumerate(target_ranges, 1):
        cp = work / f"clip_{s}_{e}s.mp4"
        subprocess.run(
            [ffmpeg, "-nostdin", "-y", "-ss", str(s), "-t", str(e - s), "-i", str(full_mp4), "-c", "copy", str(cp)],
            check=True,
            capture_output=True,
        )
        t1 = time.time()
        try:
            ans = analyze_clip(cp, video_io, processor, model, ffmpeg)
        except Exception as ex:
            ans = f"[ERROR] {ex}"
        dt = time.time() - t1
        if cp.exists():
            cp.unlink()  # 디스크 절약

        mm1, ss1 = divmod(s, 60)
        mm2, ss2 = divmod(e, 60)
        rec = {"idx": idx, "total": len(target_ranges), "start_sec": s, "end_sec": e, "mmss": f"{mm1:02d}:{ss1:02d}-{mm2:02d}:{ss2:02d}", "elapsed_sec": round(dt, 1), "output": ans}
        with jsonl_path.open("a", encoding="utf-8") as jf:
            jf.write(json.dumps(rec, ensure_ascii=False) + "\n")

        block = f"=== [{idx}/{len(target_ranges)}] {rec['mmss']} ({dt:.1f}s) ===\n{ans}\n"
        txt_lines.append(block)
        print(block, flush=True)

    txt_path.write_text("\n".join(txt_lines), encoding="utf-8")
    print(f"=== 전체 경기 분석 완료! ({(time.time() - t_all)/60:.1f}분 소요) | 저장: {jsonl_path} ===")


if __name__ == "__main__":
    main()
