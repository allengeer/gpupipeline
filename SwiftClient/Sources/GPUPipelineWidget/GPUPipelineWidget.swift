import SwiftUI
import WidgetKit
import GPUPipelineClient
import OSLog

private let statusLogger = Logger(subsystem: "codes.lonestar.gpupipeline.widget", category: "status")

private struct GPUQueueItem: Identifiable {
    let id: String
    let model: String
}

private struct GPUStatusEntry: TimelineEntry {
    let date: Date
    let connected: Bool
    let connectionError: String?
    let budgetBytes: Int
    let models: [ModelInfo]
    let residents: [String]
    let activeModel: String?
    let loadingModel: String?
    let queue: [GPUQueueItem]

    func model(_ name: String) -> ModelInfo? { models.first { $0.name == name } }
    var usedBytes: Int {
        let resident = residents.compactMap { model($0)?.memory_bytes }.reduce(0, +)
        guard let loadingModel, !residents.contains(loadingModel) else { return resident }
        return resident + (model(loadingModel)?.memory_bytes ?? 0)
    }
}

private struct GPUStatusProvider: TimelineProvider {
    func placeholder(in context: Context) -> GPUStatusEntry {
        GPUStatusEntry(date: .now, connected: true, connectionError: nil, budgetBytes: 64 * 1_073_741_824,
                       models: [], residents: [], activeModel: nil, loadingModel: nil, queue: [])
    }

    func getSnapshot(in context: Context, completion: @escaping (GPUStatusEntry) -> Void) {
        Task { completion(await loadStatus()) }
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<GPUStatusEntry>) -> Void) {
        Task {
            let entry = await loadStatus()
            completion(Timeline(entries: [entry], policy: .after(.now.addingTimeInterval(60))))
        }
    }

    private func loadStatus() async -> GPUStatusEntry {
        statusLogger.info("Requesting GPU Pipeline status")
        do {
            let raw = try await InferenceClient(loopbackPort: 43827, clientName: "gpu-pipeline-widget").status()
            let specs = (raw["models"] as? [[String: Any]] ?? []).compactMap { item -> ModelInfo? in
                guard let data = try? JSONSerialization.data(withJSONObject: item) else { return nil }
                return try? JSONDecoder().decode(ModelInfo.self, from: data)
            }
            let queue = (raw["queue"] as? [[String: Any]] ?? []).compactMap { item -> GPUQueueItem? in
                guard let id = item["request_id"] as? String, let model = item["model"] as? String else { return nil }
                return GPUQueueItem(id: id, model: model)
            }
            statusLogger.info("GPU Pipeline status received with \(specs.count, privacy: .public) catalog models and \(queue.count, privacy: .public) queued jobs")
            return GPUStatusEntry(
                date: .now,
                connected: true,
                connectionError: nil,
                budgetBytes: (raw["memory_budget_bytes"] as? NSNumber)?.intValue ?? 0,
                models: specs,
                residents: raw["resident_models"] as? [String] ?? [],
                activeModel: raw["active_model"] as? String,
                loadingModel: raw["loading_model"] as? String,
                queue: queue
            )
        } catch {
            statusLogger.error("GPU Pipeline status failed: \(error.localizedDescription, privacy: .public)")
            return GPUStatusEntry(date: .now, connected: false, connectionError: error.localizedDescription, budgetBytes: 0,
                                  models: [], residents: [], activeModel: nil, loadingModel: nil, queue: [])
        }
    }
}

private struct GPUPipelineWidgetView: View {
    @Environment(\.widgetFamily) private var family
    let entry: GPUStatusEntry
    private var small: Bool { family == .systemSmall }
    private var large: Bool { family == .systemLarge }
    private let ink = Color(red: 0.035, green: 0.072, blue: 0.145)
    private let aqua = Color(red: 0.37, green: 0.95, blue: 0.87)
    private let amber = Color(red: 1, green: 0.75, blue: 0.35)
    private let muted = Color.white.opacity(0.71)
    private var names: [String] {
        var names = entry.residents
        if let loading = entry.loadingModel, !names.contains(loading) { names.append(loading) }
        return names
    }

