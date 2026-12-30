import SwiftUI

enum Page: String, CaseIterable, Identifiable {
    case overview = "Overview"
    case usage = "Usage & limits"
    case sessions = "Sessions"
    case resources = "Resources"
    case findings = "Findings"
    case access = "Access"
    case permissions = "Permissions"
    case instructions = "Instructions"
    case extensions = "Extensions"
    case ownership = "Ownership"
    case brain = "Brain & caches"
    case network = "Network"
    case protection = "Protection"

    var id: String { rawValue }

    var icon: String {
        switch self {
        case .overview: return "hand.raised"
        case .usage: return "chart.bar"
        case .sessions: return "play.circle"
        case .resources: return "cpu"
        case .findings: return "exclamationmark.triangle"
        case .access: return "folder"
        case .permissions: return "lock"
        case .instructions: return "doc.text"
        case .extensions: return "puzzlepiece"
        case .ownership: return "checkmark.seal"
        case .brain: return "archivebox"
        case .network: return "network"
        case .protection: return "shield.lefthalf.filled"
        }
    }
}

@main
struct DeClaudeApp: App {
    @StateObject private var model = AppModel()

    var body: some Scene {
        WindowGroup("DeClaude") {
            ContentView()
                .environmentObject(model)
                .frame(minWidth: 980, minHeight: 640)
        }
    }
}

@MainActor
final class AppModel: ObservableObject {
    @Published var page: Page = .overview
    @Published var state: JSON = [:]
    @Published var inspect: JSON = [:]
    @Published var manage: JSON = [:]
    @Published var reachable = false
    @Published var loading = true
    @Published var error: String?
    @Published var message: String?
    let api = APIClient()
    private var loop: Task<Void, Never>?

    func start() {
        guard loop == nil else { return }
        loop = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refresh()
                try? await Task.sleep(nanoseconds: 2_000_000_000)
            }
        }
    }

    func refresh() async {
        do {
            async let s = api.get("/api/state")
            async let i = api.get("/api/inspect")
            async let m = api.get("/api/manage")
            let (sv, iv, mv) = try await (s, i, m)
            state = sv as? JSON ?? [:]
            inspect = iv as? JSON ?? [:]
            manage = mv as? JSON ?? [:]
            reachable = true
        } catch {
            reachable = false
        }
        loading = false
    }

    func perform(_ path: String, _ body: [String: Any]) async -> JSON {
        do {
            let r = try await api.postJSON(path, body)
            if let e = r["error"] as? String {
                error = e
            } else if let n = r["note"] as? String {
                message = n
            }
            await refresh()
            return r
        } catch let err {
            error = err.localizedDescription
            return ["error": err.localizedDescription]
        }
    }

    func manageAction(_ body: [String: Any]) async -> JSON {
        await perform("/api/manage", body)
    }

    func gov(_ op: String, _ extra: [String: Any] = [:]) async -> JSON {
        var b = extra
        b["a"] = "gov"
        b["op"] = op
        return await perform("/api/manage", b)
    }
}
