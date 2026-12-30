import SwiftUI
import WidgetKit

@MainActor
final class UpdateController: NSObject, NSApplicationDelegate, ObservableObject {
    private let defaults = UserDefaults.standard
    @Published private(set) var progress: String?
    private var aboutWindow: NSWindow?
    private var manualRequested = false
    private var timer: Timer?
    let installed = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""

    func applicationDidFinishLaunching(_ notification: Notification) {
        defaults.register(defaults: ["automaticUpdates": true])
        WidgetCenter.shared.reloadAllTimelines()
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
        if manual { manualRequested = true }
        guard progress == nil else { return }
        if !manual {
            guard defaults.bool(forKey: "automaticUpdates") else { return }
            if let last = defaults.object(forKey: "lastUpdateCheck") as? Date,
               Date().timeIntervalSince(last) < 21600 { return }
        }
        progress = "Checking for Updates…"
        Task {
            defer { progress = nil; manualRequested = false }
            do {
                let update = try await PipelineRelease.fetch(installed: installed, skipping: nil)
                defaults.set(Date(), forKey: "lastUpdateCheck")
                if let update {
                    if manualRequested || (defaults.bool(forKey: "automaticUpdates") &&
                        update.tag_name != defaults.string(forKey: "skippedRelease")) {
                        await prompt(update)
                    }
                } else if manualRequested {
                    message("GPU Pipeline is up to date", "Installed version \(installed).")
                }
            } catch {
                if manualRequested { message("Couldn’t check for updates", "Please try again later. \(error.localizedDescription)") }
            }
        }
    }

    private func prompt(_ release: PipelineRelease) async {
        let alert = NSAlert()
        alert.messageText = "GPU Pipeline \(release.tag_name) is available"
        let warning = release.prerelease ? " This is a prerelease." : ""
        alert.informativeText = "You have version \(installed).\(warning) GPU Pipeline will verify the download and open macOS Installer for approval. Installing restarts the app and service and interrupts running jobs."
        alert.addButton(withTitle: "Install and Restart…")
        alert.addButton(withTitle: "Remind Me Later").keyEquivalent = "\u{1b}"
        alert.addButton(withTitle: "Skip This Version")
        NSApp.activate(ignoringOtherApps: true)
        switch alert.runModal() {
        case .alertFirstButtonReturn:
            progress = "Downloading and Verifying…"
            showAbout()
            do {
                let file = try await release.verifiedInstaller()
                progress = "Opening Installer…"
                guard NSWorkspace.shared.open(file) else { throw PipelineRelease.UpdateError.installer }
                defaults.removeObject(forKey: "skippedRelease")
                aboutWindow?.orderOut(nil)
            } catch {
                message("Couldn’t start the update", error.localizedDescription)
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
