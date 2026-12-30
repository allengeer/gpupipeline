import SwiftUI
import WidgetKit

@main
struct GPUPipelineDesktopApp: App {
    var body: some Scene {
        MenuBarExtra {
            Button("Refresh desktop widgets") {
                WidgetCenter.shared.reloadAllTimelines()
            }
            Divider()
            Button("Quit GPU Pipeline Widget") { NSApp.terminate(nil) }
        } label: {
            Image(systemName: "cube.fill")
                .font(.system(size: 15, weight: .medium))
                .symbolRenderingMode(.monochrome)
                .help("GPU Pipeline")
        }
        .menuBarExtraStyle(.menu)
    }
}
