"""
HoopStat — NVIDIA 농구 전용 초대형 AI 모델(63GB) 렌탈 GPU(A100 80GB / H100 80GB) 단독 실행 스크립트

사용 방법 (RunPod / Vast.ai / 보유 H100·A100 80GB 서버 터미널):
  git clone https://github.com/cvm-commits/hoopstat.git
  cd hoopstat
  pip install -U transformers accelerate huggingface_hub yt-dlp decord av pillow
  export HF_TOKEN="<YOUR_HF_TOKEN>"
  python run_nvidia_basketball_gpu.py --url "https://www.youtube.com/watch?v=uJLvtynEQfs" --start 30 --duration 45
"""

import argparse
import os
import subprocess
import time
from pathlib import Path

import torch
from huggingface_hub import login
from transformers import AutoModelForImageTextToText, AutoProcessor

MODEL_ID = "nvidia/NVIDIA-NemotronLabs-AI-for-Media-Sports-Basketball"


def main():
    parser = argparse.ArgumentParser(description="NVIDIA 63GB 농구 모델 1클립 테스트")
    parser.add_argument("--url", default="https://www.youtube.com/watch?v=uJLvtynEQfs", help="유튜브 영상 URL (기본 game_id=14)")
    parser.add_argument("--start", type=int, default=30, help="분석 시작 초 (기본 30초)")
    parser.add_argument("--duration", type=int, default=45, help="클립 길이 초 (기본 45초)")
    parser.add_argument("--out", default="nvidia_test_result.txt", help="결과 저장 파일")
    args = parser.parse_args()

    token = os.environ.get("HF_TOKEN")
    if token:
        login(token=token)

    print(f"[GPU 확인] CUDA={torch.cuda.is_available()} | {torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'}")

    work = Path("nvidia_gpu_work")
    work.mkdir(exist_ok=True)
    full_mp4 = work / "game_full.mp4"
    clip_mp4 = work / f"clip_{args.start}_{args.duration}s.mp4"

    if not full_mp4.exists():
        print(f"[1/4] 영상 다운로드: {args.url}")
        subprocess.run(
            ["yt-dlp", "-f", "best[height<=720][ext=mp4]/best", "-o", str(full_mp4), args.url],
            check=True,
        )

    print(f"[2/4] 클립 자르기 ({args.start}s ~ +{args.duration}s)")
    subprocess.run(
        ["ffmpeg", "-y", "-ss", str(args.start), "-t", str(args.duration), "-i", str(full_mp4), "-c", "copy", str(clip_mp4)],
        check=True,
    )

    print(f"[3/4] NVIDIA 농구 모델 로드 중 (~63GB): {MODEL_ID}")
    t0 = time.time()
    processor = AutoProcessor.from_pretrained(MODEL_ID, trust_remote_code=True)
    model = AutoModelForImageTextToText.from_pretrained(
        MODEL_ID,
        torch_dtype=torch.bfloat16,
        device_map="auto",
        trust_remote_code=True,
    )
    print(f"  로드 완료 ({time.time() - t0:.1f}초)")

    print("[4/4] 영상 클립 추론 시작...")
    t1 = time.time()
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "video", "path": str(clip_mp4)},
                {
                    "type": "text",
                    "text": (
                        "Analyze this youth basketball clip carefully. "
                        "List every play event chronologically in JSON format with: "
                        "timestamp_sec, team_uniform_color, jersey_number (if visible, else null), "
                        "event_type (2PT_MAKE, 2PT_MISS, 3PT_MAKE, 3PT_MISS, REBOUND, ASSIST, STEAL, TURNOVER, FOUL), "
                        "and brief description in Korean."
                    ),
                },
            ],
        }
    ]
    inputs = processor.apply_chat_template(
        messages, add_generation_prompt=True, tokenize=True, return_dict=True, return_tensors="pt"
    ).to(model.device)

    with torch.no_grad():
        out_ids = model.generate(**inputs, max_new_tokens=1500)

    result_text = processor.batch_decode(out_ids[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True)[0]
    elapsed = time.time() - t1

    Path(args.out).write_text(result_text, encoding="utf-8")
    print(f"\n=== 추론 완료 ({elapsed:.1f}초) | 저장: {args.out} ===\n")
    print(result_text)


if __name__ == "__main__":
    main()
