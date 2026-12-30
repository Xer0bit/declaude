import Foundation

struct APIError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

@MainActor
final class APIClient {
    let baseURL: URL

    init(baseURL: URL? = nil) {
        if let baseURL {
            self.baseURL = baseURL
            return
        }
        let env = ProcessInfo.processInfo.environment["DECLAUDE_API"] ?? "http://127.0.0.1:8898"
        self.baseURL = URL(string: env) ?? URL(string: "http://127.0.0.1:8898")!
    }

    private func request(_ method: String, _ path: String, _ body: [String: Any]? = nil) async throws -> Any {
        let rel = path.hasPrefix("/") ? String(path.dropFirst()) : path
        var req = URLRequest(url: baseURL.appendingPathComponent(rel))
        req.httpMethod = method
        req.timeoutInterval = 15
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.setValue("1", forHTTPHeaderField: "X-Guard")
            req.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, resp) = try await URLSession.shared.data(for: req)
        if let http = resp as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
            let dict = (try? JSONSerialization.jsonObject(with: data)) as? JSON
            throw APIError(message: dict?.str("error") ?? "HTTP \(http.statusCode)")
        }
        return (try? JSONSerialization.jsonObject(with: data)) ?? [:]
    }

    func get(_ path: String) async throws -> Any { try await request("GET", path) }
    func post(_ path: String, _ body: [String: Any]) async throws -> Any { try await request("POST", path, body) }
    func postJSON(_ path: String, _ body: [String: Any]) async throws -> JSON {
        (try await post(path, body)) as? JSON ?? [:]
    }
}
