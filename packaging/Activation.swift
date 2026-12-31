import AppKit

// Development archives cannot activate a live service.
let desktop = Bundle.main.bundleURL.deletingLastPathComponent()
    .deletingLastPathComponent().deletingLastPathComponent()
guard let key = Bundle(url: desktop)?.object(forInfoDictionaryKey: "SUPublicEDKey") as? String,
      Data(base64Encoded: key)?.count == 32 else { exit(0) }

let task = Process()
task.executableURL = FileManager.default.homeDirectoryForCurrentUser
    .appendingPathComponent("Library/Application Support/GPU Pipeline/service-venv/bin/python")
task.arguments = ["-I", Bundle.main.url(forResource: "activate", withExtension: "py")!.path]
do {
    try task.run()
    task.waitUntilExit()
    if task.terminationStatus != 0 { throw CocoaError(.executableRuntimeMismatch) }
} catch {
    let alert = NSAlert()
    alert.messageText = "GPU Pipeline service update incomplete"
    alert.informativeText = "Check the service status before retrying. This update requires an existing GPU Pipeline installation."
    alert.runModal()
    exit(1)
}
