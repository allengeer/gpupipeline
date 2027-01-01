import Foundation

@objc(PipelineMenuOperations) protocol MenuOperations {
    func perform(_ data: Data, reply: @escaping (Data) -> Void)
}

struct ScanItem: Codable {
    let id, name, kind, path: String
    let families: [String]
    var family: String?
    var revision: String?
}

struct MenuRequest: Codable {
    let action: String
    var roots: [String] = []
    var selection: ScanItem?
}

struct MenuReply: Codable {
    var state: String?
    var message: String?
    var items: [ScanItem]?
    var error: String?
}

#if SERVICE_HELPER
// Embedded XPC service, never registered as a global Mach service.
@main final class MenuHelper: NSObject, NSXPCListenerDelegate, MenuOperations {
    static func main() {
        let listener = NSXPCListener.service()
        let helper = MenuHelper()
        listener.delegate = helper
        withExtendedLifetime(helper) { listener.resume() }
    }

    func listener(_ listener: NSXPCListener, shouldAcceptNewConnection connection: NSXPCConnection) -> Bool {
        guard connection.effectiveUserIdentifier == getuid() else { return false }
        connection.exportedInterface = NSXPCInterface(with: MenuOperations.self)
        connection.exportedObject = self
        connection.resume()
        return true
    }

    func perform(_ data: Data, reply: @escaping (Data) -> Void) {
        do {
            let request = try JSONDecoder().decode(MenuRequest.self, from: data)
            let home = FileManager.default.homeDirectoryForCurrentUser
            let support = home.appendingPathComponent("Library/Application Support/GPU Pipeline")
            let python = support.appendingPathComponent("service-venv/bin/python")
            guard FileManager.default.isExecutableFile(atPath: python.path) else {
                throw CocoaError(.fileNoSuchFile)
            }
            let task = Process()
            task.executableURL = python
            task.arguments = ["-I", "-m", "gpu_pipeline.menu_scan"]
            // Sparkle installs a versioned wheel beside the original venv.
            let plist = home.appendingPathComponent("Library/LaunchAgents/com.gpupipeline.service.plist")
            if let info = try PropertyListSerialization.propertyList(from: Data(contentsOf: plist), format: nil) as? [String: Any],
               let env = info["EnvironmentVariables"] as? [String: String], let path = env["PYTHONPATH"] {
                let release = URL(fileURLWithPath: path).resolvingSymlinksInPath()
                guard release.deletingLastPathComponent().path == support.appendingPathComponent("releases").resolvingSymlinksInPath().path else {
                    throw CocoaError(.fileReadInvalidFileName)
                }
                task.arguments = ["-I", "-c", "import sys,runpy;sys.path.insert(0,sys.argv[1]);runpy.run_module('gpu_pipeline.menu_scan',run_name='__main__')", release.path]
            }
            let input = Pipe(), output = Pipe()
            task.standardInput = input
            task.standardOutput = output
            task.standardError = FileHandle.nullDevice
            try task.run()
            let timeout = DispatchWorkItem { if task.isRunning { task.terminate() } }
            DispatchQueue.global().asyncAfter(deadline: .now() + (request.action == "status" ? 8 : 300), execute: timeout)
            defer { timeout.cancel() }
            try input.fileHandleForWriting.write(contentsOf: JSONEncoder().encode(request))
            try input.fileHandleForWriting.close()
            let result = output.fileHandleForReading.readDataToEndOfFile()
            task.waitUntilExit()
            guard task.terminationStatus == 0 else { throw CocoaError(.executableRuntimeMismatch) }
            reply(result)
        } catch {
            reply((try? JSONEncoder().encode(MenuReply(error: "Check the GPU Pipeline installation and retry. " + error.localizedDescription))) ?? Data())
        }
    }
}
#else
final class MenuClient {
    private let connection = NSXPCConnection(serviceName: "codes.lonestar.gpupipeline.controls")
    init() {
        connection.remoteObjectInterface = NSXPCInterface(with: MenuOperations.self)
        connection.resume()
    }
    deinit { connection.invalidate() }

    func send(_ request: MenuRequest) async throws -> MenuReply {
        let data = try JSONEncoder().encode(request)
        let result: Data = try await withCheckedThrowingContinuation { continuation in
            let proxy = connection.remoteObjectProxyWithErrorHandler { continuation.resume(throwing: $0) }
            guard let service = proxy as? MenuOperations else {
                continuation.resume(throwing: CocoaError(.xpcConnectionInvalid))
                return
            }
            service.perform(data) { continuation.resume(returning: $0) }
        }
        let response = try JSONDecoder().decode(MenuReply.self, from: result)
        if let error = response.error { throw NSError(domain: "GPU Pipeline", code: 1, userInfo: [NSLocalizedDescriptionKey: error]) }
        return response
    }
}

struct MenuState {
    var state = "Checking"
    var changing = false
    func allows(_ action: String, updating: Bool) -> Bool {
        guard !changing, !updating else { return false }
        switch action {
        case "start": return state == "Stopped"
        case "stop", "restart": return state == "Ready"
        case "preview": return true
        default: return false
        }
    }
}
#endif
