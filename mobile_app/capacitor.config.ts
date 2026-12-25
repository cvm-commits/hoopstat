import type { CapacitorConfig } from '@capacitor/cli';

/**
 * HoopStat 훕스탯 모바일 앱 설정.
 *
 * - server.url      : 실서비스 웹을 그대로 띄운다 → 웹을 배포하면 앱도 즉시 최신 화면이 된다.
 * - server.errorPath: 인터넷이 끊겨 웹을 못 불러오면 앱에 내장된 www/index.html(오프라인 안내)을 보여 준다.
 * - 값을 바꾼 뒤에는 반드시 `npx cap sync` 를 다시 실행해야 android/ · ios/ 에 반영된다.
 */
const config: CapacitorConfig = {
  appId: 'app.hoopstat.mobile',
  appName: 'HoopStat 훕스탯',
  webDir: 'www',
  backgroundColor: '#0b1220',
  // 웹(hoopstat.web.app)이 "앱 안에서 열렸다"는 것을 알 수 있게 웹뷰 User-Agent 끝에 표시를 붙인다.
  // → 웹의 "📲 홈 화면에 추가" 배너 · "앱으로 설치" 버튼을 앱 안에서는 숨긴다(web_static/app.js 의 hsIsNativeApp).
  //   1차 신호는 네이티브 브리지(window.Capacitor)이고, 이 표시는 브리지가 늦게 붙는 경우를 대비한 보조 신호다.
  appendUserAgent: 'HoopStatApp/1.0',
  server: {
    url: 'https://hoopstat.web.app',
    errorPath: 'index.html',
    androidScheme: 'https',
    cleartext: false,
    // 앱 안(WebView)에서 열어도 되는 호스트. 그 밖의 주소는 기기 기본 브라우저/해당 앱으로 넘어간다.
    allowNavigation: ['hoopstat.web.app'],
  },
  android: {
    allowMixedContent: false,
    webContentsDebuggingEnabled: false,
  },
  ios: {
    contentInset: 'never',
    backgroundColor: '#0b1220',
    allowsLinkPreview: false,
  },
  plugins: {
    SplashScreen: {
      launchShowDuration: 1200,
      launchAutoHide: true,
      launchFadeOutDuration: 250,
      backgroundColor: '#0b1220',
      androidScaleType: 'CENTER_CROP',
      showSpinner: false,
      splashFullScreen: false,
      splashImmersive: false,
    },
    StatusBar: {
      style: 'DARK',
      backgroundColor: '#0b1220',
      overlaysWebView: false,
    },
  },
};

export default config;
