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

    @Published var menu = MenuState()
    private let client = MenuClient()
    private var refreshing = false
    private var generation = 0
    private var checkingService = false
    private var updating: Bool { checkingService || updater?.updater.sessionInProgress == true }

    func refresh() {
        guard !menu.changing, !refreshing else { return }
        refreshing = true
        let ticket = generation
        Task {
            defer { refreshing = false }
            let response = try? await client.send(MenuRequest(action: "status"))
            guard ticket == generation else { return }
            menu.state = response?.state ?? "Unreachable"
        }
    }

    func perform(_ action: String) {
        guard menu.allows(action, updating: updating) else {
            message("Service unavailable", "Wait for jobs or updates to finish, then reopen the menu.")
            return
        }
        generation += 1
        menu.changing = true
        progress = action == "preview" ? "Scanning models…" : "Changing service…"
        Task {
            defer {
                menu.changing = false
                progress = nil
                refresh()
            }
            do {
                if action == "preview" {
                    try await scan()
                } else {
                    menu.state = try await client.send(MenuRequest(action: action)).state ?? "Unreachable"
                }
            } catch {
                message("GPU Pipeline", error.localizedDescription)
            }
        }
    }

    private func scan() async throws {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = true
        panel.prompt = "Scan"
        NSApp.activate(ignoringOtherApps: true)
        guard panel.runModal() == .OK else { return }
        let roots = panel.urls.map(\.path)
        let reply = try await client.send(MenuRequest(action: "preview", roots: roots))
        let items = reply.items ?? []
        let warning = reply.message ?? ""
        guard !items.isEmpty else {
            message("No new supported models", warning.isEmpty ? "Existing entries were kept." : warning)
            return
        }
        let preview = NSAlert()
        preview.messageText = "Review \(items.count) new item(s)"
        preview.informativeText = "Choose one item to add. Rescan to add another.\n" + warning
        let choices = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 420, height: 28))
        for item in items {
            choices.addItem(withTitle: "\(choices.numberOfItems + 1). \(item.name) · \(item.kind)")
            choices.lastItem?.toolTip = item.path
        }
        preview.accessoryView = choices
        preview.addButton(withTitle: "Review")
        preview.addButton(withTitle: "Cancel")
        guard preview.runModal() == .alertFirstButtonReturn else { return }
        var selected = items[choices.indexOfSelectedItem]
        let confirm = NSAlert()
        confirm.messageText = "Add \(selected.name)?"
        confirm.informativeText = selected.path + "\nConfirm the training family before saving."
        let family = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 260, height: 28))
        family.addItems(withTitles: selected.families)
        confirm.accessoryView = family
        confirm.addButton(withTitle: "Save")
        confirm.addButton(withTitle: "Cancel")
        guard confirm.runModal() == .alertFirstButtonReturn else { return }
        selected.family = family.titleOfSelectedItem
        let result = try await client.send(MenuRequest(action: "save", roots: roots, selection: selected))
        if selected.kind == "checkpoint" {
            let saved = NSAlert()
            saved.messageText = result.message ?? "Checkpoint saved"
            saved.informativeText = "Restart only when the service is idle. Running jobs will be protected."
            saved.addButton(withTitle: "Later")
            saved.addButton(withTitle: "Restart Service")
            if saved.runModal() == .alertSecondButtonReturn {
                menu.state = try await client.send(MenuRequest(action: "restart")).state ?? "Unreachable"
            }
        } else {
            message("Model Library", result.message ?? "Saved")
        }
    }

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
        refresh()
        NotificationCenter.default.addObserver(forName: NSMenu.didBeginTrackingNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in self?.refresh() }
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
        guard !menu.changing else { return }
        guard let updater else {
            if manual { message("Updates disabled", "This build has no release verification key.") }
            return
        }
        guard !updating else { return }
        if !manual {
            guard defaults.bool(forKey: "automaticUpdates") else { return }
            if let last = defaults.object(forKey: "lastUpdateCheck") as? Date,
               Date().timeIntervalSince(last) < 21600 { return }
        }
        checkingService = true
        Task {
            defer { checkingService = false }
            do {
                let response = try await client.send(MenuRequest(action: "check_update"))
                guard let state = response.state, ["Ready", "Busy"].contains(state) else {
                    if manual { message("Update deferred", "Start the service and retry.") }
                    return
                }
                if manual {
                    updater.checkForUpdates(nil)
                } else if defaults.bool(forKey: "automaticUpdates") {
                    defaults.set(Date(), forKey: "lastUpdateCheck")
                    updater.updater.checkForUpdatesInBackground()
                }
            } catch {
                if manual { message("Update deferred", error.localizedDescription) }
            }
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
            Link("Release notes", destination: URL(string: "https://github.com/cogforce/gpupipeline/releases")!)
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
            Text("Service · " + (updates.menu.changing ? "Changing" : updates.menu.state))
            Button("Start Service", systemImage: "play") { updates.perform("start") }
                .disabled(updates.menu.state != "Stopped" || updates.menu.changing)
            Button("Stop Service", systemImage: "stop") { updates.perform("stop") }
                .disabled(updates.menu.state != "Ready" || updates.menu.changing)
            Button("Restart Service", systemImage: "arrow.clockwise") { updates.perform("restart") }
                .disabled(updates.menu.state != "Ready" || updates.menu.changing)
            if updates.menu.state == "Busy" { Text("Wait for queued and active jobs to finish.") }
            if updates.menu.state == "Unreachable" { Text("Check service.log and reopen this menu.") }
            Divider()
            Button("Rescan Models…", systemImage: "folder.badge.plus") { updates.perform("preview") }
                .disabled(updates.menu.changing)
            Button("Monitor and Image Editor…", systemImage: "photo") { updates.openMonitor() }
            Button("Refresh desktop widgets", systemImage: "arrow.clockwise") {
                WidgetCenter.shared.reloadAllTimelines()
            }
            Divider()
            Button(updates.progress ?? "Check for Updates…", systemImage: "arrow.down.circle") { updates.check(manual: true) }.disabled(updates.menu.changing)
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
