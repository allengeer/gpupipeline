import SwiftUI
import WidgetKit

@MainActor
final class UpdateController: NSObject, NSApplicationDelegate {
    private let defaults = UserDefaults.standard
    private var checking = false
    private var timer: Timer?
    private let installed = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""

    func applicationDidFinishLaunching(_ notification: Notification) {
        defaults.register(defaults: ["automaticUpdates": true])
        check()
        timer = Timer.scheduledTimer(withTimeInterval: 3600, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.check() }
        }
    }

    func check(manual: Bool = false) {
        guard !checking else { return }
        if !manual {
            guard defaults.bool(forKey: "automaticUpdates") else { return }
            if let last = defaults.object(forKey: "lastUpdateCheck") as? Date,
               Date().timeIntervalSince(last) < 86400 { return }
        }
        checking = true
        Task {
            defer { checking = false }
            do {
                let update = try await PipelineRelease.fetch(installed: installed,
                    skipping: manual ? nil : defaults.string(forKey: "skippedRelease"))
                defaults.set(Date(), forKey: "lastUpdateCheck")
                if let update {
                    prompt(update)
                } else if manual {
                    message("GPU Pipeline is up to date", "Installed version \(installed).")
                }
            } catch {
                if manual { message("Couldn’t check for updates", "Please try again later. \(error.localizedDescription)") }
            }
        }
    }

    private func prompt(_ release: PipelineRelease) {
        let alert = NSAlert()
        alert.messageText = "GPU Pipeline \(release.tag_name) is available"
        let warning = release.prerelease ? " This is a prerelease." : ""
        alert.informativeText = "You have version \(installed).\(warning) Your browser will download the installer from GitHub. Quit the menu-bar app and open the package to install it. The service will restart."
        alert.addButton(withTitle: "Download Update")
        alert.addButton(withTitle: "Remind Me Later").keyEquivalent = "\u{1b}"
        alert.addButton(withTitle: "Skip This Version")
        NSApp.activate(ignoringOtherApps: true)
        switch alert.runModal() {
        case .alertFirstButtonReturn:
            if !NSWorkspace.shared.open(release.download) {
                message("Couldn’t open your browser", release.download.absoluteString)
            }
        case .alertThirdButtonReturn:
            defaults.set(release.tag_name, forKey: "skippedRelease")
        default:
            defaults.removeObject(forKey: "skippedRelease")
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

@main
struct GPUPipelineDesktopApp: App {
    @NSApplicationDelegateAdaptor(UpdateController.self) var updates
    @AppStorage("automaticUpdates") var automaticUpdates = true

    var body: some Scene {
        MenuBarExtra {
            Button("Refresh desktop widgets", systemImage: "arrow.clockwise") {
                WidgetCenter.shared.reloadAllTimelines()
            }
            Divider()
            Button("Check for Updates…", systemImage: "arrow.down.circle") { updates.check(manual: true) }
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
