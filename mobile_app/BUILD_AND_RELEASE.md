# HoopStat 훕스탯 앱 — 빌드 · 스토어 출시 가이드

개발 경험이 없어도 순서대로 따라 하면 Google Play와 App Store에 올릴 수 있도록 정리한 문서입니다.

- 앱 이름: **HoopStat 훕스탯** (iPhone 홈 화면 표시명: **훕스탯**)
- 앱 ID(패키지명 / Bundle ID): **`app.hoopstat.mobile`** — 스토어에 한 번 올리면 바꿀 수 없습니다.
- 이 앱은 실서비스 **https://hoopstat.web.app** 을 그대로 보여 줍니다.
  **웹을 배포하면 앱 화면도 즉시 바뀝니다.** 화면·기능 수정 때문에 앱을 다시 심사받을 필요가 없습니다.
  앱을 다시 빌드해야 하는 경우는 아이콘·앱 이름·권한·플러그인처럼 "앱 껍데기"를 바꿀 때뿐입니다.

---

## 0. 한눈에 보는 전체 흐름

| 단계 | Android (Google Play) | iOS (App Store) |
|---|---|---|
| 필요한 컴퓨터 | 지금 쓰는 Windows PC | **Mac 필수** (없으면 9장 GitHub Actions 참고) |
| 계정 비용 | 25달러 (1회) | 연 99달러 (약 129,000원) |
| 만드는 파일 | `.aab` | Xcode에서 바로 업로드 |
| 심사 기간(보통) | 수 시간 ~ 7일 | 1 ~ 3일 |

> **먼저 알아 둘 것 — 새 개인 개발자 계정의 Play 테스트 요건**
> 개인 명의로 새로 만든 Google Play 개발자 계정은 정식 출시 전에 **비공개 테스트를 테스터 12명 이상, 14일 연속**으로 진행해야 합니다. 출시 일정에 최소 2~3주를 잡아 두세요. (사업자 명의 "조직" 계정은 해당 없음)

---

## 1. 폴더 구조

```
D:\hoopstat\mobile_app\
├─ capacitor.config.ts     앱 ID · 이름 · 접속 주소 설정
├─ package.json            사용하는 Capacitor 플러그인 목록
├─ www\
│   ├─ index.html          인터넷이 끊겼을 때 보이는 오프라인 안내 화면
│   └─ native-bridge.js    뒤로가기 · 딥링크 · 외부 링크 · 공유 처리
├─ assets\                 아이콘 · 스플래시 원본 (icon-1024.png, splash-2732.png)
├─ scripts\generate_assets.py   아이콘 · 스플래시 자동 생성기
├─ android\                Android Studio로 여는 프로젝트
└─ ios\                    Xcode로 여는 프로젝트 (ios\App\App.xcworkspace)
```

---

## 2. 공통 준비 (처음 한 번)

C 드라이브 용량을 아끼기 위해 캐시·임시 파일을 모두 D 드라이브로 보냅니다.
**PowerShell**을 열고 아래를 그대로 붙여 넣으세요. (창을 새로 열 때마다 처음 4줄을 다시 실행)

```powershell
$env:TMP  = "D:\hoopstat_cache\tmp"
$env:TEMP = "D:\hoopstat_cache\tmp"
$env:GRADLE_USER_HOME = "D:\hoopstat_cache\gradle"     # Android 빌드 캐시(수 GB)도 D 드라이브로
cd D:\hoopstat\mobile_app

npm install --cache D:\hoopstat_cache\npm              # 처음 한 번, 또는 package.json이 바뀌었을 때
npx cap sync                                           # 설정·www 폴더를 android/ios에 반영
```

`mobile_app\.npmrc` 에 npm 캐시 위치가 이미 `D:\hoopstat_cache\npm` 으로 지정되어 있습니다.

### 자주 쓰는 명령