    private func gib(_ value: Int) -> String {
        let number = Double(value) / 1_073_741_824
        return String(format: number.rounded() == number ? "%.0f" : "%.1f", number)
    }

    private func tint(_ name: String) -> Color {
        if entry.loadingModel == name { return amber }
        if entry.activeModel == name { return aqua }
        let palette = [Color(red: 0.28, green: 0.61, blue: 1), amber, Color(red: 0.66, green: 0.58, blue: 1)]
        return palette[(names.firstIndex(of: name) ?? 0) % palette.count]
    }

    private var face: String {
        if !entry.connected { return "ButlerOffline" }
        if entry.loadingModel != nil { return "ButlerLoading" }
        return entry.activeModel == nil ? "ButlerIdle" : "GPUPipelineMark"
    }

    private var activity: String {
        if !entry.connected { return "Offline" }
        if entry.loadingModel != nil { return "Loading" }
        return entry.activeModel == nil ? "Idle" : "Running"
    }

    private var accent: Color { entry.loadingModel != nil ? amber : aqua }
    private var backdrop: some View {
        RadialGradient(colors: [Color(red: 0.12, green: 0.25, blue: 0.34), ink],
                       center: small ? .top : .topLeading, startRadius: 0, endRadius: small ? 155 : 285)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if small {
                VStack(spacing: 4) {
                    portrait.frame(width: 84, height: 84)
                    if entry.connected {
                        memory
                        HStack(spacing: 4) {
                            Text(activity).foregroundStyle(accent)
                            Text("· \(entry.queue.count) queued").foregroundStyle(muted)
                        }.font(.system(size: 10, weight: .medium)).minimumScaleFactor(0.75)
                    } else {
                        Text("Offline").font(.headline)
                        Text("Start GPU Pipeline").font(.caption).foregroundStyle(muted)
                    }
                }.frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                HStack(spacing: 16) {
                    portrait.frame(width: 110, height: 110)
                    VStack(alignment: .leading, spacing: 6) {
                        Label("GPU Pipeline", systemImage: "info.circle").font(.system(size: 14, weight: .bold)).accessibilityLabel("About GPU Pipeline")
                        if entry.connected {
                            memory
                            HStack(spacing: 5) {
                                Image(systemName: entry.loadingModel != nil ? "arrow.down.circle" : entry.activeModel != nil ? "waveform" : "checkmark.circle")
                                Text(activity).fontWeight(.semibold)
                                Text("· \(entry.queue.count) queued").foregroundStyle(muted)
                            }.foregroundStyle(accent).font(.system(size: 12)).minimumScaleFactor(0.8)
                            Text(entry.loadingModel ?? entry.activeModel ?? "Ready for work")
                                .font(.caption).foregroundStyle(muted).truncationMode(.middle)
                        } else {
                            Text("Offline").font(.title2.bold())
                            Text(entry.connectionError ?? "Start GPU Pipeline to view activity.")
                                .font(.caption).foregroundStyle(muted).lineLimit(3)
                        }
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }.frame(maxHeight: .infinity)
                if large && entry.connected { queue }
            }
        }
        .lineLimit(1)
        .foregroundStyle(.white)
        .padding(small ? 9 : 17)
        .containerBackground(for: .widget) { backdrop }
        .widgetURL(URL(string: "gpupipeline://about"))
        .accessibilityHint("Open About GPU Pipeline and check for updates")
    }

