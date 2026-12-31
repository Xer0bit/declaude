import SwiftUI

struct OverviewView: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        let ins = model.inspect
        let snap = ins.obj("snap")
        let acc = ins.obj("access")
        let guardSt = ins.obj("guard")
        let fw = ins.obj("firewall")
        VStack(alignment: .leading, spacing: 16) {
            if snap.int("count") == 0 {
                Card {
                    Text("Claude is not running").font(.headline)
                    Text("Start Claude inside the guard with `declaude run`, or use Protection to restart it inside the guard.")
                        .foregroundStyle(.secondary).font(.callout)
                }
            }
            HStack(spacing: 12) {
                StatCard(title: "Processes", value: "\(snap.int("count"))")
                StatCard(title: "CPU", value: String(format: "%.1f%%", snap.num("total_cpu") ?? 0))
                StatCard(title: "Memory", value: String(format: "%.0f MB", snap.num("total_pss_mb") ?? 0), sub: "phys_footprint")
            }
            .fixedSize(horizontal: false, vertical: true)
            Card("Guard") {
                if guardSt.bool("running") {
                    GuardRow(label: "Proxied via the local guard proxy", ok: guardSt.bool("proxied"))
                    GuardRow(label: "Sandboxed (sandbox-exec)", ok: guardSt.bool("sandboxed"))
                    GuardRow(label: "Kernel firewall", ok: false, note: fw.bool("available") ? "" : "not available on macOS")
                    GuardRow(label: "Fake machine ID", ok: guardSt.bool("fake_machine_id"),
                             note: guardSt.bool("fake_machine_id") ? "" : "off — launch with: declaude run --fake-id")
                } else {
                    Text("Claude is not running.").foregroundStyle(.secondary).font(.callout)
                }
            }
            let top = Array(acc.objs("findings").filter { ["high", "warn"].contains($0.str("sev")) }.prefix(5))
            if !top.isEmpty {
                Card("Needs attention") {
                    ForEach(Array(top.enumerated()), id: \.offset) { pair in
                        HStack(alignment: .top, spacing: 8) {
                            Badge(text: pair.element.str("sev"), color: sevColor(pair.element.str("sev")))
                            VStack(alignment: .leading, spacing: 2) {
                                Text(pair.element.str("title")).font(.callout.weight(.medium))
                                Text(pair.element.str("detail")).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                            }
                        }
                    }
                }
            }
        }
    }
}

struct NetworkView: View {
    @EnvironmentObject var model: AppModel
    @State private var pattern = ""