| 하고 싶은 일 | 명령 |
|---|---|
| 설정(`capacitor.config.ts`)이나 `www\` 를 고친 뒤 반영 | `npx cap sync` |
| 아이콘·스플래시 다시 만들기 | `python scripts\generate_assets.py` |
| Android Studio 열기 | `npx cap open android` |
| Xcode 열기 (Mac) | `npx cap open ios` |

---

## 3. Android — 빌드부터 Google Play 출시까지

### 3-1. Android Studio 설치와 프로젝트 열기

1. https://developer.android.com/studio 에서 **Android Studio 최신 버전**을 내려받아 설치합니다.
   - 설치 경로를 물으면 `D:\Android\AndroidStudio`, SDK 위치는 `D:\Android\Sdk` 로 지정하면 C 드라이브를 쓰지 않습니다.
   - Windows 검색 → "시스템 환경 변수 편집" → 환경 변수 → 새로 만들기:
     `GRADLE_USER_HOME` = `D:\hoopstat_cache\gradle`, `ANDROID_AVD_HOME` = `D:\Android\avd`
2. Android Studio 실행 → **Open** → **`D:\hoopstat\mobile_app\android`** 폴더 선택 → **Trust Project**.
3. 아래쪽에 "Gradle sync" 진행 표시가 끝날 때까지 기다립니다. (처음에는 10~20분, 필요한 SDK를 설치하겠냐고 물으면 모두 **Accept / Install**)

### 3-2. 내 휴대폰에서 먼저 실행해 보기

1. 휴대폰 **설정 → 휴대전화 정보 → 소프트웨어 정보 → 빌드번호를 7번 연속 터치** → 개발자 옵션이 켜집니다.
2. **설정 → 개발자 옵션 → USB 디버깅** 켜기 → USB 케이블로 PC에 연결 → 휴대폰에 뜨는 "허용" 누르기.
3. Android Studio 위쪽 기기 목록에 내 휴대폰이 보이면 초록색 ▶ (Run) 버튼을 누릅니다.
4. 확인할 것
   - [ ] 훕스탯 화면이 정상적으로 뜬다
   - [ ] 뒤로가기 버튼: 선수/경기 상세 → 이전 화면으로, 첫 화면에서는 "한 번 더 누르면 앱이 종료됩니다" 안내 후 종료
   - [ ] 비행기 모드로 켜면 오프라인 안내 화면이 뜨고, "다시 연결"이 동작한다
   - [ ] 유튜브 링크를 누르면 유튜브 앱으로 넘어간다
   - [ ] 상태바가 다크 네이비 색이고 화면 내용이 상태바에 가려지지 않는다

### 3-3. 서명키(keystore) 만들기 — **가장 중요**

서명키는 "이 앱의 주인이 나"라는 도장입니다.

1. Android Studio 메뉴 **Build → Generate Signed App Bundle or APK…**
2. **Android App Bundle** 선택 → Next
3. **Create new…** 클릭 후 입력
   - Key store path: `D:\hoopstat_keys\hoopstat-upload.jks` (프로젝트 폴더 **밖**에 저장)
   - Password: 강한 비밀번호 (두 칸 동일하게)
   - Alias: `hoopstat-upload`
   - Validity: `25` (년)
   - First and Last Name: 대표자 이름 / Organization: HoopStat / Country Code: `KR`
4. OK를 누르면 키 파일이 만들어집니다.

> ⚠️ **절대 잃어버리면 안 되는 두 가지: `hoopstat-upload.jks` 파일과 비밀번호.**
> - 비밀번호 관리자에 비밀번호를 적고, 키 파일은 Google Drive `HoopStat_Backups/` 와 USB에 각각 백업하세요.
> - **GitHub에는 절대 올리지 않습니다.** (`mobile_app\.gitignore` 가 `*.jks`, `*.keystore` 를 막고 있습니다)
> - Play Console의 **Play 앱 서명**(기본 사용)을 쓰면 업로드 키를 잃어버려도 Google에 재설정을 요청할 수 있습니다. 첫 업로드 때 반드시 사용으로 두세요.

### 3-4. `.aab` 파일 만들기

1. 새 버전을 올릴 때마다 `android\app\build.gradle` 의 두 값을 올립니다.
   ```
   versionCode 1        ← 올릴 때마다 +1 (2, 3, 4 …) 같은 숫자로는 다시 못 올립니다
   versionName "1.0"    ← 사용자에게 보이는 버전 (1.0.1, 1.1 …)
   ```
2. **Build → Generate Signed App Bundle or APK… → Android App Bundle → Next**
3. 방금 만든 키 파일과 비밀번호 입력 → Next → **release** 선택 → **Create**
4. 완성 파일: **`D:\hoopstat\mobile_app\android\app\release\app-release.aab`**

### 3-5. Google Play Console 출시

1. https://play.google.com/console 접속 → 개발자 계정 만들기 (25달러, 본인 인증 1~2일 소요)
2. **앱 만들기** → 앱 이름 `HoopStat 훕스탯`, 기본 언어 한국어, 앱 / 무료 선택
3. 왼쪽 **대시보드의 "앱 설정" 할 일 목록**을 위에서부터 모두 채웁니다.
   - 개인정보처리방침 URL: `https://hoopstat.web.app/privacy.html`
   - 앱 액세스 권한: 로그인 없이 볼 수 있으면 "제한 없음", 로그인 전용 기능이 있으면 심사용 테스트 계정 제공
   - 광고 여부, 콘텐츠 등급 설문, 타겟 연령층(만 13세 이상 권장 — 아동 대상 앱으로 분류되면 요건이 크게 늘어납니다)
   - **데이터 보안(Data safety)**: 수집 항목(이메일·이름 등 회원가입 정보, 즐겨찾기)을 사실대로 입력
   - **계정 삭제**: 회원가입 기능이 있으므로 "계정 삭제를 요청할 수 있는 웹 주소"가 필요합니다
