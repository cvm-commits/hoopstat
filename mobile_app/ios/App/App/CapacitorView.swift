import SwiftUI
import WebKit
import Capacitor

/// HoopStat 훕스탯 웹뷰 컨트롤러.
///
/// 실서비스(https://hoopstat.web.app) 페이지가 열릴 때마다 앱에 내장된 `public/native-bridge.js` 를
/// 주입한다. (딥링크 · 외부 링크 · 공유 처리) 웹 쪽 코드를 고치지 않고 앱 전용 동작을 붙이기 위한 구조다.
/// 스크립트는 자체적으로 출처(hoopstat.web.app / 앱 내장 화면)를 확인하므로 다른 사이트에서는 동작하지 않는다.
class HoopStatBridgeViewController: CAPBridgeViewController {
    static let navy = UIColor(red: 11 / 255, green: 18 / 255, blue: 32 / 255, alpha: 1)

    override func webViewConfiguration(for instanceConfiguration: InstanceConfiguration) -> WKWebViewConfiguration {
        let configuration = super.webViewConfiguration(for: instanceConfiguration)
        if let url = Bundle.main.url(forResource: "native-bridge", withExtension: "js", subdirectory: "public"),
           let source = try? String(contentsOf: url, encoding: .utf8) {
            let script = WKUserScript(source: source, injectionTime: .atDocumentEnd, forMainFrameOnly: true)
            configuration.userContentController.addUserScript(script)
        }
        return configuration
    }

    override func capacitorDidLoad() {
        super.capacitorDidLoad()
        view.backgroundColor = Self.navy
        webView?.backgroundColor = Self.navy
        webView?.scrollView.backgroundColor = Self.navy
        webView?.isOpaque = false
    }

    /// 어두운 배경(#0b1220) 위의 밝은 상태바 글자
    override var preferredStatusBarStyle: UIStatusBarStyle {
        .lightContent
    }
}

public struct CapacitorView: UIViewControllerRepresentable {
    public func makeUIViewController(context: Context) -> CAPBridgeViewController {
        HoopStatBridgeViewController()
    }

    public func updateUIViewController(_ vc: CAPBridgeViewController, context: Context) {}
}
