import Foundation
import CryptoKit

struct PipelineRelease: Decodable {
    struct Asset: Decodable { let name: String; let digest: String? }
    let tag_name: String
    let draft: Bool
    let prerelease: Bool
    let assets: [Asset]

    static let package = "GPU-Pipeline-macos-arm64.pkg"
    static let feed = URL(string: "https://api.github.com/repos/allengeer/gpupipeline/releases?per_page=100")!

    // Accept only canonical vMAJOR.MINOR.PATCH tags before constructing a download URL.
    static func components(_ tag: String) -> [Int]? {
        guard tag.first == "v" else { return nil }
        let parts = tag.dropFirst().split(separator: ".", omittingEmptySubsequences: false)
        let numbers = parts.compactMap { Int($0) }
        guard numbers.count == 3, numbers.allSatisfy({ $0 >= 0 }),
              "v" + numbers.map(String.init).joined(separator: ".") == tag else { return nil }
        return numbers
    }

    static func latest(in data: Data, installed: String, skipping: String?) throws -> PipelineRelease? {
        guard var best = components("v" + installed) else { throw URLError(.cannotParseResponse) }
        var result: PipelineRelease?
        for release in try JSONDecoder().decode([PipelineRelease].self, from: data) {
            guard !release.draft, let version = components(release.tag_name),
                  best.lexicographicallyPrecedes(version),
                  release.assets.contains(where: { $0.name == package }) else { continue }
            best = version
            result = release
        }
        return result?.tag_name == skipping ? nil : result
    }

    static func fetch(installed: String, skipping: String?) async throws -> PipelineRelease? {
        var request = URLRequest(url: feed, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 20)
        request.setValue("GPUPipelineDesktop/" + installed, forHTTPHeaderField: "User-Agent")
        let (data, response) = try await URLSession.shared.data(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        return try latest(in: data, installed: installed, skipping: skipping)
    }

    var download: URL {
        URL(string: "https://github.com/allengeer/gpupipeline/releases/download/\(tag_name)/\(Self.package)")!
    }
}

extension PipelineRelease {
    enum UpdateError: LocalizedError {
        case checksum, signature, installer
        var errorDescription: String? {
            switch self {
            case .checksum: return "The installer could not be verified against the GitHub release checksum."
            case .signature: return "The installer does not have a verified Lone Star Observatories signature."
            case .installer: return "macOS Installer could not open the package."
            }
        }
    }

    static func verify(_ data: Data, digest: String?) throws {
        let hex = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
        guard digest == "sha256:" + hex else { throw UpdateError.checksum }
    }

    static func verifySigner(_ file: URL) throws {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/sbin/pkgutil")
        process.arguments = ["--check-signature", file.path]
        process.environment = ["LANG": "C", "LC_ALL": "C", "PATH": "/usr/bin:/usr/sbin:/bin"]
        let pipe = Pipe()
        process.standardOutput = pipe
        try process.run()
        let output = String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        process.waitUntilExit()
        let signer = "1. Developer ID Installer: Lone Star Observatories LLC (Z4XV8FPRJF)"
        guard process.terminationStatus == 0,
              output.split(separator: "\n").contains(where: { $0.trimmingCharacters(in: .whitespaces) == signer })
        else { throw UpdateError.signature }
    }

    func verifiedInstaller() async throws -> URL {
        let request = URLRequest(url: download, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 120)
        let (temporary, response) = try await URLSession.shared.download(for: request)
        defer { try? FileManager.default.removeItem(at: temporary) }
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        let data = try Data(contentsOf: temporary, options: .mappedIfSafe)
        try Self.verify(data, digest: assets.first { $0.name == Self.package }?.digest)
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        let file = directory.appendingPathComponent(Self.package)
        do {
            try FileManager.default.moveItem(at: temporary, to: file)
            try Self.verifySigner(file)
            return file
        } catch {
            try? FileManager.default.removeItem(at: directory)
            throw error
        }
    }
}
