import Foundation
import FoundationModels

@Generable enum Intent {
    case progress
    case failures
    case nextStep
    case unsupported
}
@Generable struct Selection {
    @Guide(description: "Use nextStep for what to do next, failures for failed or blocked work, progress for status and summaries, otherwise unsupported.")
    var intent: Intent
    @Guide(description: "Exact target_id explicitly mentioned by the question, or empty string for all visible projects.")
    var target: String
}

guard SystemLanguageModel.default.availability == .available else { exit(2) }
let input = String(decoding: FileHandle.standardInput.readDataToEndOfFile(), as: UTF8.self)
let session = LanguageModelSession(instructions: "Classify this workspace question. Only choose a project when the user names it.")
let choice = try await session.respond(to: input, generating: Selection.self).content
let data = try JSONSerialization.data(withJSONObject: ["intent": String(describing: choice.intent), "target": choice.target])
print(String(decoding: data, as: UTF8.self))
