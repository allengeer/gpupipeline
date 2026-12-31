import Sparkle
import SwiftUI
import WidgetKit

@MainActor
final class UpdateController: NSObject, NSApplicationDelegate, ObservableObject {
    private let defaults = UserDefaults.standard
    @Published private(set) var progress: String?
    private var aboutWindow: NSWindow?
    private var updater: SPUStandardUpdaterController?
    private var timer: Timer?
    let installed = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""

    func applicationDidFinishLaunching(_ notification: Notification) {
        defaults.register(defaults: ["automaticUpdates": true])
        WidgetCenter.shared.reloadAllTimelines()
        let activation = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/PipelineActivation.app")
        if FileManager.default.fileExists(atPath: activation.path) {
            let config = NSWorkspace.OpenConfiguration()
            config.activates = false
            NSWorkspace.shared.openApplication(at: activation, configuration: config) { _, error in
                if let error {
                    Task { @MainActor in self.message("Service update unavailable", error.localizedDescription) }
                }
            }
        }
        if let key = Bundle.main.object(forInfoDictionaryKey: "SUPublicEDKey") as? String,
           Data(base64Encoded: key)?.count == 32 {
            updater = SPUStandardUpdaterController(startingUpdater: true, updaterDelegate: nil, userDriverDelegate: nil)
        }
        check()
        timer = Timer.scheduledTimer(withTimeInterval: 3600, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.check() }
        }
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        if urls.contains(where: { $0.absoluteString == "gpupipeline://monitor" }) { openMonitor() }
        if urls.contains(where: { $0.absoluteString == "gpupipeline://about" }) { showAbout() }
    }

    func openMonitor() {
        let url = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/GPUPipelineMonitor.app")
        NSWorkspace.shared.openApplication(at: url, configuration: .init()) { _, error in
            if let error {
                Task { @MainActor in self.message("Could not open GPU Pipeline Monitor", error.localizedDescription) }
            }
        }
    }

    func showAbout() {
        if aboutWindow == nil {
            let window = NSWindow(contentViewController: NSHostingController(rootView: AboutView(updates: self)))
            window.title = "About GPU Pipeline"
            window.styleMask = [.titled, .closable]
            window.isReleasedWhenClosed = false
            window.center()
            aboutWindow = window
        }
        NSApp.activate(ignoringOtherApps: true)
        aboutWindow?.makeKeyAndOrderFront(nil)
    }

    func check(manual: Bool = false) {
        guard let updater else {
            if manual { message("Updates disabled", "This build has no release verification key.") }
            return
        }
        if manual {
            updater.checkForUpdates(nil)
        } else if defaults.bool(forKey: "automaticUpdates") {
            if let last = defaults.object(forKey: "lastUpdateCheck") as? Date,
               Date().timeIntervalSince(last) < 21600 { return }
            defaults.set(Date(), forKey: "lastUpdateCheck")
            updater.updater.checkForUpdatesInBackground()
        }
    }

    private func message(_ title: String, _ detail: String) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        NSApp.activate(ignoringOtherApps: true)
        alert.runModal()
    }
}

private struct AboutView: View {
    @ObservedObject var updates: UpdateController
    @AppStorage("automaticUpdates") var automaticUpdates = true

    var body: some View {
        VStack(spacing: 10) {
            Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 100, height: 100)
            Text("GPU Pipeline").font(.title.bold())
            Text("Version " + updates.installed + " (" + (Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? "–") + ")")
                .font(.callout.monospacedDigit()).foregroundStyle(.secondary)
            Text("Local GPU scheduling and memory monitoring for Apple silicon.")
                .multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
            Divider().padding(.vertical, 5)
            if let progress = updates.progress {
                HStack { ProgressView().controlSize(.small); Text(progress) }
            } else {
                Button("Check for Updates…") { updates.check(manual: true) }.buttonStyle(.borderedProminent)
            }
            Toggle("Check automatically", isOn: $automaticUpdates)
            Link("Release notes", destination: URL(string: "https://github.com/allengeer/gpupipeline/releases")!)
            Text("Lone Star Observatories LLC").font(.caption).foregroundStyle(.secondary)
        }.padding(24).frame(width: 330)
    }
}

@main
struct GPUPipelineDesktopApp: App {
    @NSApplicationDelegateAdaptor(UpdateController.self) var updates
    @AppStorage("automaticUpdates") var automaticUpdates = true

    var body: some Scene {
        MenuBarExtra {
            Button("About GPU Pipeline", systemImage: "info.circle") { updates.showAbout() }
            Divider()
            Button("Monitor and Image Editor…", systemImage: "photo") { updates.openMonitor() }
            Button("Refresh desktop widgets", systemImage: "arrow.clockwise") {
                WidgetCenter.shared.reloadAllTimelines()
            }
            Divider()
            Button(updates.progress ?? "Check for Updates…", systemImage: "arrow.down.circle") { updates.check(manual: true) }
            Toggle("Check Automatically", isOn: $automaticUpdates)
            Divider()
            Button("Quit GPU Pipeline Widget", systemImage: "power") { NSApp.terminate(nil) }
        } label: {
            Image("GPUPipelineMark")
                .renderingMode(.template)
                .resizable()
                .frame(width: 18, height: 18)
                .help("GPU Pipeline")
        }
        .menuBarExtraStyle(.menu)
    }
}
