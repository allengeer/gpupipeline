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

private struct MemoryBlock: Identifiable {
    let id: String
    let model: String?
    let loading: Bool
    let active: Bool
}

private struct GPUPipelineWidgetView: View {
    @Environment(\.widgetFamily) private var family
    let entry: GPUStatusEntry
    private let gib = 1_073_741_824

    private var capacity: Int { max(1, min(192, Int(ceil(Double(max(entry.budgetBytes, 1)) / Double(gib))))) }
    private var blocks: [MemoryBlock] {
        var result: [MemoryBlock] = []
        var names = entry.residents
        if let loading = entry.loadingModel, !names.contains(loading) { names.append(loading) }
        for name in names {
            let bytes = entry.model(name)?.memory_bytes ?? gib
            let count = max(1, Int(ceil(Double(bytes) / Double(gib))))
            for index in 0..<count {
                result.append(MemoryBlock(id: "\(name)-\(index)", model: name,
                                          loading: entry.loadingModel == name, active: entry.activeModel == name))
            }
        }
        let free = max(0, capacity - result.count)
        result.append(contentsOf: (0..<free).map { _ in MemoryBlock(id: UUID().uuidString, model: nil, loading: false, active: false) })
        return Array(result.prefix(capacity))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            header
            if entry.connected {
                memoryHeading
                memoryGrid
                if family == .systemLarge {
                    queueSection
                } else {
                    footer
                }
            } else {
                offlineState
            }
            Spacer(minLength: 0)
        }
        .padding(family == .systemSmall ? 12 : 14)
        .containerBackground(Color(red: 23.0 / 255, green: 35.0 / 255, blue: 59.0 / 255), for: .widget)
    }

    private var header: some View {
        HStack(spacing: 6) {
            Image("GPUPipelineMark").resizable().frame(width: 15, height: 15)
            Text("GPU PIPELINE").font(.system(size: 10, weight: .bold, design: .monospaced)).tracking(1.2).foregroundStyle(.white.opacity(0.72))
            Spacer()
            Circle().fill(entry.connected ? .green : .orange).frame(width: 6, height: 6)
        }
    }

    private var memoryHeading: some View {
        HStack(alignment: .firstTextBaseline) {
            Text("GPU MEMORY").font(.system(size: 9, weight: .bold, design: .monospaced)).tracking(1).foregroundStyle(.white.opacity(0.42))
            Spacer()
            Text("\(gb(entry.usedBytes)) / \(gb(entry.budgetBytes)) GB")
                .font(.system(size: 11, weight: .semibold, design: .monospaced)).foregroundStyle(.white.opacity(0.88))
        }
    }

    private var memoryGrid: some View {
        let columns = Array(repeating: GridItem(.flexible(), spacing: 3), count: gridColumns)
        return LazyVGrid(columns: columns, spacing: 3) {
            ForEach(blocks) { block in
                memoryCell(block)
            }
        }
    }

    private func memoryCell(_ block: MemoryBlock) -> some View {
        let tint: Color = block.model.map { color(for: $0) } ?? .green
        let opacity: Double = block.model == nil ? 0.17 : (block.loading ? 0.55 : 0.88)
        let border: Color = tint.opacity(block.model == nil ? 0.3 : 0.8)
        let glow: Color = block.active ? tint.opacity(0.8) : .clear
        let state = block.loading ? "loading" : (block.active ? "inferencing" : "loaded")
        let label = block.model.map { $0 + ", " + state } ?? "Free GPU memory"
        let shape = RoundedRectangle(cornerRadius: 3)
        return shape.fill(tint.opacity(opacity))
            .overlay(shape.stroke(border, lineWidth: 0.7))
            .shadow(color: glow, radius: block.active ? 6 : 0)
            .phaseAnimator([false, true]) { content, phase in
                content.opacity(block.loading && phase ? 0.38 : 1)
            } animation: { _ in .easeInOut(duration: 0.6) }
            .frame(height: blockHeight)
            .accessibilityLabel(Text(label))
    }

    private var footer: some View {
        HStack(spacing: 6) {
            if let model = entry.loadingModel {
                Label("Loading \(model)", systemImage: "arrow.down.to.line")
                    .foregroundStyle(color(for: model))
            } else if let model = entry.activeModel {
                Label(model, systemImage: "waveform")
                    .foregroundStyle(color(for: model))
            } else {
                Label("Idle", systemImage: "checkmark.circle")
                    .foregroundStyle(.green)
            }
            Spacer(minLength: 3)
            Text("\(entry.queue.count) QUEUED").foregroundStyle(.white.opacity(0.42))
        }
        .font(.system(size: 9, weight: .medium, design: .monospaced)).lineLimit(1).minimumScaleFactor(0.7)
    }

    private var queueSection: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Text("JOB QUEUE").font(.system(size: 9, weight: .bold, design: .monospaced)).tracking(1).foregroundStyle(.white.opacity(0.42))
                Spacer()
                Text("\(entry.queue.count) WAITING").font(.system(size: 8, weight: .bold, design: .monospaced)).foregroundStyle(.white.opacity(0.35))
            }
            if let loading = entry.loadingModel {
                queueRow(model: loading, detail: "Loading into memory", loading: true)
            } else if let active = entry.activeModel {
                queueRow(model: active, detail: "Running inference", loading: false)
            }
            ForEach(entry.queue.prefix(3)) { item in
                queueRow(model: item.model, detail: "Request \(item.id.prefix(7))", loading: false)
            }
            if entry.queue.isEmpty && entry.activeModel == nil && entry.loadingModel == nil {
                Text("Queue is clear").font(.system(size: 10)).foregroundStyle(.white.opacity(0.38)).padding(.top, 2)
            }
        }
    }

    private func queueRow(model: String, detail: String, loading: Bool) -> some View {
        HStack(spacing: 6) {
            let count = max(1, Int(ceil(Double(entry.model(model)?.memory_bytes ?? gib) / Double(gib))))
            HStack(spacing: 2) {
                ForEach(0..<min(6, count), id: \.self) { index in
                    RoundedRectangle(cornerRadius: 2).fill(color(for: model).opacity(0.78))
                        .frame(width: 7, height: 7)
                        .phaseAnimator([false, true]) { cube, phase in
                            cube.offset(x: loading && phase ? 12 + CGFloat(index % 3) * 2 : 0)
                                .opacity(loading && phase ? 0.35 : 0.85)
                        } animation: { _ in .easeInOut(duration: 0.7) }
                        .accessibilityHidden(true)
                }
                if count > 6 { Text("+\(count - 6)").font(.system(size: 7, design: .monospaced)).foregroundStyle(.white.opacity(0.5)) }
            }
            VStack(alignment: .leading, spacing: 1) {
                Text(model).font(.system(size: 9, weight: .semibold)).lineLimit(1)
                Text(detail).font(.system(size: 7, design: .monospaced)).foregroundStyle(.white.opacity(0.42)).lineLimit(1)
            }
            Spacer(minLength: 0)
            if loading { Image(systemName: "arrow.right").font(.system(size: 8, weight: .bold)).foregroundStyle(color(for: model)) }
        }
        .padding(.horizontal, 7).padding(.vertical, 5)
        .background(loading ? color(for: model).opacity(0.10) : .white.opacity(0.035), in: RoundedRectangle(cornerRadius: 6))
    }

    private var offlineState: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text("GPU Pipeline offline").font(.system(size: 12, weight: .semibold)).foregroundStyle(.white)
            Text(entry.connectionError ?? "Start the service to see memory and jobs.")
                .font(.system(size: 8, design: .monospaced)).foregroundStyle(.white.opacity(0.48)).lineLimit(3)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
    }

    private var gridColumns: Int {
        switch family { case .systemSmall: 7; case .systemMedium: 16; default: 16 }
    }
    private var blockHeight: CGFloat { family == .systemSmall ? 11 : (family == .systemMedium ? 11 : 12) }
    private func gb(_ value: Int) -> String { String(format: "%.1f", Double(value) / Double(gib)) }

    private func color(for name: String) -> Color {
        let palette: [Color] = [Color(red: 0.19, green: 0.66, blue: 0.98), Color(red: 0.67, green: 0.42, blue: 0.98), Color(red: 0.98, green: 0.38, blue: 0.34), Color(red: 0.98, green: 0.64, blue: 0.2), Color(red: 0.21, green: 0.81, blue: 0.64)]
        let hash = name.unicodeScalars.reduce(0) { ($0 &* 31) &+ Int($1.value) }
        return palette[abs(hash % palette.count)]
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
        .supportedFamilies([.systemSmall, .systemMedium, .systemLarge])
    }
}

@main
struct GPUPipelineWidgetBundle: WidgetBundle {
    var body: some Widget { GPUPipelineWidget() }
}
