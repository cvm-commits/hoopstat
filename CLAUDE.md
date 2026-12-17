# HoopStat 프로젝트 필수 작업 규칙

## 1. 3개 AI 합의 원칙 (2026-12-11 사용자 영구 규칙)
- **사용자가 요청하는 모든 기능 설계·데이터 처리·구조 변경·문제 해결은 반드시 3개 AI(Antigravity + Claude CLI + Codex CLI)가 먼저 의논하고 합의한 뒤 진행한다.**
- Claude CLI: `claude.cmd -p --no-session-persistence --tools ""` (UTF-8 stdin)
- Codex CLI: `codex.cmd exec -s read-only -` (또는 작업 시 `-s workspace-write`)
- 합의된 결론과 근거를 사용자에게 짧고 명확하게 보고하고 실행한다.

## 2. 인프라 및 비용 원칙
- 프로덕션 DB: Google Cloud SQL PostgreSQL 16 (`hoopstat-pg`, 서울 `asia-northeast3`, `cvmax151515@gmail.com` 무료 크레딧)
- 프로덕션 웹: https://hoopstat.web.app (Firebase Hosting CDN → 서울 Cloud Run `hoopstat-web`)
- `hoopstat.db`는 GitHub에 커밋하지 않는다(`.gitignore` 유지).
- 영상 대량 분석은 API 비용 0원(Claude CLI 병렬 비전 분석 + `D:\hoopstat_tmp_sprint` 임시 폴더) 원칙을 지킨다.
- **저장 위치 원칙 (2026-12-14 사용자 지침)**: 실행에 바로 쓰는 주요 코드·DB(`hoopstat.db` 등 소용량 핵심 파일)는 로컬(C 드라이브)에 유지하고, 용량이 크고 즉각 쓰지 않지만 보관해야 하는 대용량 백업·아카이브 데이터는 Google Drive(`cvmax1515@gmail.com` → `HoopStat_Backups/`, 폴더 ID `1GYjTR7jC9RawE_9EVhdCLDljObupocIQ`)에 업로드·검증 후 로컬에서 비운다. **구글 드라이브 API 분당 한도(`RATE_LIMIT_EXCEEDED`) 등 일시적 오류가 나면 사용자에게 묻지 말고 자동 재시도 예약을 걸어 끝까지 처리한다 (2026-12-15 지침).**
- **점수판 없는 경기 영상 분석 원칙 (2026-12-15 지침)**: 전광판·방송 스코어보드 오버레이가 없는 캠코더/일반 촬영 경기라도 스킵하지 말고, 프레임 간격을 촘촘하게 추출해 코트 위 실제 슛·득점·리바운드·어시스트·스틸·파울 장면을 직접 판독해 분석·적재한다.
- 경기명·대회명이 팀명으로 들어간 9개 팀(`db.is_malformed_tournament_team()` 필터 대상: `결승_부천하이피`, `남초부_결승_장평초`, `26.08.29횡성한우컵-1경기`, `금천구대회`, `함양군수배`, `장배농구대회_일반부준결승전_딱좋아`, `협회장배농구대회_일반부6강_딱좋아` 등)은 DB 원본을 삭제하지 않고 보존해 두었으며, 추후 영상 분석 재개 시 실제 팀명으로 정정한다.

## 3. 런칭 전 할 일 관리
- 런칭 전 미구현 기능·QA·개선 과제는 **`PRE_LAUNCH_TODO.md`**에 모아서 관리한다. 새로운 런칭 전 과제가 생기면 즉시 `PRE_LAUNCH_TODO.md`에 추가·갱신한다.
- **응답 끝 미답변 누적 규칙** *(2026-12-17 사용자 지시)*: 앞으로 모든 대화의 마지막에는 사용자가 아직 답변·확인·결정하지 않은 사항들을 누락 없이 누적 목록으로 정리해서 함께 알려준다. 해결된 항목은 목록에서 뺀다.