4. **스토어 등록정보** 작성
   - 앱 아이콘 512×512: `mobile_app\assets\play-store-icon-512.png`
   - 그래픽 이미지 1024×500 1장, 휴대전화 스크린샷 2장 이상(실제 앱 화면 캡처)
   - 간단한 설명(80자), 자세한 설명
5. **테스트 → 비공개 테스트** → 새 버전 만들기 → `app-release.aab` 업로드 → 테스터 이메일 12명 이상 등록 → 14일 유지
   (조직 계정이면 이 단계는 건너뛰고 내부 테스트로 간단히 확인만 해도 됩니다)
6. **프로덕션 → 새 버전 만들기** → 같은 `.aab` 선택(또는 새 버전 업로드) → 출시 노트 작성 → **검토를 위해 전송**
7. 심사를 통과하면 자동으로 스토어에 공개됩니다.

---

## 4. iOS — 빌드부터 App Store 심사까지

### 4-1. 준비물

- **Mac** + **Xcode 최신 버전**(Mac App Store에서 무료 설치)
- **Apple Developer Program** 가입: https://developer.apple.com/programs/ (연 99달러, 승인 1~2일)
- Mac 터미널에서 한 번만 설치:
  ```bash
  brew install node cocoapods        # Homebrew가 없으면 https://brew.sh 먼저 설치
  ```

### 4-2. 프로젝트 가져와서 열기 (Mac)

```bash
git clone <저장소 주소> && cd hoopstat/mobile_app      # 또는 mobile_app 폴더를 USB/클라우드로 복사
npm install
npx cap sync ios                                       # iOS 라이브러리(Pods)까지 자동 설치
open ios/App/App.xcworkspace                           # ← .xcodeproj 가 아니라 .xcworkspace 를 엽니다
```

> `App.xcworkspace` 는 Windows에서 만들어 둔 뼈대이며, Mac에서 `npx cap sync ios`(내부적으로 `pod install`)를 한 번 실행해야 라이브러리가 연결되어 빌드됩니다.

### 4-3. 서명 설정

1. Xcode 왼쪽 맨 위 파란 **App** 아이콘 → 가운데 **TARGETS → App** → **Signing & Capabilities** 탭
2. **Automatically manage signing** 체크
3. **Team** 에서 Apple Developer 계정(팀) 선택 — 목록에 없으면 Xcode → Settings → Accounts 에서 Apple ID 추가
4. Bundle Identifier 가 `app.hoopstat.mobile` 인지 확인 → 빨간 오류가 없으면 완료

### 4-4. 내 iPhone에서 실행해 보기

