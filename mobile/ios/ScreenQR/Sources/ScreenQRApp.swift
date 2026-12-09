import AppIntents
import SwiftUI

@main
struct ScreenQRApp: App {
    @StateObject private var viewModel = ScreenQRViewModel()

    init() {
        if #available(iOS 16.0, *) {
            ScreenQRShortcutsProvider.updateAppShortcutParameters()
        }
    }

    var body: some Scene {
        WindowGroup {
            ContentView(viewModel: viewModel)
                .preferredColorScheme(.dark)
                .onOpenURL { url in
                    viewModel.handleIncomingURL(url)
                }
        }
    }
}
