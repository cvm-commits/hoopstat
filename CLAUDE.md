# HoopStat 프로젝트 필수 작업 규칙

## 1. 3개 AI 합의 원칙 (2026-12-11 사용자 영구 규칙)
- **사용자가 요청하는 모든 기능 설계·데이터 처리·구조 변경·문제 해결은 반드시 3개 AI(Antigravity + Claude CLI + Codex CLI)가 먼저 의논하고 합의한 뒤 진행한다.**
- Claude CLI: `claude.cmd -p --tools ""` (UTF-8 stdin)
- Codex CLI: `codex.cmd exec -s read-only -` (또는 작업 시 `-s workspace-write`)
- 합의된 결론과 근거를 사용자에게 짧고 명확하게 보고하고 실행한다.

## 2. 인프라 및 비용 원칙
- 프로덕션 DB: Google Cloud SQL PostgreSQL 16 (`hoopstat-pg`, 서울 `asia-northeast3`, `cvmax151515@gmail.com` 무료 크레딧)
- 프로덕션 웹: Google Cloud Run (`hoopstat-web`, 서울 `asia-northeast3`, https://tinyurl.com/2ant8meh)
- `hoopstat.db`는 GitHub에 커밋하지 않는다(`.gitignore` 유지).
- 영상 대량 분석은 API 비용 0원(Claude CLI 병렬 비전 분석 + `D:\hoopstat_tmp_sprint` 임시 폴더) 원칙을 지킨다.
