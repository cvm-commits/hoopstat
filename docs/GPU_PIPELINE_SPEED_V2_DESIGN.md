# HoopStat 로컬 GPU 파이프라인 속도 최적화 V2 설계 (26분 → 5~10분대)

> 이 문서는 집 PC가 `gpu_hybrid_pipeline.py` 최신 개선본을 푸시한 뒤, 충돌 없이 바로 적용하기 위한 V2 가속 설계서다.

## 1. 현재 병목 분석 (50분 경기 · RTX 3060 12GB 기준 ~26분)
1. **CPU 순차 디코딩 (`cv2.VideoCapture.read()`)**: `frame_idx % step != 0`이어도 모든 프레임을 CPU에서 디코딩하고 버림 (약 8~12분 소모).
2. **전 구간 단일 해상도·단일 주기 추론**: 3fps 전 구간에 YOLOv8-Pose + GH-1 + HF-2(1fps) + FP32를 순차 적용.
3. **배치 크기 1 (`batch=1`)**: GPU 코어 활용률이 30~50%에 머묾.

## 2. V2 3대 가속 핵심 (목표: 50분 경기 5~10분 컷)

### ① `ffmpeg -hwaccel cuda` (NVDEC 하드웨어 디코딩 + FPS 다운샘플 파이프)
- OpenCV로 60fps 전체를 디코딩해 버리는 대신, `ffmpeg`가 **GPU(NVDEC)에서 2fps만 골라 raw BGR 프레임으로 파이프 출력** (`subprocess.Popen(..., stdout=PIPE)`).
- 명령 예시:
  ```bash
  ffmpeg -hwaccel cuda -i game_14_h264.mp4 -vf "fps=2,scale=1280:-2" -f rawvideo -pix_fmt bgr24 -
  ```
- **효과**: 디코딩 시간 10분+ → **30초~1분 이내**로 90% 이상 단축.

### ② 2단계(Coarse-to-Fine) 스캔 아키텍처
- **1차 고속 스캔 (2fps, 대기화면 스킵, 약 5,000프레임)**:
  - `YOLOv8-Pose` (FP16 `half=True`, `batch=8`) + `GH-1 avishah3` (FP16, `batch=8`) 동시 배치 추론 → **약 1.5~2분**
  - `HF-2 RF-DETR` 심판/공 필터링은 **0.5fps (`stride=4`, ~1,250장)** + `torch.cuda.amp.autocast(dtype=torch.float16)` → **약 1.2~1.5분**
  - 마스킹 전 하단 15% 스코어보드 변화 감지 + 공-림 근접 궤적 결합 → 핵심 이벤트 후보 ~60~100건 추출
- **2차 정밀 크롭 (후보 전후 4초만 5fps 정밀 시킹)**:
  - `ffmpeg -ss <t-2.0> -t 4.0` 또는 키프레임 시킹으로 **후보 구간만 고밀도 캡처** → 림 통과 순간(골/노골)과 직전 6초 슈터 크롭 정밀도 유지.

### ③ Parseq OCR 배치 추론
- 트랙별 베스트 크롭을 1장씩 `model(x)` 호출하는 대신, **배치 32장씩 묶어(`batch=32`, FP16)** 한 번에 추론 → 900트랙 전체 OCR이 **3초 이내** 완료.

## 3. 예상 소요 시간 비교 (RTX 3060 12GB, 50분 경기)
| 항목 | 현재 V1 (3fps, CPU 디코딩) | V2 (NVDEC + 2fps 배치 + FP16) |
|---|---:|---:|
| 영상 디코딩 | ~8~12분 | **~0.8분** |
| YOLOv8-Pose + GH-1 | ~7~8분 | **~2.0분** |
| HF-2 RF-DETR (심판/공) | ~4분 | **~1.5분** |
| Parseq OCR + 시트 생성 | ~1.5분 | **~0.5분** |
| LLM 최종 교차검수 | ~1.5분 | **~1.5분** |
| **합계** | **~22~26분** | **~6~8분 (하루 180~240경기)** |

## 4. 적용 순서 (충돌 방지)
1. 집 PC가 `gpu_hybrid_pipeline.py` 3경기 재분석 개선본을 `git push`.
2. 이 PC에서 `git pull --rebase origin main` 후, `--fast-v2` 플래그로 위 NVDEC 파이프 + 배치 FP16을 기존 로직과 병행 가능하게 추가.
3. `game_id=14`로 V1 vs V2 속도·정확도 동일성 검증 후 기본값 승격.
