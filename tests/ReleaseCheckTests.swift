import Foundation

@main
struct ReleaseCheckTests {
    static func main() async throws {
        let releases = Data("""
        [
          {"tag_name":"v0.10.0","draft":false,"prerelease":true,"assets":[{"name":"GPU-Pipeline-macos-arm64.pkg"}]},
          {"tag_name":"v0.9.9","draft":false,"prerelease":false,"assets":[{"name":"GPU-Pipeline-macos-arm64.pkg"}]},
          {"tag_name":"v1.0.0","draft":true,"prerelease":false,"assets":[{"name":"GPU-Pipeline-macos-arm64.pkg"}]},
          {"tag_name":"v2.0.0","draft":false,"prerelease":false,"assets":[{"name":"source.zip"}]},
          {"tag_name":"v3.0.0/other","draft":false,"prerelease":false,"assets":[{"name":"GPU-Pipeline-macos-arm64.pkg"}]}
        ]
        """.utf8)
        let latest = try PipelineRelease.latest(in: releases, installed: "0.9.9", skipping: nil)
        precondition(latest?.download.absoluteString == "https://github.com/allengeer/gpupipeline/releases/download/v0.10.0/GPU-Pipeline-macos-arm64.pkg")
        for (installed, skipped) in [("0.3.0", "v0.10.0"), ("0.10.0", ""), ("1.0.0", "")] {
            let result = try PipelineRelease.latest(in: releases, installed: installed, skipping: skipped)
            precondition(result == nil)
        }
        do {
            _ = try PipelineRelease.latest(in: Data("{}".utf8), installed: "0.3.1", skipping: nil)
            fatalError("Expected malformed feed to fail")
        } catch is DecodingError {}
        let fixture = Data("abc".utf8)
        let digest = "sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        try PipelineRelease.verify(fixture, digest: digest)
        for invalid in [nil, "sha256:bad", digest] {
            do {
                try PipelineRelease.verify(Data("tampered".utf8), digest: invalid)
                fatalError("Unverified package accepted")
            } catch PipelineRelease.UpdateError.checksum {}
        }
        if CommandLine.arguments.contains("--live") {
            let current = try await PipelineRelease.fetch(installed: "0.0.0", skipping: nil)
            guard let current else { throw URLError(.cannotParseResponse) }
            let file = try await current.verifiedInstaller()
            defer { try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
            print("Verified LSO installer", file.lastPathComponent)
            print("Latest GitHub installer:", current.tag_name)
        }
        print("Release checks passed")
    }
}
