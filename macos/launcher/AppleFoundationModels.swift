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
                #if compiler(>=6.4) && !LEGACY_FM_SDK
                try write(["sufficient": model.contextSize >= 8192])
                #else
                // Let the backend run any synthetic generation through the same
                // serial queue, deadline and AI Activity recorder as a regular call.
                try write(["requiresProbe": true])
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
                // Usage is public on macOS 27. Counting transcript segments would
                // also count framing and overstate how much the model generated.
                #if compiler(>=6.4) && !LEGACY_FM_SDK
                let input = reply.usage.input.totalTokenCount
                let output = reply.usage.output.totalTokenCount
                #else
                // Xcode 26.3 cannot name Response.usage. Read those same public
                // fields from the 27.2+ runtime. Never guess that a reply finished
                // if this runtime doesn't expose the counts to the older SDK.
                let response = Mirror(reflecting: reply)
                guard let input = response.descendant("usage", "input", "totalTokenCount") as? Int,
                      let output = response.descendant("usage", "output", "totalTokenCount") as? Int
                else { exit(5) }
                #endif
                let finish = output >= request.max_tokens ? "length" : "stop"
                try write([
                    "model": "system",
                    "choices": [["message": ["content": reply.content], "finish_reason": finish]],
                    "usage": ["prompt_tokens": input, "completion_tokens": output]
                ])
            default:
                exit(4)
            }
        } catch {
            // Framework errors can contain the prompt. Return only an exit status.
            exit(3)
        }
    }
}
