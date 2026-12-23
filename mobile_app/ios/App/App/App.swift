import SwiftUI
import Capacitor

@main
struct CapacitorApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) var appDelegate

    /// HoopStat 다크 네이비 #0b1220 — 상태바·홈 인디케이터 영역을 채운다.
    private let navy = Color(red: 11 / 255, green: 18 / 255, blue: 32 / 255)

    var body: some Scene {
        WindowGroup {
            ZStack {
                navy.ignoresSafeArea()
                // 웹 화면은 노치·상태바를 피해 안전 영역 안에 배치한다(키보드는 웹뷰가 직접 처리).
                CapacitorView()
                    .ignoresSafeArea(.keyboard)
            }
            .onOpenURL { url in
                SceneDelegateProxy.shared.handle(openURL: url)
            }
            .onContinueUserActivity(NSUserActivityTypeBrowsingWeb) { activity in
                SceneDelegateProxy.shared.handle(userActivity: activity)
            }
        }
    }
}
