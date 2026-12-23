package app.hoopstat.mobile;

import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.WebView;
import androidx.activity.EdgeToEdge;
import androidx.activity.SystemBarStyle;
import com.getcapacitor.BridgeActivity;
import com.getcapacitor.WebViewListener;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

/**
 * HoopStat 훕스탯 메인 화면.
 *
 * 실서비스(https://hoopstat.web.app)를 WebView 로 띄우고, 페이지가 열릴 때마다
 * 앱에 내장된 www/native-bridge.js 를 주입한다. (뒤로가기 · 딥링크 · 외부 링크 · 공유 처리)
 * 웹 쪽 코드를 고치지 않고도 앱 전용 동작을 붙이기 위한 구조다.
 */
public class MainActivity extends BridgeActivity {

    private static final int HS_NAVY = Color.parseColor("#0b1220");
    private static final String SITE_HOST = "hoopstat.web.app";
    private static final String BRIDGE_ASSET = "public/native-bridge.js";

    private String bridgeScript;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        // 상태바·내비게이션바: 다크 네이비 배경 + 밝은 아이콘
        EdgeToEdge.enable(this, SystemBarStyle.dark(HS_NAVY), SystemBarStyle.dark(HS_NAVY));
        getWindow().getDecorView().setBackgroundColor(HS_NAVY);

        bridgeScript = readAsset(BRIDGE_ASSET);
        if (getBridge() == null) {
            return;
        }
        if (getBridge().getWebView() != null) {
            getBridge().getWebView().setBackgroundColor(HS_NAVY);
        }
        getBridge().addWebViewListener(
            new WebViewListener() {
                @Override
                public void onPageLoaded(WebView webView) {
                    injectBridge(webView);
                }
            }
        );
    }

    /** 신뢰하는 출처(실서비스 · 앱 내장 오프라인 화면)에서만 브리지 스크립트를 실행한다. */
    private void injectBridge(WebView webView) {
        if (bridgeScript == null || bridgeScript.isEmpty() || webView == null) {
            return;
        }
        String url = webView.getUrl();
        if (url == null) {
            return;
        }
        Uri uri = Uri.parse(url);
        String host = uri.getHost();
        boolean trusted = "https".equals(uri.getScheme()) && (SITE_HOST.equalsIgnoreCase(host) || "localhost".equalsIgnoreCase(host));
        if (trusted) {
            webView.evaluateJavascript(bridgeScript, null);
        }
    }

    private String readAsset(String path) {
        try (InputStream in = getAssets().open(path); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) != -1) {
                out.write(buf, 0, n);
            }
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        } catch (Exception e) {
            return null;
        }
    }
}