1. iPhone을 케이블로 연결 → iPhone에서 "이 컴퓨터를 신뢰" → **설정 → 개인정보 보호 및 보안 → 개발자 모드** 켜기
2. Xcode 위쪽 기기 선택에서 내 iPhone 선택 → ▶ 버튼
3. 확인할 것
   - [ ] 홈 화면 앱 이름이 **훕스탯** 으로 보인다
   - [ ] 상태바(시계·배터리)가 어두운 네이비 배경 위에 흰색으로 보이고, 화면이 노치에 가려지지 않는다
   - [ ] 비행기 모드에서 오프라인 안내 화면이 뜨고 "다시 연결"이 동작한다
   - [ ] Safari 주소창에 `hoopstat://player/1` 입력 → 앱이 열리며 해당 선수 화면으로 이동한다

### 4-5. TestFlight 업로드

1. https://appstoreconnect.apple.com → **앱 → + → 신규 앱**
   - 플랫폼 iOS / 이름 `HoopStat 훕스탯` / 기본 언어 한국어 / 번들 ID `app.hoopstat.mobile` / SKU `hoopstat-ios`
2. Xcode 위쪽 기기 선택을 **Any iOS Device (arm64)** 로 변경
3. 새 버전을 올릴 때마다 **TARGETS → App → General** 의 **Version**(예: 1.0)과 **Build**(1, 2, 3 … 매번 +1)를 올립니다.
4. 메뉴 **Product → Archive** → 끝나면 Organizer 창 → **Distribute App → App Store Connect → Upload**
5. 10~30분 뒤 App Store Connect **TestFlight** 탭에 빌드가 나타납니다. 내부 테스터(본인 포함)를 추가하면 iPhone의 **TestFlight 앱**으로 설치해 볼 수 있습니다.

### 4-6. App Store 심사 제출

1. App Store Connect → 앱 → **배포** 탭에서 입력
   - 스크린샷: 6.9형 iPhone 필수(시뮬레이터 `iPhone Pro Max` 에서 캡처), iPad를 지원하면 13형 iPad도 필요
   - 설명, 키워드, 지원 URL, **개인정보처리방침 URL** `https://hoopstat.web.app/privacy.html`
   - **앱이 수집하는 개인정보**(App Privacy) 설문, 연령 등급 설문
   - 심사 정보: 연락처, 로그인이 필요한 기능이 있으면 **심사용 테스트 계정**
2. **빌드** 항목에서 TestFlight에 올라온 빌드를 선택 → **심사에 추가 → 제출**
3. 통과하면 "수동 출시" 또는 "자동 출시" 설정에 따라 공개됩니다.

---

## 5. 심사에서 자주 걸리는 부분 (제출 전에 꼭 확인)

| 위험 | 내용 | 대응 |
|---|---|---|
| **Apple 4.2 최소 기능** | "웹사이트를 그대로 감싼 앱"은 반려될 수 있습니다. **가장 큰 위험입니다.** | 앱 전용 기능(오프라인 화면, 딥링크, 네이티브 공유, 뒤로가기)이 이미 들어 있습니다. 심사 메모에 이 점을 적고, 반려되면 **푸시 알림(즐겨찾기 팀 경기 결과)** 같은 네이티브 기능 추가를 검토합니다. |
| **계정 삭제** (Apple 5.1.1(v), Google 동일) | 회원가입이 있으면 앱 안에서 계정을 삭제할 수 있어야 합니다. | 웹의 내 정보 화면에 "회원 탈퇴"가 있는지 확인. 없으면 제출 전에 웹에 추가 |
| **소셜 로그인** | Google 로그인은 앱 내 웹뷰에서 차단됩니다. 타사 소셜 로그인을 쓰면 Apple은 "Apple로 로그인"도 요구합니다(4.8). | 현재 이메일 로그인만 쓴다면 해당 없음. 소셜 로그인을 추가할 때 개발자에게 알려 주세요 |
| **미성년자 정보** | 초·중·고 선수의 이름·기록이 노출됩니다. | 개인정보처리방침에 수집·게시 근거와 삭제 요청 방법(`/request_removal.html`)을 명시하고, 연령 등급·타겟 연령 설문에 사실대로 답합니다 |
| **권한 문구** | 카메라·사진 권한 설명이 실제 기능과 맞아야 합니다. | `ios\App\App\Info.plist` 에 한국어 문구가 들어 있습니다. 해당 기능을 쓰지 않게 되면 문구도 삭제하세요 |

