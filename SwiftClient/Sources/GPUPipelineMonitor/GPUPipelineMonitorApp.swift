import AppKit
import SwiftUI
import GPUPipelineClient

// Reopening from the widget must target Monitor even when the editor is key.
@MainActor
private final class MonitorDelegate: NSObject, NSApplicationDelegate {
    var openWindow: OpenWindowAction?
    weak var monitor: NSWindow?

    func focus(_ window: NSWindow) {
        if window.isMiniaturized { window.deminiaturize(nil) }
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        if let monitor, monitor.isVisible || monitor.isMiniaturized {
            focus(monitor)
            return false
        }
        guard let openWindow else { return true }
        openWindow(id: "monitor")
        return false
    }
}

// Track the actual scene window without relying on titles or window ordering.
private struct MonitorAnchor: NSViewRepresentable {
    let delegate: MonitorDelegate
    final class Anchor: NSView {
        weak var delegate: MonitorDelegate?
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            guard let window else { return }
            delegate?.monitor = window
            DispatchQueue.main.async { [weak self] in
                guard let self, let window = self.window else { return }
                self.delegate?.focus(window)
            }
        }
    }

    func makeNSView(context: Context) -> Anchor {
        let anchor = Anchor()
        anchor.delegate = delegate
        return anchor
    }
    func updateNSView(_ view: Anchor, context: Context) {}
}

private struct MonitorWindowAccess: ViewModifier {
    @Environment(\.openWindow) private var openWindow
    let delegate: MonitorDelegate

    func body(content: Content) -> some View {
        content.onAppear {
            let initialScene = delegate.openWindow == nil
            delegate.openWindow = openWindow
            // macOS may restore only the editor on a cold launch.
            if initialScene {
                DispatchQueue.main.async {
                    if let window = delegate.monitor {
                        delegate.focus(window)
                    } else {
                        openWindow(id: "monitor")
                    }
                }
            }
        }
    }
}

@main
struct GPUPipelineMonitorApp: App {
    @NSApplicationDelegateAdaptor(MonitorDelegate.self) private var delegate

    var body: some Scene {
        Window("GPU Pipeline", id: "monitor") {
            MonitorView()
                .background(MonitorAnchor(delegate: delegate))
                .modifier(MonitorWindowAccess(delegate: delegate))
                .frame(minWidth: 620, idealWidth: 760, minHeight: 680, idealHeight: 800)
        }
        .windowStyle(.hiddenTitleBar)
        .windowResizability(.contentMinSize)
        Window("Image Editor", id: "image-editor") {
            ImageEditor().modifier(MonitorWindowAccess(delegate: delegate))
        }
    }
}

private struct QueueEntry: Identifiable {
    let id: String
    let model: String
}

@MainActor
private final class MonitorState: ObservableObject {
    @Published var models: [ModelInfo] = []
    @Published var resident: [String] = []
    @Published var queue: [QueueEntry] = []
    @Published var activeModel: String?
    @Published var loadingModel: String?
    @Published var budgetBytes = 0
    @Published var connected = false
    @Published var metrics = PipelineMetrics(status: [:])

    private let client = InferenceClient(clientName: "gpu-pipeline-monitor")
    private var polling: Task<Void, Never>?

    func start() {
        guard polling == nil else { return }
        polling = Task {
            while !Task.isCancelled {
                await refresh()
                try? await Task.sleep(for: .seconds(1))
            }
        }
    }

    func stop() { polling?.cancel(); polling = nil }

    func refresh() async {
        do {
            let value = try await client.status()
            let specs = (value["models"] as? [[String: Any]] ?? []).compactMap { raw -> ModelInfo? in
                guard let data = try? JSONSerialization.data(withJSONObject: raw) else { return nil }
                return try? JSONDecoder().decode(ModelInfo.self, from: data)
            }
            models = specs
            resident = value["resident_models"] as? [String] ?? []
            queue = (value["queue"] as? [[String: Any]] ?? []).compactMap {
                guard let id = $0["request_id"] as? String, let model = $0["model"] as? String else { return nil }
                return QueueEntry(id: id, model: model)
            }
            activeModel = value["active_model"] as? String
            loadingModel = value["loading_model"] as? String
            budgetBytes = value["memory_budget_bytes"] as? Int ?? 0
            metrics = PipelineMetrics(status: value)
            connected = true
        } catch {
            connected = false
            metrics = PipelineMetrics(status: [:])
            resident = []
            queue = []
            activeModel = nil
            loadingModel = nil
            budgetBytes = 0
        }
    }

