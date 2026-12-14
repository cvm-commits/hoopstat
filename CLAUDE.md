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
- **저장 위치 원칙 (2026-12-14 사용자 지침)**: 실행에 바로 쓰는 주요 코드·DB(`hoopstat.db` 등 소용량 핵심 파일)는 로컬(C 드라이브)에 유지하고, 용량이 크고 즉각 쓰지 않지만 보관해야 하는 대용량 백업·아카이브 데이터는 Google Drive(`cvmax1515@gmail.com` → `HoopStat_Backups/`, 폴더 ID `1GYjTR7jC9RawE_9EVhdCLDljObupocIQ`)에 업로드·검증 후 로컬에서 비운다.
- 경기명·대회명이 팀명으로 들어간 9개 팀(`db.is_malformed_tournament_team()` 필터 대상: `결승_부천하이피`, `남초부_결승_장평초`, `26.08.29횡성한우컵-1경기`, `금천구대회`, `함양군수배`, `장배농구대회_일반부준결승전_딱좋아`, `협회장배농구대회_일반부6강_딱좋아` 등)은 DB 원본을 삭제하지 않고 보존해 두었으며, 추후 영상 분석 재개 시 실제 팀명으로 정정한다.
