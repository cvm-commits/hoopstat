# HoopStat Cloud Run 배포 프롬프트 (다른 PC 안티그래비티 전달용)

> 사용법: 아래 **"복붙용 프롬프트"** 블록 전체를 다른 PC의 안티그래비티(또는 Claude/Codex CLI)에 그대로 붙여 넣는다.
> 사전 조건: 그 PC에 `git`, `gcloud` CLI(프로젝트 소유 계정 로그인), `python 3.10+` 가 있어야 한다.
> 이 PC에서 먼저 `git push origin main` 이 끝나 있어야 한다(ep6 변경분이 원격에 있어야 `git pull` 로 받아진다).

| 항목 | 값 |
|---|---|
| GCP 프로젝트 | `project-efdb55d1-dcff-44dd-85c` (`.firebaserc` 의 default) |
| Cloud Run 서비스 / 리전 | `hoopstat-web` / `asia-northeast3` (서울) |
| 공개 주소 | https://hoopstat.web.app (Firebase Hosting → Cloud Run 리라이트, `firebase.json`) |
| 빌드 방식 | 저장소 루트 `Dockerfile` (`requirements_web.txt` 에 `pillow` 포함 — OG 이미지 렌더에 필수) |
| 이번 배포 판 | 정적 자산 캐시 버전 `20261225w2` (Wave 2: 🎁 시즌 결산 카드 `/api/players/{id}/season-wrapped` · 커리어 하이·마일스톤 뱃지 · 경기 수훈선수(POTG)·경기 리포트·쿼터 흐름 · 최근 폼/주말 리포트 — 새 파일 `hs_story.py`(Dockerfile COPY 추가)) + (Wave 1: 팀 전적 0:0 무승부 제거 · `/similar` 500 수정 · 회원 탈퇴 · App Links · 공식 기록/팀 지도 페이징 · 폰트 경량화) + 관리자 첫 로그인 비밀번호 변경(`/admin`, `admin.js?v=20261224pin1`) |

### 대표님이 정한 환경변수 값 (2026-12-24)

| 환경변수 | 값 | 설명 |
|---|---|---|
| `HOOPSTAT_ADMIN_PIN` | `qwer1234` | **초기(임시) 관리자 비밀번호.** 배포 후 `/admin` 에 이 값으로 처음 로그인하면 "🔐 첫 로그인 비밀번호 변경" 창이 자동으로 뜬다 → 대표님이 직접 새 비밀번호로 바꾼다. 바꾼 뒤 `/admin` 은 새 비밀번호로만 열린다. |
| `HOOPSTAT_ALLOW_INDEX` | `0` | 구글·네이버 검색 노출 **차단 유지**. 런칭 결정 전에는 `1` 로 바꾸지 않는다. |
| `HOOPSTAT_AUTH_SECRET` | (무작위 생성) | 회원 로그인 토큰 서명키. 아래 [2] 의 명령으로 새로 만들어 넣는다. 값은 어디에도 적지 않는다. |

- 새벽 자동 수집 크론(GitHub Actions 4개: 일정·스탯·유튜브·뮤즈 동기화)은 `/admin` 에서 비밀번호를 바꾼 뒤에도 **환경변수 PIN(`qwer1234`)으로 계속 동작**한다.
  단, GitHub 저장소 시크릿 `HOOPSTAT_ADMIN_PIN` 이 Cloud Run 환경변수와 **같은 값**이어야 한다(시크릿이 없으면 워크플로가 `2026` 을 보내 403 으로 실패).
- 초기 PIN 은 이 문서에 적힌 값이므로 **배포 직후 가장 먼저 `/admin` 에서 변경**한다. 새 비밀번호는 DB(`admin_settings`)에 PBKDF2 해시로만 저장된다.
- 새 비밀번호를 잊었을 때: Cloud SQL 에서 `DELETE FROM admin_settings WHERE key = 'admin_pin_hash';` → 초기 PIN 으로 되돌아간다.

---

## 복붙용 프롬프트