    func model(_ name: String) -> ModelInfo? { models.first { $0.name == name } }
}

private struct MonitorView: View {
    @Environment(\.openWindow) private var openWindow
    @StateObject private var state = MonitorState()
    @Namespace private var cubeFlight
    private let background = Color(red: 0.035, green: 0.072, blue: 0.145)

    var body: some View {
        ZStack {
            background.ignoresSafeArea()
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    header
                    memoryPanel
                    queuePanel
                }
                .padding(26)
            }
        }
        .preferredColorScheme(.dark)
        .onAppear { state.start() }
        .onDisappear { state.stop() }
    }

    private var header: some View {
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 5) {
                HStack(spacing: 7) {
                    Image("gpupipeline-mark", bundle: .module).resizable().frame(width: 30, height: 30).accessibilityHidden(true)
                    Button("Image Editor…") { openWindow(id: "image-editor") }
                    Text("GPU Pipeline").font(.system(size: 15, weight: .bold)).tracking(-0.3)
                }
                Text("Memory & workload").font(.system(size: 27, weight: .semibold, design: .rounded)).foregroundStyle(.white)
            }
            Spacer()
            HStack(spacing: 7) {
                Circle().fill(state.connected ? Color.mint : Color.secondary).frame(width: 7, height: 7)
                Text(state.connected ? "CONNECTED" : "OFFLINE").font(.system(size: 10, weight: .bold, design: .monospaced)).tracking(1.1)
            }
            .foregroundStyle(state.connected ? Color.mint : Color.secondary)
            .padding(.horizontal, 11).padding(.vertical, 8)
            .background(.white.opacity(0.06), in: Capsule())
        }
    }

    private var readings: some View {
        let metrics = state.metrics
        let gpu = metrics.gpuUtilizationPercent.map { String(format: "%.0f%%", $0) } ?? "Unavailable"
        return VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 20) {
                Text("GPU utilization  \(gpu)")
                Text("Memory pressure  \(metrics.memoryPressure.rawValue.capitalized)")
                    .foregroundStyle(metrics.memoryPressure == .critical ? Color.orange : .white)
                Spacer(minLength: 0)
                if let date = metrics.sampledAt {
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        let stale = metrics.staleAt.map { context.date >= $0 } ?? false
                        Text("\(stale ? "Stale" : "Age")  \(date, style: .relative)")
                            .foregroundStyle(stale ? Color.orange : .secondary)
                            .monospacedDigit()
                    }
                } else {
                    Text("Age unknown").foregroundStyle(.secondary)
                }
            }
            .font(.system(size: 13, weight: .medium))
            if metrics.loadsPaused {
                Label(metrics.pauseReason == "worker_shutdown_failed"
                      ? "Loads paused — worker failed to stop"
                      : "Loads paused — waiting for memory pressure to ease",
                      systemImage: "pause.circle.fill")
                    .foregroundStyle(.orange)
            }
        }
    }

    private var memoryPanel: some View {
        VStack(alignment: .leading, spacing: 17) {
            if state.connected { readings }
            HStack(alignment: .firstTextBaseline) {
                Text("ESTIMATED MODEL MEMORY").font(.system(size: 11, weight: .bold, design: .monospaced)).tracking(1.5).foregroundStyle(.white.opacity(0.7))
                Spacer()
                let used = state.metrics.estimatedModelBytes ?? displayedModels.compactMap { state.model($0)?.memory_bytes }.reduce(0, +)
                Text(state.connected ? "\(formatGB(used)) / \(formatGB(state.budgetBytes)) GiB" : "Unavailable")
                    .font(.system(size: 14, weight: .semibold, design: .monospaced)).foregroundStyle(.white)
            }
            if state.connected {
                memoryGrid
                HStack(spacing: 14) {
                    legend(color: .gray, title: "UNALLOCATED")
                    ForEach(state.resident, id: \.self) { name in legend(color: color(for: name), title: name) }
                    if let loading = state.loadingModel { legend(color: color(for: loading), title: "LOADING") }
                }
                .font(.system(size: 10, weight: .medium, design: .monospaced))
                .lineLimit(1).minimumScaleFactor(0.75)
            }
        }
        .padding(19)
        .background(Color(red: 0.075, green: 0.14, blue: 0.23), in: RoundedRectangle(cornerRadius: 18))
        .overlay(RoundedRectangle(cornerRadius: 18).stroke(.white.opacity(0.07), lineWidth: 1))
    }

    private var displayedModels: [String] {
        guard let loading = state.loadingModel, !state.resident.contains(loading) else { return state.resident }
        return state.resident + [loading]
    }

    private var memoryGrid: some View {
        let slots = max(1, min(192, Int(ceil(Double(max(state.budgetBytes, 1)) / 1_073_741_824))))
        let allocations = displayedModels.map { name -> (String, Int) in
            let bytes = state.model(name)?.memory_bytes ?? 0
            return (name, max(1, Int(ceil(Double(bytes) / 1_073_741_824))))
        }
        let assigned = allocations.reduce(0) { $0 + $1.1 }
        let freeSlots = max(0, slots - assigned)
        let columns = Array(repeating: GridItem(.flexible(), spacing: 5), count: 10)
        return LazyVGrid(columns: columns, spacing: 5) {
            ForEach(Array(allocations.enumerated()), id: \.offset) { _, allocation in
                ForEach(0..<allocation.1, id: \.self) { index in
                    MemoryCube(color: color(for: allocation.0), loading: state.loadingModel == allocation.0,
                               glowing: state.activeModel == allocation.0)
                        .matchedGeometryEffect(id: "\(allocation.0)-\(index)", in: cubeFlight, isSource: state.loadingModel == allocation.0)
                        .overlay(alignment: .bottomLeading) {
                            if index == 0 { Text(shortName(allocation.0)).font(.system(size: 7, weight: .bold, design: .monospaced)).lineLimit(1).padding(3).foregroundStyle(.white.opacity(0.95)) }
                        }
                }
            }
            ForEach(assigned..<(assigned + freeSlots), id: \.self) { _ in
                RoundedRectangle(cornerRadius: 5).fill(Color.white.opacity(0.15))
                    .overlay(RoundedRectangle(cornerRadius: 5).stroke(Color.white.opacity(0.28), lineWidth: 1))
                    .frame(height: 29)
            }
        }
        .animation(.spring(response: 0.55, dampingFraction: 0.78), value: state.loadingModel)
        .animation(.spring(response: 0.55, dampingFraction: 0.78), value: state.resident)
    }

    private var queuePanel: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text("JOB QUEUE").font(.system(size: 11, weight: .bold, design: .monospaced)).tracking(1.5).foregroundStyle(.white.opacity(0.55))
                Spacer()
                Text("\(state.queue.count) WAITING").font(.system(size: 10, weight: .bold, design: .monospaced)).foregroundStyle(.white.opacity(0.4))
            }
            if let loading = state.loadingModel {
                queueRow(model: loading, detail: "Loading into GPU memory", badge: "LOADING", isLoading: true, id: "loading-\(loading)")
            }
            if let active = state.activeModel, state.loadingModel == nil {
                queueRow(model: active, detail: "Running inference", badge: "INFERENCE", isLoading: false, id: "active-\(active)")
            }
            if state.queue.isEmpty && state.loadingModel == nil && state.activeModel == nil {
                Text(state.connected ? "Queue is clear" : "Start GPU Pipeline to connect")
                    .font(.system(size: 13, design: .rounded)).foregroundStyle(.white.opacity(0.42)).frame(maxWidth: .infinity, alignment: .leading).padding(.vertical, 12)
            }
            ForEach(state.queue) { entry in
                queueRow(model: entry.model, detail: "Request \(entry.id.prefix(8))", badge: "QUEUED", isLoading: false, id: entry.id)
            }
        }
        .padding(19)
        .background(Color(red: 0.075, green: 0.14, blue: 0.23), in: RoundedRectangle(cornerRadius: 18))
        .overlay(RoundedRectangle(cornerRadius: 18).stroke(.white.opacity(0.07), lineWidth: 1))
    }

    private func queueRow(model: String, detail: String, badge: String, isLoading: Bool, id: String) -> some View {
        HStack(spacing: 13) {
            HStack(spacing: 3) {
                let cubes = max(1, Int(ceil(Double(state.model(model)?.memory_bytes ?? 0) / 1_073_741_824)))
                ForEach(0..<min(cubes, 6), id: \.self) { index in
                    RoundedRectangle(cornerRadius: 3).fill(color(for: model).opacity(isLoading ? 0.92 : 0.66))
                        .frame(width: 13, height: 13)
                        .matchedGeometryEffect(id: isLoading ? "\(model)-\(index)" : "queue-\(id)-\(index)", in: cubeFlight, isSource: true)
                }
                if cubes > 6 { Text("+\(cubes - 6)").font(.system(size: 8, weight: .bold, design: .monospaced)).foregroundStyle(.white.opacity(0.5)) }
            }
            VStack(alignment: .leading, spacing: 3) {
                Text(model).font(.system(size: 13, weight: .semibold, design: .rounded)).foregroundStyle(.white).lineLimit(1)
                Text(detail).font(.system(size: 10, design: .monospaced)).foregroundStyle(.white.opacity(0.42)).lineLimit(1)
            }
            Spacer(minLength: 6)
            Text(badge).font(.system(size: 9, weight: .bold, design: .monospaced)).tracking(0.5)
                .foregroundStyle(isLoading ? color(for: model) : .white.opacity(0.45))
                .padding(.horizontal, 8).padding(.vertical, 5).background(.white.opacity(0.055), in: Capsule())
        }
        .padding(.horizontal, 11).padding(.vertical, 10)
        .background(isLoading ? color(for: model).opacity(0.08) : .white.opacity(0.025), in: RoundedRectangle(cornerRadius: 11))
        .overlay(RoundedRectangle(cornerRadius: 11).stroke(isLoading ? color(for: model).opacity(0.24) : .white.opacity(0.04), lineWidth: 1))
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(model), \(badge.lowercased()), \(state.model(model).map { formatGB($0.memory_bytes) } ?? "unknown") gibibytes")
    }

    private func legend(color: Color, title: String) -> some View {
        HStack(spacing: 5) { RoundedRectangle(cornerRadius: 2).fill(color).frame(width: 7, height: 7); Text(title).foregroundStyle(.white.opacity(0.6)) }
    }

    private func color(for name: String) -> Color {
        let palette: [Color] = [Color(red: 0.28, green: 0.61, blue: 1), Color(red: 0.37, green: 0.95, blue: 0.87), Color(red: 1, green: 0.75, blue: 0.35)]
        let index = abs(name.unicodeScalars.reduce(0) { ($0 &* 31) &+ Int($1.value) }) % palette.count
        return palette[index]
    }

    private func shortName(_ name: String) -> String { String(name.prefix(5)).uppercased() }
    private func formatGB(_ bytes: Int) -> String { String(format: "%.1f", Double(bytes) / 1_073_741_824) }
}

private struct MemoryCube: View {
    let color: Color
    let loading: Bool
    let glowing: Bool
    @State private var pulse = false

    var body: some View {
        RoundedRectangle(cornerRadius: 5)
            .fill(color.opacity(loading && pulse ? 0.38 : 0.82))
            .overlay(RoundedRectangle(cornerRadius: 5).stroke(color.opacity(loading ? 0.95 : 0.55), lineWidth: 1))
            .shadow(color: color.opacity(glowing ? 0.8 : (loading ? 0.25 : 0)), radius: glowing ? 12 : 5)
            .frame(height: 29)
            .onAppear { if loading { withAnimation(.easeInOut(duration: 0.65).repeatForever(autoreverses: true)) { pulse = true } } }
            .onChange(of: loading) { value in
                if value { withAnimation(.easeInOut(duration: 0.65).repeatForever(autoreverses: true)) { pulse = true } }
                else { pulse = false }
            }
    }
}
