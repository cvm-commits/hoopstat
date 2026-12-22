"""
HoopStat — NVIDIA 농구 전용 초대형 AI 모델(63GB) 공식 추론 코드 기반 A100/H100 실행기

공식 권장 스펙:
- 2 FPS, 최대 32프레임 (~16초 플레이 클립) + 오디오(16kHz wav) 동시 입력
- AutoModel.from_pretrained (BF16) + video_pruning_rate=0.0
- 45초 구간을 15초 클립 3개로 나누어 공식 프롬프트로 연속 판독!
"""

import argparse
import importlib.util
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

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
    parser.add_argument("--start", type=int, default=30, help="시작 초")
    parser.add_argument("--clip-sec", type=int, default=15, help="클립당 초 (공식 권장 <=16초)")
    parser.add_argument("--num-clips", type=int, default=3, help="연속 분석할 클립 수 (기본 3개 = 45초)")
    parser.add_argument("--out", default="nvidia_test_result.txt")
    args = parser.parse_args()

    token = os.environ.get("HF_TOKEN")
    if token:
        login(token=token)

    print(f"[GPU 확인] CUDA={torch.cuda.is_available()} | {torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'}")

    work = Path("nvidia_gpu_work")
    full_mp4 = work / "game_full.mp4"
    if not full_mp4.exists():
        raise FileNotFoundError(f"영상 파일이 없습니다: {full_mp4}")

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    # 1) 15초 클립 N개 자르기
    clips = []
    for i in range(args.num_clips):
        s = args.start + i * args.clip_sec
        cp = work / f"clip_{s}_{s + args.clip_sec}s.mp4"
        subprocess.run(
            [ffmpeg, "-nostdin", "-y", "-ss", str(s), "-t", str(args.clip_sec), "-i", str(full_mp4), "-c", "copy", str(cp)],
            check=True,
            capture_output=True,
        )
        clips.append((s, s + args.clip_sec, cp))
    print(f"[1/3] 클립 {len(clips)}개 준비 완료")

    # 2) 모델 다운로드 및 로드 (공식 AutoModel)
    t0 = time.time()
    print(f"[2/3] NVIDIA 63GB 모델 다운로드 및 로드 시작: {REPO_ID}")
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

    # 3) 클립별 추론
    print("[3/3] 클립별 추론 시작...")
    outputs = []
    for s, e, cp in clips:
        t1 = time.time()
        ans = analyze_clip(cp, video_io, processor, model, ffmpeg)
        dt = time.time() - t1
        block = f"=== [{s}s ~ {e}s] ({dt:.1f}s) ===\n{ans}\n"
        print(block)
        outputs.append(block)

    Path(args.out).write_text("\n".join(outputs), encoding="utf-8")
    print(f"=== 전체 완료! 저장: {args.out} ===")


if __name__ == "__main__":
    main()
