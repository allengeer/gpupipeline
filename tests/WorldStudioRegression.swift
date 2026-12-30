import Foundation

@main
struct WorldStudioRegression {
    static func main() async throws {
        let client = InferenceClient(socketPath: CommandLine.arguments[1], clientName: "world-studio")
        let result = try await client.infer(
            model: "local-chat",
            context: ["messages": [["role": "user", "content": "Name a harbor"]]],
            priority: 1
        )
        guard result.status == "succeeded", result.output == "Moon Quay" else {
            fputs("Unexpected world assistant reply\n", stderr)
            exit(1)
        }
    }
}