```text
너는 HoopStat(https://hoopstat.web.app) 실서비스 배포 담당 엔지니어야. 아래 순서를 그대로, 한 단계씩 결과를 확인하면서 진행해 줘.
각 단계가 실패하면 다음 단계로 넘어가지 말고 원인(명령 출력 원문)을 보여 주고 멈춰. 비밀값(AUTH_SECRET·DB 접속 문자열·내가 새로 정한 관리자 비밀번호)은 절대 화면·로그·커밋에 남기지 마.
(HOOPSTAT_ADMIN_PIN=qwer1234 는 첫 로그인 때 바로 바꾸는 초기 임시값이라 아래에 그대로 적혀 있다.)

[고정 값]
- GCP 프로젝트: project-efdb55d1-dcff-44dd-85c
- Cloud Run 서비스: hoopstat-web / 리전: asia-northeast3
- 기대 캐시 버전: 20261225w2

[0. 사전 점검]
1) 저장소 폴더(hoopstat)로 이동해서 `git status` 로 작업 트리가 깨끗한지 확인해. 커밋 안 된 변경이 있으면 건드리지 말고 나에게 먼저 물어봐.
2) `gcloud auth list` 로 로그인 계정을, `gcloud config get-value project` 로 프로젝트를 확인해. 프로젝트가 다르면
   `gcloud config set project project-efdb55d1-dcff-44dd-85c` 를 실행해.
3) `gcloud run services describe hoopstat-web --region asia-northeast3 --format="value(status.latestReadyRevisionName,status.url)"`
   로 현재 리비전 이름을 적어 둬(문제가 생기면 이 리비전으로 되돌린다).

[1. 최신 코드 받기]
1) `git pull origin main`
2) 아래가 모두 맞는지 확인해. 하나라도 아니면 멈추고 알려 줘.
   - `web_static/index.html` 안에 `app.js?v=20261225w2` 와 `styles.css?v=20261225w2` 가 있다.
   - `web_static/account_deletion.html` 과 `web_static/account_deletion.js` 파일이 있다(회원 탈퇴 페이지).
   - `requirements_web.txt` 에 `pillow` 줄이 있다.
   - `hs_story.py` 파일이 있고 `Dockerfile` 의 COPY 줄에 `hs_story.py` 가 들어 있다(Wave 2, 빠지면 서버가 import 오류로 뜨지 않는다).
   - `verify_live_deploy.py` 파일이 있다.
3) 로컬 검증(운영 DB를 건드리지 않는 임시 SQLite 테스트):
   - `python -m py_compile web_server.py db.py hs_story.py refresh_pg_summary_cache.py swarm_video_helper.py verify_live_deploy.py tests/test_web_qa.py`
   - `node --check web_static/app.js` · `node --check web_static/admin.js` · `node --check web_static/account_deletion.js`   (node 가 없으면 건너뛰어도 된다)
   - `python -m unittest tests/test_web_qa.py`   → 전부 OK 여야 배포한다.
   (테스트에 필요한 패키지가 없으면 `pip install -r requirements_web.txt httpx` 후 다시 실행)

[2. 환경변수 확인 — 값은 출력하지 말 것]
1) 현재 설정된 환경변수 "이름만" 확인해:
   `gcloud run services describe hoopstat-web --region asia-northeast3 --format="value(spec.template.spec.containers[0].env[].name)"`
2) `DATABASE_URL` 이 목록에 있어야 한다(Cloud SQL `hoopstat-pg` 연결). 없으면 배포하지 말고 멈춰.
3) 이번 배포에서 넣을 값(대표 지정):
   - `HOOPSTAT_ADMIN_PIN=qwer1234`  ← 초기 관리자 비밀번호. 목록에 없거나 다른 값이어도 이 값으로 맞춘다.
     (이미 /admin 에서 비밀번호를 바꾼 적이 있으면 /admin 로그인은 계속 "바꾼 비밀번호"로 되고, 이 값은 크론 동기화용으로만 쓰인다.)
   - `HOOPSTAT_ALLOW_INDEX=0`       ← 구글·네이버 검색 노출 차단 유지. 절대 1 로 넣지 마.
   - `HOOPSTAT_AUTH_SECRET`         ← 목록에 **없을 때만** 새로 만든다. 값은 화면에 출력하지 말고 셸 변수로만 다뤄:
       bash:        AUTH_SECRET="$(python -c "import secrets; print(secrets.token_urlsafe(48))")"
       PowerShell:  $AUTH_SECRET = python -c "import secrets; print(secrets.token_urlsafe(48))"
     주의: `HOOPSTAT_AUTH_SECRET` 을 "바꾸면" 기존 회원의 로그인 토큰이 모두 무효가 되어 다시 로그인해야 한다. 이미 설정돼 있으면 그대로 둬.
4) [3] 의 배포 명령에 붙일 옵션:
   - AUTH_SECRET 이 이미 있을 때:  `--update-env-vars "HOOPSTAT_ADMIN_PIN=qwer1234,HOOPSTAT_ALLOW_INDEX=0"`
   - AUTH_SECRET 을 새로 만들 때:  `--update-env-vars "HOOPSTAT_ADMIN_PIN=qwer1234,HOOPSTAT_ALLOW_INDEX=0,HOOPSTAT_AUTH_SECRET=$AUTH_SECRET"`
   - 반드시 `--update-env-vars` 를 써라. `--set-env-vars` 는 DATABASE_URL 등 기존 변수를 전부 지운다.
5) GitHub 저장소 시크릿 `HOOPSTAT_ADMIN_PIN` 이 Cloud Run 과 같은 값(qwer1234)인지 나(사용자)에게 확인해 달라고 알려 줘.
   (GitHub → Settings → Secrets and variables → Actions. `gh` CLI 가 로그인돼 있으면 `gh secret set HOOPSTAT_ADMIN_PIN --body "qwer1234"` 로 맞출 수 있다.
    값이 다르거나 없으면 새벽 자동 수집 크론 4개가 403 으로 실패한다.)

[3. 이미지 재빌드 + 배포]
저장소 루트에서 실행(루트 Dockerfile 로 Cloud Build 가 이미지를 새로 만들고, pillow·나눔 폰트가 포함된다):

   gcloud run deploy hoopstat-web --source . --region asia-northeast3 --project project-efdb55d1-dcff-44dd-85c --quiet

- 위 명령 끝에 [2]-4) 의 `--update-env-vars "..."` 를 붙인다.
- 배포가 끝나면 환경변수 "이름만" 다시 확인해 `HOOPSTAT_ADMIN_PIN`, `HOOPSTAT_ALLOW_INDEX`, `HOOPSTAT_AUTH_SECRET`, `DATABASE_URL` 이 모두 있는지 본다.
- 끝나면 출력된 새 리비전 이름과 "Serving 100 percent of traffic" 문구를 확인해.
- Firebase Hosting 설정(firebase.json)은 바뀌지 않았으므로 `firebase deploy` 는 필요 없다.

[4. 배포 스모크 검증]
1) 60초 기다린 뒤(홈 HTML CDN 캐시 s-maxage=60) 실행:

   python verify_live_deploy.py

2) 마지막 줄이 "✔ 배포 검증 통과" 이고 실패(FAIL) 0건이어야 한다.
   - "정적 자산 캐시 버전" 만 실패하면 CDN 캐시가 아직 남은 것일 수 있으니 2분 뒤 한 번만 다시 실행해.
   - "/api/og/default.png" 가 단색 폴백 경고면 이미지에 pillow 가 빠진 것이다 → requirements_web.txt 확인 후 [3] 재실행.
   - 그 밖의 FAIL 이 남으면 [5] 로 롤백하고 FAIL 줄 원문을 나에게 보여 줘.
3) 추가로 Cloud Run 직접 주소도 한 번 점검해:
   `python verify_live_deploy.py --url <[0]-3) 에서 본 status.url>`
4) 검색 차단 확인: `curl -s https://hoopstat.web.app/robots.txt` 결과에 `Disallow: /` 가 있고,
   `curl -sI https://hoopstat.web.app/ | grep -i x-robots-tag` 결과에 `noindex` 가 있어야 한다(HOOPSTAT_ALLOW_INDEX=0).