---

## 6. 딥링크

| 주소 | 열리는 화면 | 상태 |
|---|---|---|
| `hoopstat://player/123` | 선수 123 상세 | ✅ 바로 동작 |
| `hoopstat://game/456` | 경기 456 상세 | ✅ 바로 동작 |
| `hoopstat://team/팀명` | 팀 페이지 | ✅ 바로 동작 |
| `https://hoopstat.web.app/...` | 웹 링크를 앱으로 열기 | ⏳ 아래 웹 설정 후 동작 |

`https://` 링크를 앱으로 자동 연결하려면 **웹 서버에 인증 파일 2개**를 올려야 합니다. (웹 쪽 작업이라 이번 앱 작업 범위에서는 제외했습니다)

1. **Android** — `https://hoopstat.web.app/.well-known/assetlinks.json`
   ```json
   [{
     "relation": ["delegate_permission/common.handle_all_urls"],
     "target": {
       "namespace": "android_app",
       "package_name": "app.hoopstat.mobile",
       "sha256_cert_fingerprints": ["<Play Console → 설정 → 앱 서명 → 앱 서명 키 인증서의 SHA-256 지문>"]
     }
   }]
   ```
2. **iOS** — `https://hoopstat.web.app/.well-known/apple-app-site-association` (확장자 없음, `Content-Type: application/json`)
   ```json
   { "applinks": { "details": [{ "appIDs": ["<팀ID>.app.hoopstat.mobile"], "components": [{ "/": "/*" }] }] } }
   ```
   그리고 Xcode **Signing & Capabilities → + Capability → Associated Domains** 에 `applinks:hoopstat.web.app` 추가.

파일을 올리기 전에도 앱은 정상 동작하며, `hoopstat://` 링크는 영향이 없습니다.

---

## 7. 아이콘 · 스플래시 바꾸기

```powershell
cd D:\hoopstat\mobile_app
python scripts\generate_assets.py
```

- 한 번 실행하면 `assets\icon-1024.png`, `assets\splash-2732.png` 를 만들고 Android(`mipmap-*`, `drawable*\splash.png`)와 iOS(`AppIcon.appiconset`, `Splash.imageset`)에 크기별로 배치합니다.
- 디자인(색·글자)을 바꾸려면 `scripts\generate_assets.py` 위쪽의 색상 값과 `draw_ball`, `make_splash` 함수를 수정한 뒤 다시 실행합니다.
- iOS 아이콘은 1024×1024 한 장만 넣으면 Xcode가 모든 크기를 자동으로 만들어 줍니다.

---

## 8. 설정을 바꾸고 싶을 때

| 바꿀 것 | 위치 |
|---|---|
| 접속 주소(도메인 이전 등) | `capacitor.config.ts` 의 `server.url`, `allowNavigation` + `www\index.html` · `www\native-bridge.js` 의 주소 + `AndroidManifest.xml` 의 `android:host` + `MainActivity.java` 의 `SITE_HOST` |
| 오프라인 화면 문구 | `www\index.html` |
| 뒤로가기 · 딥링크 · 외부 링크 동작 | `www\native-bridge.js` |
| Android 권한 · 딥링크 | `android\app\src\main\AndroidManifest.xml` |
| iOS 표시명 · 권한 문구 | `ios\App\App\Info.plist` |

수정 후에는 항상 **`npx cap sync`** → 다시 빌드합니다.

> **웹 개발 시 참고**: 앱 안에서는 `window.HoopStatNative` 가 존재합니다.
> `HoopStatNative.share({ title, text, url })`, `HoopStatNative.openExternal(url)` 을 호출하면 네이티브 공유 시트·외부 앱 열기를 쓸 수 있고, `if (window.HoopStatNative)` 로 앱 여부를 구분할 수 있습니다.

