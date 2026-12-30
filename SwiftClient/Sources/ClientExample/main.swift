import Foundation
import GPUPipelineClient

@main
struct ClientExample {
    static func main() async throws {
        let socket = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] :
            NSHomeDirectory() + "/Library/Application Support/GPU Pipeline/pipeline.sock"
        let client = InferenceClient(socketPath: socket, clientName: "sample-swift-app")
        let models = try await client.models()
        guard let model = models.first else {
            print("No models are configured in the GPU Pipeline service.")
            return
        }
        let job = try await client.submit(
            model: model.name,
            context: ["messages": [["role": "user", "content": "Reply with READY."]]],
            priority: 0
        )
        print("Accepted job \(job.requestID)")
        let result = try await job.result()
        print(result.output ?? result.error ?? "No output")
        print("Tokens input/output/total: \(result.input_tokens ?? 0)/\(result.output_tokens ?? 0)/\(result.total_tokens ?? 0)")
        print("Timings queue/load/inference/total: \(result.queued_seconds ?? 0)/\(result.model_load_seconds ?? 0)/\(result.inference_seconds ?? 0)/\(result.total_seconds ?? 0) s")
    }
}
