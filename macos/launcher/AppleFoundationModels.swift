// One request from the embedded backend per process. Only stdin and stdout carry content.
// The app signs this executable with the other bundled helpers. It never opens a listener.
import Foundation
import FoundationModels

private struct Request: Decodable {
    struct Message: Decodable {
        let role: String
        let content: String
    }
    let model: String
    let messages: [Message]
    let max_tokens: Int
    let temperature: Double
}

private func write(_ object: [String: Any]) throws {
    let data = try JSONSerialization.data(withJSONObject: object)
    guard data.count <= 1_048_576 else { exit(4) }
    FileHandle.standardOutput.write(data)
}

@main
private struct AppleFoundationModels {
    static func main() async {
        guard #available(macOS 27.2, *), CommandLine.arguments.count == 2 else { exit(2) }
        let model = SystemLanguageModel.default
        guard model.isAvailable else { exit(2) }
        do {
            switch CommandLine.arguments[1] {
            case "models":
                try write(["data": [["id": "system"]]])
            case "context":
                #if compiler(>=6.3) && !LEGACY_FM_SDK
                try write(["sufficient": model.contextSize >= 8192])
                #else
                // Xcode 26.3 has no contextSize API. On 27.3 the system session accepts
                // 8,135 single-token words + its 56-token template + one reply, and refuses
                // one more. A failed probe never counts as evidence of sufficient space.
                let prompt = Array(repeating: "pebble", count: 8135).joined(separator: " ")
                _ = try await LanguageModelSession(model: model).respond(
                    to: prompt, options: GenerationOptions(maximumResponseTokens: 1))
                try write(["sufficient": true])
                #endif
            case "generate":
                let data = FileHandle.standardInput.readDataToEndOfFile()
                guard data.count <= 1_048_576 else { exit(4) }
                let request = try JSONDecoder().decode(Request.self, from: data)
                guard request.model == "system", (1...8192).contains(request.max_tokens),
                      let user = request.messages.last, user.role == "user",
                      request.messages.count == 1 ||
                          (request.messages.count == 2 && request.messages[0].role == "system")
                else { exit(4) }
                let instructions = request.messages.count == 2 ? request.messages[0].content : nil
                let session = LanguageModelSession(model: model, instructions: instructions)
                let options = GenerationOptions(temperature: request.temperature, maximumResponseTokens: request.max_tokens)
                let reply = try await session.respond(to: user.content, options: options)
                var result: [String: Any] = [
                    "model": "system", "choices": [["message": ["content": reply.content]]]
                ]
                #if compiler(>=6.3) && !LEGACY_FM_SDK
                if let input = try? await model.tokenCount(for: session.transcript.dropLast()),
                   let output = try? await model.tokenCount(for: session.transcript.suffix(1)) {
                    result["usage"] = ["prompt_tokens": input, "completion_tokens": output]
                }
                #endif
                try write(result)
            default:
                exit(4)
            }
        } catch {
            // Framework errors can contain the prompt. Return only an exit status.
            exit(3)
        }
    }
}
