import Foundation

struct PipelineRelease: Decodable {
    struct Asset: Decodable { let name: String }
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
