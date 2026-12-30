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
    var date: Date
    let connected: Bool
    let connectionError: String?
    let memory: ModelMemoryReading
    let models: [ModelInfo]
    let activeModel: String?
    let loadingModel: String?
    let queue: [GPUQueueItem]
    var metrics = PipelineMetrics(status: [:])

    func model(_ name: String) -> ModelInfo? { models.first { $0.name == name } }

}

private struct GPUStatusProvider: TimelineProvider {
    func placeholder(in context: Context) -> GPUStatusEntry {
        GPUStatusEntry(date: .now, connected: true, connectionError: nil, memory: ModelMemoryReading(status: [:]),
                       models: [], activeModel: nil, loadingModel: nil, queue: [])
    }

    func getSnapshot(in context: Context, completion: @escaping (GPUStatusEntry) -> Void) {
        Task { completion(await loadStatus()) }
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<GPUStatusEntry>) -> Void) {
        Task {
            let entry = await loadStatus()
            var entries = [entry]
            // A future entry marks old data even if WidgetKit defers the next refresh.
            if let staleAt = entry.metrics.staleAt, staleAt > entry.date {
                var staleEntry = entry
                staleEntry.date = staleAt
                entries.append(staleEntry)
            }
            completion(Timeline(entries: entries, policy: .after(.now.addingTimeInterval(60))))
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
                memory: ModelMemoryReading(status: raw) { name in
                    specs.first { $0.name == name }?.memory_bytes
                },
                models: specs,
                activeModel: raw["active_model"] as? String,
                loadingModel: raw["loading_model"] as? String,
                queue: queue,
                metrics: PipelineMetrics(status: raw)
            )
        } catch {
            statusLogger.error("GPU Pipeline status failed: \(error.localizedDescription, privacy: .public)")
            return GPUStatusEntry(date: .now, connected: false, connectionError: error.localizedDescription, memory: ModelMemoryReading(status: [:]),
                                  models: [], activeModel: nil, loadingModel: nil, queue: [])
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
    private func gib(_ value: Int) -> String {
        let number = Double(value) / 1_073_741_824
        return String(format: number.rounded() == number ? "%.0f" : "%.1f", number)
    }

    private var face: String {
        if !entry.connected { return "ButlerOffline" }
        if entry.loadingModel != nil { return "ButlerLoading" }
        return entry.activeModel == nil ? "ButlerIdle" : "GPUPipelineMark"
    }

    private var activity: String {
        if !entry.connected { return "Offline" }
        if entry.metrics.loadsPaused { return "Loads paused" }
        if entry.loadingModel != nil { return "Loading" }
        return entry.activeModel == nil ? "Idle" : "Running"
    }

    private var pauseDescription: String {
        switch entry.metrics.pauseReason {
        case "worker_shutdown_failed": return "Worker failed to stop"
        case "critical_memory_pressure": return "Critical memory pressure"
        default: return "Waiting to resume"
        }
    }

    private var accent: Color { entry.loadingModel != nil || entry.metrics.loadsPaused ? amber : aqua }
    private var stale: Bool { entry.metrics.staleAt.map { entry.date >= $0 } ?? false }

    @ViewBuilder
    private var age: some View {
        if let sample = entry.metrics.sampledAt {
            Text("\(stale ? "Stale" : "Age") \(sample, style: .relative)")
                .monospacedDigit()
                .foregroundStyle(stale ? amber : muted)
        } else {
            Text("Age unknown").foregroundStyle(muted)
        }
    }

    private var readings: some View {
        let gpu = entry.metrics.gpuUtilizationPercent.map { String(format: "%.0f%%", $0) } ?? "—"
        let pressure = entry.metrics.memoryPressure
        return HStack(spacing: small ? 2 : 4) {
            Text("GPU").foregroundStyle(muted)
            Text(gpu).bold().monospacedDigit()
                .accessibilityLabel(gpu == "—" ? "GPU utilization unavailable" : "GPU utilization " + gpu)
            Spacer(minLength: 2)
            Text(small ? "Pressure" : "System pressure").foregroundStyle(muted)
            Text(pressure.rawValue.capitalized).bold()
                .foregroundStyle(pressure == .warning || pressure == .critical ? amber : .white)
        }
        .font(.system(size: small ? 10 : 12))
        .minimumScaleFactor(0.9)
    }

    private var backdrop: some View {
        RadialGradient(colors: [Color(red: 0.12, green: 0.25, blue: 0.34), ink],
                       center: small ? .top : .topLeading, startRadius: 0, endRadius: small ? 155 : 285)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 6) {
                Image(face).resizable().scaledToFit()
                    .frame(width: small ? 26 : 32, height: small ? 26 : 32)
                    .accessibilityHidden(true)
                if !small {
                    Text("GPU Pipeline").font(.system(size: 14, weight: .bold))
                    Spacer(minLength: 2)
                }
                Text(activity).bold().foregroundStyle(accent)
                    .accessibilityHint(entry.metrics.loadsPaused ? pauseDescription : "")
                if entry.connected && !small {
                    Text("· \(entry.queue.count) queued").foregroundStyle(muted)
                }
            }
            .font(.system(size: 12))
            if entry.connected {
                Spacer(minLength: 2)
                memory
                Spacer(minLength: 3)
                readings
                HStack(spacing: 3) {
                    if small {
                        Text("\(entry.queue.count) queued")
                    } else if entry.metrics.loadsPaused {
                        Text(pauseDescription).foregroundStyle(amber)
                    } else {
                        Text(entry.loadingModel ?? entry.activeModel ?? "Ready for work")
                            .truncationMode(.middle)
                    }
                    Spacer(minLength: 2)
                    age.layoutPriority(1)
                }
                .font(.system(size: small ? 10 : 11, weight: .medium))
                .minimumScaleFactor(0.85)
                .foregroundStyle(muted)
                .padding(.top, 3)
                if large { queue }
            } else {
                Spacer()
                Text("Status unavailable").font(.headline).lineLimit(2)
                Text(entry.connectionError ?? "Start GPU Pipeline to view activity.")
                    .font(.caption).foregroundStyle(muted).lineLimit(3)
                Spacer()
            }
        }
        .lineLimit(1)
        .foregroundStyle(.white)
        .padding(.horizontal, small ? 10 : 15)
        .padding(.vertical, small ? 10 : 11)
        .containerBackground(for: .widget) { backdrop }
        .widgetURL(URL(string: "gpupipeline://monitor"))
        .accessibilityHint("Open GPU Pipeline Monitor")
    }

    private var memory: some View {
        let reading = entry.memory
        let used = reading.used.map { gib($0) + " GiB" } ?? "Unavailable"
        let limit = reading.budget.map { $0 == 0 ? "No limit" : gib($0) + " GiB budget" }
            ?? "Budget unavailable"
        let over = (reading.fraction ?? 0) > 1
        return VStack(alignment: .leading, spacing: 2) {
            HStack {
                Text(small ? "Est. model memory" : "ESTIMATED MODEL MEMORY")
                    .font(.system(size: small ? 10 : 11, weight: .semibold)).tracking(small ? 0 : 0.6)
                    .foregroundStyle(muted)
                    .accessibilityLabel("Estimated model memory")
                Spacer(minLength: 2)
                if let percent = reading.percentage {
                    Text(percent).font(.system(size: small ? 12 : 14, weight: .bold))
                        .foregroundStyle(over ? amber : aqua)
                }
            }
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(used).font(.system(size: small ? 21 : 27, weight: .bold, design: .rounded))
                if !small { Text(limit).foregroundStyle(muted).font(.system(size: 13)) }
            }
            if small { Text(limit).font(.system(size: 11)).foregroundStyle(muted) }
            if let fill = reading.fill {
                let count = small ? 16 : 32
                HStack(spacing: 2) {
                    ForEach(0..<count, id: \.self) { index in
                        RoundedRectangle(cornerRadius: 1.5)
                            .fill(.white.opacity(0.19))
                            .overlay(alignment: .leading) {
                                GeometryReader { proxy in
                                    RoundedRectangle(cornerRadius: 1.5)
                                        .fill(over ? amber : aqua)
                                        .frame(width: proxy.size.width * min(1, max(0, fill * Double(count) - Double(index))))
                                }
                            }
                    }
                }
                .frame(height: small ? 5 : 6)
                .padding(.top, 2)
                .accessibilityHidden(true)
            }
        }
        .monospacedDigit()
        .minimumScaleFactor(0.82)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Estimated model memory")
        .accessibilityValue([used, limit, reading.percentage].compactMap { $0 }.joined(separator: ", "))
    }

    private var queue: some View {
        VStack(alignment: .leading, spacing: 0) {
            Rectangle().fill(.white.opacity(0.15)).frame(height: 1).padding(.vertical, 13)
            HStack {
                Text("JOB QUEUE")
                Spacer()
                Text(entry.metrics.sampledAt ?? entry.date, style: .time)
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
        .description("GPU utilization, estimated model memory, system memory pressure and queued jobs.")
        .contentMarginsDisabled()
        .supportedFamilies([.systemSmall, .systemMedium, .systemLarge])
    }
}

@main
struct GPUPipelineWidgetBundle: WidgetBundle {
    var body: some Widget { GPUPipelineWidget() }
}