    private var memory: some View {
        HStack(alignment: .firstTextBaseline, spacing: 3) {
            Text(gib(entry.usedBytes)).font(.system(size: small ? 19 : 28, weight: .bold, design: .rounded))
            Text(entry.budgetBytes > 0 ? "/ " + gib(entry.budgetBytes) + " GiB" : "GiB used")
                .font(.system(size: small ? 12 : 14, weight: .medium, design: .rounded)).foregroundStyle(muted)
        }
        .minimumScaleFactor(0.65).monospacedDigit()
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Estimated GPU memory")
        .accessibilityValue(gib(entry.usedBytes) + " GiB used" + (entry.budgetBytes > 0 ? " of " + gib(entry.budgetBytes) : ", no limit"))
    }

    private var portrait: some View {
        ZStack {
            Circle().fill(ink.opacity(0.72))
            Circle().strokeBorder(.white.opacity(0.16), lineWidth: small ? 5 : 6)
            if entry.connected && entry.budgetBytes > 0 {
                ForEach(names, id: \.self) { name in
                    allocation(name)
                }
            }
            Image(face).resizable().scaledToFit().padding(small ? 11 : 14)
                .saturation(entry.connected ? 1 : 0.15)
        }.accessibilityHidden(true)
    }

    private func allocation(_ name: String) -> some View {
        let total = CGFloat(max(1, entry.budgetBytes))
        let prefix = names.prefix { $0 != name }.reduce(0) { $0 + (entry.model($1)?.memory_bytes ?? 0) }
        let start = min(1, CGFloat(prefix) / total)
        let end = min(1, start + CGFloat(entry.model(name)?.memory_bytes ?? 0) / total)
        let width: CGFloat = small ? 5 : 6
        return Circle().inset(by: width / 2).trim(from: start, to: max(start, end))
            .stroke(tint(name), lineWidth: width)
            .rotationEffect(.degrees(-90))
            .phaseAnimator([false, true]) { view, phase in
                view.opacity(entry.loadingModel == name && phase ? 0.5 : 1)
            } animation: { _ in .easeInOut(duration: 0.75) }
    }

    private var queue: some View {
        VStack(alignment: .leading, spacing: 0) {
            Rectangle().fill(.white.opacity(0.15)).frame(height: 1).padding(.vertical, 13)
            HStack {
                Text("JOB QUEUE")
                Spacer()
                Text(entry.date, style: .time)
                if entry.queue.count > 3 { Text("+\(entry.queue.count - 3) more") }
            }.font(.system(size: 10, weight: .semibold, design: .monospaced)).tracking(1).foregroundStyle(muted)
            if entry.queue.isEmpty {
                Text("No jobs waiting").font(.callout).foregroundStyle(muted).padding(.top, 16)
            }
            ForEach(Array(entry.queue.prefix(3).enumerated()), id: \.element.id) { index, item in
                HStack(spacing: 10) {
                    Text(String(format: "%02d", index + 1)).font(.system(size: 12, weight: .bold, design: .monospaced)).foregroundStyle(aqua)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(item.model).font(.system(size: 13, weight: .medium)).truncationMode(.middle)
                        Text(String(item.id.prefix(8))).font(.system(size: 10, design: .monospaced)).foregroundStyle(muted)
                    }
                    Spacer(minLength: 2)
                    if let model = entry.model(item.model) {
                        Text(gib(model.memory_bytes) + " GiB").font(.system(size: 11, design: .monospaced)).foregroundStyle(muted).fixedSize()
                    }
                }.frame(height: 42)
            }
        }.padding(.top, 4).frame(height: 175, alignment: .top)
    }
}

private struct GPUPipelineWidget: Widget {
    let kind = "GPUPipelineWidget"
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: kind, provider: GPUStatusProvider()) { entry in
            GPUPipelineWidgetView(entry: entry)
        }
        .configurationDisplayName("GPU Pipeline")
        .description("GPU memory, loaded models, inference activity, and queued jobs.")
        .contentMarginsDisabled()
        .supportedFamilies([.systemSmall, .systemMedium, .systemLarge])
    }
}

@main
struct GPUPipelineWidgetBundle: WidgetBundle {
    var body: some Widget { GPUPipelineWidget() }
}
