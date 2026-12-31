import SwiftUI

struct ContentView: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        NavigationSplitView {
            List(Page.allCases, selection: $model.page) { p in
                Label(p.rawValue, systemImage: p.icon).tag(p)
            }
            .listStyle(.sidebar)
            .navigationSplitViewColumnWidth(min: 180, ideal: 200, max: 260)
        } detail: {
            VStack(spacing: 0) {
                if !model.reachable && !model.loading {
                    if model.starting {
                        Banner(text: "Starting the DeClaude daemon...", color: .blue)
                    } else {
                        Banner(text: "Daemon unreachable at \(model.api.baseURL.absoluteString).", color: .orange, button: "Start daemon") { model.startDaemon() }
                    }
                }
                if let e = model.error {
                    Banner(text: e, color: .red) { model.error = nil }
                }
                if let m = model.message {
                    Banner(text: m, color: .blue) { model.message = nil }
                }
                ScrollView {
                    Group { detailView }
                        .padding(20)
                        .frame(maxWidth: 1120, alignment: .leading)
                }
            }
            .navigationTitle(model.page.rawValue)
            .background(Color(nsColor: .windowBackgroundColor))
        }
        .task { model.start() }
    }

    @ViewBuilder private var detailView: some View {
        if model.loading {
            ProgressView("Connecting to the daemon...")
        } else {
            switch model.page {
            case .overview: OverviewView()
            case .network: NetworkView()
            case .findings: FindingsView()
            case .access: AccessView()
            case .resources: ResourcesView()
            case .sessions: SessionsView()
            case .brain: BrainView()
            case .permissions: PermissionsView()
            case .protection: ProtectionView()
            case .usage: UsageView()
            case .instructions: InstructionsView()
            case .extensions: ExtensionsView()
            case .ownership: OwnershipView()
            }
        }
    }
}

struct Banner: View {
    let text: String
    let color: Color
    var button = "Dismiss"
    var action: (() -> Void)? = nil

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "exclamationmark.triangle").foregroundStyle(color)
            Text(text).font(.callout).lineLimit(3).textSelection(.enabled)
            Spacer()
            if let action {
                Button(button) { action() }.controlSize(.small)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
        .frame(maxWidth: .infinity)
        .background(color.opacity(0.12))
    }
}