5) Wave 1 후속(팀 전적 재집계) — 배포 스모크 검증이 통과한 뒤에만 진행해:
   - 이번 판부터 점수 없는 0:0(분석 대기) 경기는 무승부로 세지 않는다. 운영 DB 의 사전 집계표(team_summary_cache)는 옛 규칙으로 만들어져 있어서,
     새 서버는 그 표를 쓰지 않고 요청 때마다 직접 계산한다(화면 숫자는 바로 맞지만 첫 응답이 느리다).
   - 사전 집계표를 새 규칙으로 다시 만들려면 운영 DB 접속 환경변수(DATABASE_URL)가 설정된 셸에서 `python refresh_pg_summary_cache.py` 를 1회 실행해야 한다.
     이 작업은 운영 DB 에 쓰기를 하므로 **나(사용자)에게 먼저 실행 여부를 물어보고**, 허락하면 실행해. 접속 문자열은 화면·로그에 출력하지 마.
   - 재집계 후에는 /admin → 대시보드의 [라이브 캐시 즉시 갱신] 버튼을 한 번 눌러 서버 메모리 캐시를 새로 채워 달라고 나에게 안내해 줘.
6) 나(사용자)에게 이렇게 안내해 줘: "https://hoopstat.web.app/admin 에 초기 비밀번호 qwer1234 로 로그인하면
   '🔐 첫 로그인 비밀번호 변경' 창이 뜹니다. 현재 비밀번호(qwer1234)와 새 비밀번호(8자 이상)를 입력해 지금 바로 바꿔 주세요.
   바꾼 뒤에는 새 비밀번호로만 로그인되고, 오른쪽 위 [비밀번호 변경] 버튼으로 언제든 다시 바꿀 수 있습니다."
   새 비밀번호는 나만 알면 되니 너에게 알려 달라고 하지 마.

