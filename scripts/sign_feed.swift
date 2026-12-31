import Foundation
import CryptoKit

// The release secret is a base64-encoded 32-byte Ed25519 seed, passed on stdin.
let archive = URL(fileURLWithPath: CommandLine.arguments[1])
let info = NSDictionary(contentsOfFile: CommandLine.arguments[2])!
let seed = Data(base64Encoded: readLine() ?? "") ?? Data()
let key = try Curve25519.Signing.PrivateKey(rawRepresentation: seed)
guard key.publicKey.rawRepresentation.base64EncodedString() == info["SUPublicEDKey"] as? String,
      let version = info["CFBundleShortVersionString"] as? String,
      version.range(of: #"^[0-9]+\.[0-9]+\.[0-9]+$"#, options: .regularExpression) != nil,
      let build = Int(info["CFBundleVersion"] as? String ?? ""),
      archive.lastPathComponent == "GPUPipelineDesktop.zip" else { exit(1) }
let bytes = try Data(contentsOf: archive)
let signature = try key.signature(for: bytes)
guard key.publicKey.isValidSignature(signature, for: bytes) else { exit(1) }
print("""
<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">
<channel><title>GPU Pipeline</title><item>
<title>GPU Pipeline \(version)</title>
<sparkle:version>\(build)</sparkle:version>
<sparkle:shortVersionString>\(version)</sparkle:shortVersionString>
<sparkle:minimumSystemVersion>14.0</sparkle:minimumSystemVersion>
<enclosure url="https://github.com/allengeer/gpupipeline/releases/download/v\(version)/GPUPipelineDesktop.zip" length="\(bytes.count)" type="application/zip" sparkle:edSignature="\(signature.base64EncodedString())"/>
</item></channel></rss>
""")
