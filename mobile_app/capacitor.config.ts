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