---

## 9. Mac이 없을 때 — GitHub Actions macOS 러너

Mac 없이도 GitHub가 빌려주는 macOS 컴퓨터에서 iOS 빌드가 가능합니다. 저장소에 `.github/workflows/ios-build.yml` 로 아래 내용을 추가하면, GitHub 저장소의 **Actions 탭 → iOS build → Run workflow** 로 "빌드가 되는지" 확인할 수 있습니다.

```yaml
name: iOS build
on: workflow_dispatch
jobs:
  build:
    runs-on: macos-latest
    defaults:
      run:
        working-directory: mobile_app
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 22
      - run: npm ci
      - run: npx cap sync ios
      - name: Build (서명 없이 컴파일 확인)
        run: |
          xcodebuild -workspace ios/App/App.xcworkspace -scheme App \
            -configuration Release -sdk iphoneos \
            -destination 'generic/platform=iOS' \
            CODE_SIGNING_ALLOWED=NO build
```

- 위 예시는 **컴파일 확인용**입니다. TestFlight 업로드까지 자동화하려면 Apple 배포 인증서(`.p12`), 프로비저닝 프로파일, App Store Connect API 키를 GitHub **Secrets** 에 등록하고 `xcodebuild archive` → `xcodebuild -exportArchive` → `xcrun altool --upload-app` 단계를 추가해야 합니다. 이 부분은 인증서 발급이 끝난 뒤 개발자에게 요청해 주세요.
- 그래도 Apple Developer 가입, App Store Connect 등록정보 입력, 실제 iPhone 확인은 직접 해야 합니다. 첫 출시만큼은 Mac을 하루 빌리거나(클라우드 Mac 대여 서비스) 지인의 Mac을 쓰는 편이 훨씬 수월합니다.

---

## 10. 문제 해결

| 증상 | 해결 |
|---|---|
| Android Studio에서 "SDK location not found" | **File → Project Structure → SDK Location** 에서 SDK 경로(`D:\Android\Sdk`) 지정 |
| Gradle sync 가 실패한다 | **File → Invalidate Caches → Invalidate and Restart**, 그래도 안 되면 Android Studio를 최신 버전으로 업데이트 |
| C 드라이브가 줄어든다 | `GRADLE_USER_HOME` 환경 변수가 `D:\hoopstat_cache\gradle` 로 잡혀 있는지 확인 후 Android Studio 재시작 |
| Play Console: "이미 사용된 버전 코드" | `android\app\build.gradle` 의 `versionCode` 를 +1 하고 다시 빌드 |
| Xcode: "No such module 'Capacitor'" | `.xcodeproj` 가 아닌 **`.xcworkspace`** 를 열었는지 확인, 터미널에서 `npx cap sync ios` 다시 실행 |
| Xcode: 서명 오류(빨간 글씨) | Signing & Capabilities 에서 Team 재선택, Apple Developer 가입 승인 여부 확인 |
| 앱이 흰 화면 / 오프라인 화면만 뜬다 | 휴대폰 인터넷 확인, 브라우저에서 https://hoopstat.web.app 이 열리는지 확인 |
| 설정을 바꿨는데 앱에 반영이 안 된다 | `npx cap sync` 후 다시 빌드했는지 확인 |

---

## 11. 출시 전 최종 체크리스트

- [ ] Android 실기기 테스트 5개 항목 통과 (3-2)
- [ ] iPhone 실기기 테스트 4개 항목 통과 (4-4)
- [ ] 서명키(`.jks`)와 비밀번호를 2곳 이상에 백업
- [ ] 개인정보처리방침·이용약관 URL이 열린다 (`/privacy.html`, `/terms.html`)
- [ ] 앱 안에서 회원 탈퇴(계정 삭제)가 가능하다
- [ ] 스토어 스크린샷·설명·아이콘 준비
- [ ] Play 데이터 보안 양식 / App Store 개인정보 설문 작성
- [ ] (개인 계정) Play 비공개 테스트 12명 · 14일 완료
- [ ] (선택) `assetlinks.json` · `apple-app-site-association` 웹 배포