    var body: some View {
        let policy = model.state.obj("policy")
        let groups = policy.objs("groups")
        let custom = policy.objs("custom")
        let events = Array(model.state.objs("events").reversed().prefix(150))
        VStack(alignment: .leading, spacing: 16) {
            Card("Unmatched hosts") {
                let def = policy.str("default")
                HStack(spacing: 10) {
                    Text("Action for hosts no rule claims:").font(.callout)
                    Badge(text: def, color: def == "allow" ? .green : .red)
                    Spacer()
                    ActionButton(title: def == "allow" ? "Use strict (block unmatched)" : "Use learn mode (allow unmatched)",
                                 destructive: def == "allow") {
                        _ = await model.perform("/api/default", ["action": def == "allow" ? "block" : "allow"])
                    }
                }
                Text("On macOS rules are enforced by the proxy only: anything that ignores the proxy is not blocked at the kernel.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Card("Capabilities") {
                ForEach(Array(groups.enumerated()), id: \.offset) { pair in
                    let g = pair.element
                    HStack(alignment: .top, spacing: 10) {
                        Badge(text: g.str("action"), color: g.str("action") == "allow" ? .green : .red)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(g.str("name")).font(.callout.weight(.medium))
                            Text(g.str("desc")).font(.caption).foregroundStyle(.secondary)
                            Text(g.strings("patterns").joined(separator: ", ")).font(.caption2).foregroundStyle(.secondary).lineLimit(2)
                        }
                        Spacer()
                        ActionButton(title: g.str("action") == "allow" ? "Block" : "Allow", destructive: g.str("action") == "allow") {
                            _ = await model.perform("/api/group", ["id": g.str("id"), "action": g.str("action") == "allow" ? "block" : "allow"])
                        }
                    }
                    Divider()
                }
            }
            Card("Custom rules") {
                ForEach(Array(custom.enumerated()), id: \.offset) { pair in
                    HStack(spacing: 8) {
                        Badge(text: pair.element.str("action"), color: pair.element.str("action") == "allow" ? .green : .red)
                        Text(pair.element.str("pattern")).font(.callout.monospaced())
                        Spacer()
                        ActionButton(title: "Remove", destructive: true) {
                            _ = await model.perform("/api/custom", ["pattern": pair.element.str("pattern"), "action": "clear"])
                        }
                    }
                }
                HStack(spacing: 8) {
                    TextField("host or *.wildcard", text: $pattern).textFieldStyle(.roundedBorder).frame(width: 260)
                    ActionButton(title: "Allow") {
                        _ = await model.perform("/api/custom", ["pattern": pattern, "action": "allow"])
                    }
                    ActionButton(title: "Block") {
                        _ = await model.perform("/api/custom", ["pattern": pattern, "action": "block"])
                    }
                }
            }
            Card("Recent connections") {
                if events.isEmpty { Text("No connections yet.").foregroundStyle(.secondary) }
                ForEach(Array(events.enumerated()), id: \.offset) { pair in
                    let e = pair.element
                    HStack(spacing: 8) {
                        Badge(text: e.str("action"), color: e.str("action") == "allow" ? .green : .red)
                        Text(e.str("host")).font(.callout.monospaced()).frame(width: 230, alignment: .leading)
                        Text(e.str("proc")).font(.caption).foregroundStyle(.secondary).frame(width: 140, alignment: .leading)
                        Text(e.str("rule")).font(.caption).foregroundStyle(.secondary)
                        Spacer()
                        Text("↑\(fmtBytes(e.num("up") ?? 0)) ↓\(fmtBytes(e.num("down") ?? 0))").font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        }
    }
}

struct FindingsView: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        let findings = model.inspect.obj("access").objs("findings")
        let cats = ["secrets", "browser", "files", "exec", "network", "cost", "isolation", "persistence"]
        VStack(alignment: .leading, spacing: 16) {
            if findings.isEmpty { Text("No findings yet.").foregroundStyle(.secondary) }
            ForEach(cats, id: \.self) { cat in
                let items = findings.filter { $0.str("cat") == cat }
                if !items.isEmpty {
                    Card(cat.capitalized) {
                        ForEach(Array(items.enumerated()), id: \.offset) { pair in
                            FindingRow(f: pair.element)
                        }
                    }
                }
            }
            let other = findings.filter { !cats.contains($0.str("cat")) }
            if !other.isEmpty {
                Card("Other") {
                    ForEach(Array(other.enumerated()), id: \.offset) { pair in FindingRow(f: pair.element) }
                }
            }
        }
    }
}

struct FindingRow: View {
    let f: JSON
    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .top, spacing: 8) {
                Badge(text: f.str("sev"), color: sevColor(f.str("sev")))
                Text(f.str("title")).font(.callout.weight(.medium))
            }
            Text(f.str("detail")).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
            Text("source: \(f.str("src"))").font(.caption2).foregroundStyle(.secondary)
        }
        .padding(.vertical, 4)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct AccessView: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        let access = model.inspect.obj("access")
        let perm = access.obj("perm")
        let global = perm.obj("global")
        VStack(alignment: .leading, spacing: 16) {
            Card("Permission rules (global)") {
                KV("Default mode", global.str("defaultMode"))
                KV("Allow", global.strings("allow").joined(separator: ", ").ifEmpty("none"))
                KV("Deny", global.strings("deny").joined(separator: ", ").ifEmpty("none"))
                KV("Ask", global.strings("ask").joined(separator: ", ").ifEmpty("none"))
                let hooks = perm.objs("hooks")
                KV("Hooks", hooks.isEmpty ? "none" : hooks.map { "\($0.str("event")): \($0.str("command"))" }.joined(separator: "\n"))
            }
            Card("Project access") {
                let projects = perm.objs("projects")
                if projects.isEmpty { Text("No active sessions.").foregroundStyle(.secondary) }
                ForEach(Array(projects.enumerated()), id: \.offset) { pair in
                    let p = pair.element
                    VStack(alignment: .leading, spacing: 3) {
                        HStack {
                            Text(p.str("cwd")).font(.callout.monospaced())
                            Spacer()
                            Badge(text: p.bool("trusted") ? "trusted" : "not trusted", color: p.bool("trusted") ? .green : .orange)
                        }
                        if !p.strings("mcp").isEmpty {
                            Text("MCP: " + p.strings("mcp").joined(separator: ", ")).font(.caption).foregroundStyle(.secondary)
                        }
                        let locals = p.objDict("local")
                        ForEach(locals.keys.sorted(), id: \.self) { k in
                            let l = locals[k] ?? [:]
                            if !l.strings("allow").isEmpty {
                                Text("\(k): allow \(l.strings("allow").joined(separator: ", "))")
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                    Divider()
                }
            }
            Card("MCP servers") {
                let mcp = access.objs("mcp")
                if mcp.isEmpty { Text("None configured.").foregroundStyle(.secondary) }
                ForEach(Array(mcp.enumerated()), id: \.offset) { pair in
                    let m = pair.element
                    VStack(alignment: .leading, spacing: 2) {
                        HStack(spacing: 6) {
                            Text(m.str("name")).font(.callout.weight(.medium))
                            Badge(text: m.str("kind"), color: .secondary)
                            if m.bool("denied") { Badge(text: "denied", color: .red) }
                            if (m["running"] as? Bool) == true { Badge(text: "running", color: .blue) }
                        }
                        Text(m.str("target")).font(.caption.monospaced()).foregroundStyle(.secondary).lineLimit(2)
                        if !m.strings("secret_env").isEmpty {
                            Text("secret env (names): " + m.strings("secret_env").joined(separator: ", "))
                                .font(.caption).foregroundStyle(.orange)
                        }
                    }
                    Divider()
                }
            }
            Card("Claude Desktop") {
                let d = access.obj("desktop")
                let prefs = d.obj("prefs")
                if let ext = prefs["chromeExtension"] as? JSON {
                    KV("Browser paired", "yes — " + ext.str("pairedDeviceName"))
                } else {
                    KV("Browser paired", "no")
                }
                KV("Files folder", d.str("files_path").ifEmpty("not set"))
                let hosts = d.objs("native_hosts")
                KV("Native messaging hosts", hosts.isEmpty ? "none" : hosts.map {
                    "\($0.str("browser")): \($0.str("name")) → \($0.str("binary")) (\($0.strings("extensions").count) ext)"
                }.joined(separator: "\n"))
                KV("Device ids in .claude.json", "machine: \(d.bool("machine_id_in_claude_json")), user: \(d.bool("user_id_in_claude_json"))")
            }
            Card("Listening ports") {
                let ln = access.objs("listening")
                if ln.isEmpty { Text("None.").foregroundStyle(.secondary) }
                ForEach(Array(ln.enumerated()), id: \.offset) { pair in
                    let l = pair.element
                    KV(l.str("scope"), "pid \(l.int("pid"))" + (l.has("port") ? " port \(l.int("port"))" : " " + l.str("path")))
                }
            }
            Card("Sensitive files held open") {
                let so = access.objs("sensitive_open")
                if so.isEmpty { Text("None.").foregroundStyle(.secondary) }
                ForEach(Array(so.enumerated()), id: \.offset) { pair in
                    KV("pid \(pair.element.int("pid"))", pair.element.str("path"))
                }
            }
            Card("Environment exposure (names only)") {
                let env = (access["env_exposure"] as? [String: Any]) ?? [:]
                if env.isEmpty { Text("None.").foregroundStyle(.secondary) }
                ForEach(env.keys.sorted(), id: \.self) { k in
                    let names = ((env[k] as? [Any]) ?? []).map { "\($0)" }
                    KV("pid \(k)", names.isEmpty ? "none" : names.joined(separator: ", "))
                }
            }
            Card("Persistence") {
                let per = access.objs("persistence")
                if per.isEmpty { Text("None found.").foregroundStyle(.secondary) }
                ForEach(Array(per.enumerated()), id: \.offset) { pair in
                    KV(pair.element.str("kind"), pair.element.str("path"))
                }
            }
            Card("Disk usage") {
                let disk = access.objs("disk")
                if disk.isEmpty { Text("Not measured yet.").foregroundStyle(.secondary) }
                ForEach(Array(disk.enumerated()), id: \.offset) { pair in
                    let d = pair.element
                    Text("\(d.str("label")) — \(String(format: "%.1f", d.num("mb") ?? 0)) MB").font(.callout.weight(.medium))
                    Text(d.str("path")).font(.caption).foregroundStyle(.secondary)
                    ForEach(Array(d.objs("top").enumerated()), id: \.offset) { tp in
                        HStack {
                            Text(tp.element.str("path")).font(.caption.monospaced()).foregroundStyle(.secondary)
                            Spacer()
                            Text("\(String(format: "%.1f", tp.element.num("mb") ?? 0)) MB").font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    Divider()
                }
            }
        }
    }
}

struct ResourcesView: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        let snap = model.inspect.obj("snap")
        let procs = snap.objs("procs")
        let roles = Dictionary(grouping: procs, by: { $0.str("role") })
        let orphans = model.manage.objs("orphans")
        let scope = model.manage["scope"]
        VStack(alignment: .leading, spacing: 16) {
            if scope == nil || scope is NSNull {
                Card("Resource caps") {
                    Text("CPU / memory caps and whole-tree freeze need Linux cgroups. Not available on macOS; use pause, resume, renice or end per process below.")
                        .font(.callout).foregroundStyle(.secondary)
                }
            }
            if !orphans.isEmpty {
                Card("Leftover MCP servers") {
                    ForEach(Array(orphans.enumerated()), id: \.offset) { pair in
                        HStack {
                            Text(verbatim: "pid \(pair.element.int("pid"))").font(.callout.monospaced())
                            Text(pair.element.str("cmd")).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                            Spacer()
                        }
                    }
                    ActionButton(title: "End all leftovers", destructive: true, confirmText: "End all leftovers") {
                        _ = await model.manageAction(["a": "orphans_term"])
                    }
                }
            }
            if procs.isEmpty {
                Card { Text("Claude is not running.").foregroundStyle(.secondary) }
            }
            ForEach(roles.keys.sorted(), id: \.self) { role in
                let items = roles[role] ?? []
                Card("\(role) (\(items.count))") {
                    ForEach(Array(items.enumerated()), id: \.offset) { pair in
                        ProcRow(p: pair.element)
                        Divider()
                    }
                }
            }
        }
    }
}

struct ProcRow: View {
    @EnvironmentObject var model: AppModel
    let p: JSON

    var body: some View {
        let pid = p.int("pid")
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 8) {
                Text(verbatim: "pid \(pid)").font(.callout.monospaced()).frame(width: 90, alignment: .leading)
                Text(String(format: "%.1f%%", p.num("cpu") ?? 0)).font(.caption.monospacedDigit()).frame(width: 60, alignment: .trailing)
                Text(String(format: "%.0f MB", p.num("pss_mb") ?? 0)).font(.caption.monospacedDigit()).frame(width: 80, alignment: .trailing)
                Text("\(p.int("threads")) thr").font(.caption).foregroundStyle(.secondary).frame(width: 60, alignment: .trailing)
                Text(fmtAge(p.num("age_s"))).font(.caption).foregroundStyle(.secondary).frame(width: 50, alignment: .trailing)
                Spacer()
                ActionButton(title: "Pause") { _ = await model.manageAction(["a": "proc", "pid": pid, "action": "stop"]) }
                ActionButton(title: "Resume") { _ = await model.manageAction(["a": "proc", "pid": pid, "action": "cont"]) }
                ActionButton(title: "Nice", confirmText: "Lower priority (nice 10)") {
                    _ = await model.manageAction(["a": "proc", "pid": pid, "action": "nice", "nice": 10])
                }
                ActionButton(title: "End", destructive: true, confirmText: "End process \(pid)") {
                    _ = await model.manageAction(["a": "proc", "pid": pid, "action": "term"])
                }
            }
            Text(p.str("cmd")).font(.caption.monospaced()).foregroundStyle(.secondary).lineLimit(1)
            if !p.str("cwd").isEmpty {
                Text("cwd: \(p.str("cwd"))").font(.caption2).foregroundStyle(.secondary)
            }
            if !p.str("why").isEmpty {
                Text(p.str("why")).font(.caption2).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 2)
    }
}