[5. 문제 시 롤백]
   gcloud run services update-traffic hoopstat-web --region asia-northeast3 --to-revisions <[0]-3) 에서 적어 둔 이전 리비전>=100

[6. 보고]
아래를 한국어로 짧게 정리해 줘:
- pull 로 받은 커밋 범위(이전 HEAD → 새 HEAD), 새 Cloud Run 리비전 이름
- 환경변수 HOOPSTAT_ADMIN_PIN / HOOPSTAT_ALLOW_INDEX / HOOPSTAT_AUTH_SECRET 설정 여부(AUTH_SECRET 값은 쓰지 말 것, 새로 만들었는지 여부만)
- GitHub 시크릿 HOOPSTAT_ADMIN_PIN 일치 확인 여부, 검색 차단(robots.txt · X-Robots-Tag) 확인 결과
- verify_live_deploy.py 결과(통과/실패/경고 건수와 FAIL·WARN 줄 원문)
- 팀 전적 재집계(refresh_pg_summary_cache.py) 실행 여부와 결과(실행하지 않았다면 그 사유)
- 롤백했다면 그 사유
```

---

## 배포 후 사람이 직접 확인할 것 (자동 검증 밖)

- [ ] 아이폰 사파리로 https://hoopstat.web.app 접속 → 하단 **"📲 홈 화면에 추가"** 배너 표시 / "다시 보지 않기" 후 재접속 시 미표시
- [ ] 카카오톡 인앱 브라우저로 접속 → 배너 문구가 "Safari로 열기" 안내로 바뀌는지
- [ ] 경기 상세·선수 상세 **"📋 단톡방 요약 복사"** → 카톡 대화창에 붙여넣기(줄바꿈·링크 미리보기)
- [ ] 로그인 후 선수/팀 찜 → 다른 기기에서 같은 계정으로 로그인하면 그대로 보이는지 (`user_favorites` 테이블은 첫 호출 때 자동 생성)
- [ ] 팀 페이지 **"⚔️ 상대팀 맞대결 전적 비교"** 에서 상대팀 선택 → 전적·최근 경기 표시
- [ ] 선수 상세 **"📈 최근 10경기 득점 · 공헌도(EFF) 성장 추이"** 차트(2경기 이상 뛴 선수)
- [ ] `/admin` 에 초기 비밀번호 `qwer1234` 로 로그인 → **"🔐 첫 로그인 비밀번호 변경"** 창이 자동으로 뜨는지 → 새 비밀번호로 변경
- [ ] 변경 후: 로그아웃 → 초기 비밀번호(`qwer1234`)로는 로그인 **안 됨**, 새 비밀번호로는 로그인되고 5개 탭(대시보드·선수·신청/문의·정정/삭제·회원)이 모두 열리는지
- [ ] 다음 날 GitHub Actions(일정·스탯·유튜브·뮤즈 동기화) 실행 결과가 초록색(성공)인지 — 비밀번호를 바꿔도 크론은 환경변수 PIN 으로 계속 동작
- [ ] 구글·네이버에서 `site:hoopstat.web.app` 검색 시 결과가 없는지(검색 차단 유지)
- [ ] **(Wave 1)** 팀 순위·팀 페이지에서 `0승 0패 N무` 같은 가짜 무승부가 사라졌는지(점수 없는 분석 대기 경기는 전적에서 제외)
- [ ] **(Wave 1)** 선수 상세 → "같은 이름의 다른 기록" 영역이 오류 없이 열리는지(운영 PostgreSQL 에서 500 이 나던 곳)
- [ ] **(Wave 1)** 로그인 → 메뉴의 **회원 탈퇴** → `/account-deletion` 에서 테스트 계정으로 비밀번호 확인 후 탈퇴 → 같은 이메일로 다시 가입되는지
- [ ] **(Wave 1)** PC 화면 너비 1024~1536px 에서 상단 **"+ 영상 등록"**(좁으면 "+ 등록") 버튼이 잘리지 않는지, 휴대폰 선수 상세가 좌우로 밀리지 않는지
- [ ] **(Wave 1)** 안드로이드/아이폰 **앱 안에서는** "📲 홈 화면에 추가" 배너·"앱 설치" 버튼이 보이지 않는지(사파리·크롬에서는 그대로 보임)
- [ ] **(Wave 1)** 스토어 등록 후: Cloud Run 환경변수 `HOOPSTAT_ANDROID_SHA256`(Play Console 앱 서명 SHA-256, 여러 개면 쉼표), `HOOPSTAT_APPLE_TEAM_ID`(Apple 팀 ID 10자리) 설정 →
      `/.well-known/assetlinks.json`, `/.well-known/apple-app-site-association` 에 앱 정보가 채워지는지(미설정이어도 빈 구조의 유효한 JSON 으로 응답)

## `verify_live_deploy.py` 가 점검하는 항목

`/`(캐시 버전·og:image) · `/admin` · `/signup` · `/login`(no-store) · `/privacy` · `/terms` · `/request-removal` · `/account-deletion` · `/manifest.json` · `/sw.js` ·
`/sitemap.xml`(팀 URL 포함 여부) · `/robots.txt` · `/api/og/default.png`(PNG 시그니처·1200x630) · `/api/rankings/players` · `/api/rankings/teams` ·
`/api/players/{id}/similar`(운영 DB 500 재발 감시) · `/api/official-records`(100건 페이징) · `/api/teams/directory`(경량 응답) · `/api/teams/profile` · `/api/teams/h2h` ·
`/.well-known/assetlinks.json` · `/.well-known/apple-app-site-association` · `/docs`·`/openapi.json` 404 · `/api/auth/me` no-store · `/api/user/favorites` 401·no-store · `/api/admin/overview` 차단.
모두 읽기 전용 GET 이며 서버 데이터를 바꾸지 않는다. 옵션: `--url`, `--expect-version`, `--timeout`, `--no-color`.
