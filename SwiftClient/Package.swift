// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "GPUPipelineClient",
    platforms: [.macOS(.v13)],
    products: [
        .library(name: "GPUPipelineClient", targets: ["GPUPipelineClient"]),
        .executable(name: "GPUPipelineMonitor", targets: ["GPUPipelineMonitor"])
    ],
    targets: [
        .target(name: "GPUPipelineClient"),
        .executableTarget(name: "GPUPipelineMonitor", dependencies: ["GPUPipelineClient"], resources: [.process("Resources")]),
        .executableTarget(name: "ClientExample", dependencies: ["GPUPipelineClient"])
    ]
)
