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
| 이번 배포 판 | 정적 자산 캐시 버전 `20261224ep6` |

---

## 복붙용 프롬프트

```text
너는 HoopStat(https://hoopstat.web.app) 실서비스 배포 담당 엔지니어야. 아래 순서를 그대로, 한 단계씩 결과를 확인하면서 진행해 줘.
각 단계가 실패하면 다음 단계로 넘어가지 말고 원인(명령 출력 원문)을 보여 주고 멈춰. 비밀값(PIN·시크릿·DB 접속 문자열)은 절대 화면·로그·커밋에 남기지 마.

[고정 값]
- GCP 프로젝트: project-efdb55d1-dcff-44dd-85c
- Cloud Run 서비스: hoopstat-web / 리전: asia-northeast3
- 기대 캐시 버전: 20261224ep6

[0. 사전 점검]
1) 저장소 폴더(hoopstat)로 이동해서 `git status` 로 작업 트리가 깨끗한지 확인해. 커밋 안 된 변경이 있으면 건드리지 말고 나에게 먼저 물어봐.
2) `gcloud auth list` 로 로그인 계정을, `gcloud config get-value project` 로 프로젝트를 확인해. 프로젝트가 다르면
   `gcloud config set project project-efdb55d1-dcff-44dd-85c` 를 실행해.
3) `gcloud run services describe hoopstat-web --region asia-northeast3 --format="value(status.latestReadyRevisionName,status.url)"`
   로 현재 리비전 이름을 적어 둬(문제가 생기면 이 리비전으로 되돌린다).

[1. 최신 코드 받기]
1) `git pull origin main`
2) 아래가 모두 맞는지 확인해. 하나라도 아니면 멈추고 알려 줘.
   - `web_static/index.html` 안에 `app.js?v=20261224ep6` 와 `styles.css?v=20261224ep6` 가 있다.
   - `requirements_web.txt` 에 `pillow` 줄이 있다.
   - `verify_live_deploy.py` 파일이 있다.
3) 로컬 검증(운영 DB를 건드리지 않는 임시 SQLite 테스트):
   - `python -m py_compile web_server.py db.py swarm_video_helper.py verify_live_deploy.py tests/test_web_qa.py`
   - `python -m unittest tests/test_web_qa.py`   → 전부 OK 여야 배포한다.
   (테스트에 필요한 패키지가 없으면 `pip install -r requirements_web.txt httpx` 후 다시 실행)

[2. 환경변수 확인 — 값은 출력하지 말 것]
1) 현재 설정된 환경변수 "이름만" 확인해:
   `gcloud run services describe hoopstat-web --region asia-northeast3 --format="value(spec.template.spec.containers[0].env[].name)"`
2) `DATABASE_URL` 이 목록에 있어야 한다(Cloud SQL `hoopstat-pg` 연결). 없으면 배포하지 말고 멈춰.
3) `HOOPSTAT_ADMIN_PIN`, `HOOPSTAT_AUTH_SECRET` 가 목록에 없으면 나(사용자)에게 값을 물어봐. 내가 값을 주면 [3] 의 배포 명령에
   `--update-env-vars "HOOPSTAT_ADMIN_PIN=<내가 준 값>,HOOPSTAT_AUTH_SECRET=<내가 준 값>"` 를 덧붙여.
   - PIN 은 기본값(2026)이 아닌 6자리 이상, AUTH_SECRET 은 32자 이상 무작위 문자열이어야 한다.
     (새로 만들 때: `python -c "import secrets; print(secrets.token_urlsafe(48))"`)
   - 주의: `HOOPSTAT_AUTH_SECRET` 을 "바꾸면" 기존 회원의 로그인 토큰이 모두 무효가 되어 다시 로그인해야 한다. 이미 설정돼 있으면 그대로 둬.
   - 반드시 `--update-env-vars` 를 써라. `--set-env-vars` 는 DATABASE_URL 등 기존 변수를 전부 지운다.
   - 이미 둘 다 설정돼 있으면 환경변수 옵션 없이 배포한다.

[3. 이미지 재빌드 + 배포]
저장소 루트에서 실행(루트 Dockerfile 로 Cloud Build 가 이미지를 새로 만들고, pillow·나눔 폰트가 포함된다):

   gcloud run deploy hoopstat-web --source . --region asia-northeast3 --project project-efdb55d1-dcff-44dd-85c --quiet

- 환경변수를 새로 넣어야 하면 위 명령 끝에 [2]-3) 의 `--update-env-vars "..."` 를 붙인다.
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

[5. 문제 시 롤백]
   gcloud run services update-traffic hoopstat-web --region asia-northeast3 --to-revisions <[0]-3) 에서 적어 둔 이전 리비전>=100

[6. 보고]
아래를 한국어로 짧게 정리해 줘:
- pull 로 받은 커밋 범위(이전 HEAD → 새 HEAD), 새 Cloud Run 리비전 이름
- 환경변수 HOOPSTAT_ADMIN_PIN / HOOPSTAT_AUTH_SECRET 설정 여부(값은 쓰지 말 것)
- verify_live_deploy.py 결과(통과/실패/경고 건수와 FAIL·WARN 줄 원문)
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
- [ ] `/admin` 에 새 PIN 으로 로그인되는지

## `verify_live_deploy.py` 가 점검하는 항목

`/`(캐시 버전·og:image) · `/admin` · `/signup` · `/login`(no-store) · `/privacy` · `/terms` · `/request-removal` · `/manifest.json` · `/sw.js` ·
`/sitemap.xml`(팀 URL 포함 여부) · `/robots.txt` · `/api/og/default.png`(PNG 시그니처·1200x630) · `/api/rankings/players` · `/api/rankings/teams` ·
`/api/teams/profile` · `/api/teams/h2h` · `/docs`·`/openapi.json` 404 · `/api/auth/me` no-store · `/api/user/favorites` 401·no-store · `/api/admin/overview` 차단.
모두 읽기 전용 GET 이며 서버 데이터를 바꾸지 않는다. 옵션: `--url`, `--expect-version`, `--timeout`, `--no-color`.
