import AppKit
import SwiftUI

struct UsageView: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        let usage = model.manage.obj("usage")
        let plan = usage.obj("plan")
        let windows = usage.obj("windows")
        let daily = usage.objs("daily")
        let models = usage.objs("models")
        let projects = usage.objs("projects")
        let events = usage.objs("limit_events")
        VStack(alignment: .leading, spacing: 16) {
            Card("Plan") {
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(plan.str("tier").ifEmpty("Unknown plan")).font(.title3.weight(.semibold))
                        Text("since \(plan.str("since")) · extra usage: \(plan.bool("extra_usage") ? "on" : "off")")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    ActionButton(title: "Refresh") { _ = await model.gov("usage_refresh") }
                }
                Text(usage.str("scope_note")).font(.caption).foregroundStyle(.secondary)
            }
            HStack(spacing: 12) {
                ForEach(Array(["5h", "24h", "7d", "30d"].enumerated()), id: \.offset) { pair in
                    let w = windows.obj(pair.element)
                    StatCard(title: pair.element + " fresh tokens", value: fmtTok(w.num("fresh") ?? 0), sub: "\(w.int("messages")) messages")
                }
            }
            Card("Last 30 days") {
                let maxF = max(daily.compactMap { $0.num("fresh") }.max() ?? 1, 1)
                HStack(alignment: .bottom, spacing: 3) {
                    ForEach(Array(daily.enumerated()), id: \.offset) { pair in
                        let f = pair.element.num("fresh") ?? 0
                        RoundedRectangle(cornerRadius: 2)
                            .fill(pair.element.int("limit_hits") > 0 ? Color.red : Color.accentColor)
                            .frame(height: max(2, CGFloat(f / maxF) * 100))
                            .help("\(pair.element.str("day")): \(fmtTok(f)) fresh")
                    }
                }
                .frame(height: 100, alignment: .bottom)
                Text("Daily fresh tokens (red = a plan limit was hit).").font(.caption).foregroundStyle(.secondary)
            }
            Card("By model") {
                ForEach(Array(models.enumerated()), id: \.offset) { pair in
                    HStack {
                        Text(pair.element.str("model")).font(.callout.monospaced())
                        Spacer()
                        Text("\(pair.element.int("messages")) msgs · out \(fmtTok(pair.element.num("output") ?? 0)) · fresh \(fmtTok(pair.element.num("fresh") ?? 0))")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            Card("By project") {
                ForEach(Array(projects.enumerated()), id: \.offset) { pair in
                    HStack {
                        Text(pair.element.str("cwd")).font(.callout.monospaced()).lineLimit(1)
                        Spacer()
                        Text("\(pair.element.int("messages")) msgs · fresh \(fmtTok(pair.element.num("fresh") ?? 0))")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            Card("Plan limits hit") {
                if events.isEmpty { Text("None recorded.").foregroundStyle(.secondary) }
                ForEach(Array(events.enumerated()), id: \.offset) { pair in
                    HStack {
                        Badge(text: pair.element.str("type"), color: .orange)
                        Text("last attempt \(fmtClock(pair.element.num("last") ?? 0)) · resets \(fmtClock(pair.element.num("resets") ?? 0)) · \(pair.element.int("attempts")) attempt(s) · \(pair.element.str("status"))")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        }
    }
}

struct InstructionsView: View {
    @EnvironmentObject var model: AppModel
    @State private var sheet: TextSheetItem?

    var body: some View {
        let gov = model.manage.obj("gov")
        let ins = gov.obj("instructions")
        let blocks = ins.obj("blocks")
        let info = ins.objDict("blocks_info")
        let styles = gov.obj("styles")
        let styleList = styles.objs("list")
        let globalPath = ins.str("global_path")
        VStack(alignment: .leading, spacing: 16) {
            Card("Global instructions") {
                KV("File", globalPath)
                HStack(spacing: 8) {
                    ActionButton(title: "Edit CLAUDE.md") {
                        let r = await model.gov("instructions_read", ["path": globalPath])
                        if let e = r["error"] as? String { model.error = e; return }
                        sheet = TextSheetItem(title: globalPath, text: r.str("text"), editable: true) { text in
                            let res = await model.gov("instructions_write", ["path": globalPath, "text": text])
                            if let e = res["error"] as? String { model.error = e }
                        }
                    }
                    ActionButton(title: "Undo last write", destructive: true, confirmText: "Restore the previous CLAUDE.md") {
                        _ = await model.gov("instructions_undo", ["path": globalPath])
                    }
                }
                Divider()
                ForEach(info.keys.sorted(), id: \.self) { name in
                    let b = info[name] ?? [:]
                    HStack(alignment: .top, spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(b.str("title")).font(.callout.weight(.medium))
                            Text(b.str("text")).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                        }
                        Spacer()
                        Badge(text: blocks.bool(name) ? "included" : "omitted", color: blocks.bool(name) ? .green : .secondary)
                        ActionButton(title: blocks.bool(name) ? "Omit block" : "Include block") {
                            _ = await model.gov("block", ["path": globalPath, "name": name, "enabled": !blocks.bool(name)])
                        }
                    }
                }
                if !ins.str("custom").isEmpty {
                    Divider()
                    KV("Custom block", ins.str("custom"))
                }
            }
            Card("Project instructions") {
                let projects = ins.objs("projects")
                if projects.isEmpty { Text("No known projects.").foregroundStyle(.secondary) }
                ForEach(Array(projects.enumerated()), id: \.offset) { pair in
                    let p = pair.element
                    HStack(spacing: 8) {
                        Text(p.str("path")).font(.callout.monospaced()).lineLimit(1)
                        Spacer()
                        if !p.bool("exists") { Badge(text: "not present", color: .secondary) }
                        ActionButton(title: "Edit") {
                            let r = await model.gov("instructions_read", ["path": p.str("path")])
                            if let e = r["error"] as? String { model.error = e; return }
                            sheet = TextSheetItem(title: p.str("path"), text: r.str("text"), editable: true) { text in
                                let res = await model.gov("instructions_write", ["path": p.str("path"), "text": text])
                                if let e = res["error"] as? String { model.error = e }
                            }
                        }
                    }
                }
            }
            Card("Output styles") {
                let active = styles.str("active")
                KV("Active", active)
                ForEach(Array(styleList.enumerated()), id: \.offset) { pair in
                    let s = pair.element
                    HStack(alignment: .top, spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(s.str("name")).font(.callout.weight(.medium))
                            Text(s.str("description")).font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        if s.str("name") == active { Badge(text: "active", color: .green) }
                        ActionButton(title: "Activate") {
                            _ = await model.gov("style_active", ["name": s.str("name")])
                        }
                        ActionButton(title: "Delete", destructive: true, confirmText: "Delete this output style") {
                            _ = await model.gov("style_delete", ["file": s.str("file")])
                        }
                    }
                }
                HStack(spacing: 8) {
                    ActionButton(title: "Use default style") {
                        _ = await model.gov("style_active", ["name": "default"])
                    }
                    ForEach(styles.strings("builtin"), id: \.self) { name in
                        if name != "default" {
                            ActionButton(title: "Use \(name)") {
                                _ = await model.gov("style_active", ["name": name])
                            }
                        }
                    }
                }
                NewStyleForm { name, desc, body, keep in
                    let r = await model.gov("style_write", ["name": name, "description": desc, "body": body, "keep_coding": keep])
                    if let e = r["error"] as? String { model.error = e }
                }
            }
        }
        .sheet(item: $sheet) { TextSheet(item: $0) }
    }
}

struct NewStyleForm: View {
    @State private var name = ""
    @State private var desc = ""
    @State private var bodyText = ""
    @State private var keep = true
    let onSave: (String, String, String, Bool) async -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("New output style").font(.headline)
            TextField("Name", text: $name).textFieldStyle(.roundedBorder)
            TextField("Description", text: $desc).textFieldStyle(.roundedBorder)
            TextEditor(text: $bodyText).font(.system(.body, design: .monospaced)).frame(height: 110)
            HStack {
                Toggle("Keep coding instructions", isOn: $keep)
                Spacer()
                ActionButton(title: "Create style") {
                    await onSave(name, desc, bodyText, keep)
                }
            }
        }
        .padding(.top, 6)
    }
}

struct ExtensionsView: View {
    @EnvironmentObject var model: AppModel
    @State private var name = ""
    @State private var transport = "stdio"
    @State private var command = ""
    @State private var args = ""
    @State private var url = ""
    @State private var scope = "user"

    var body: some View {
        let gov = model.manage.obj("gov")
        let skills = gov.obj("skills")
        let pluginList = gov.objs("plugins")
        let mcp = model.inspect.obj("access").objs("mcp")
        VStack(alignment: .leading, spacing: 16) {
            Card("Skills") {
                let rows = skills.objs("skills")
                if rows.isEmpty { Text("No skills installed.").foregroundStyle(.secondary) }
                ForEach(Array(rows.enumerated()), id: \.offset) { pair in
                    let s = pair.element
                    VStack(alignment: .leading, spacing: 3) {
                        HStack(spacing: 6) {
                            Text(s.str("name")).font(.callout.weight(.medium))
                            Badge(text: s.str("state"), color: s.str("state") == "on" ? .green : .orange)
                            Spacer()
                        }
                        Text(s.str("description")).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                        HStack(spacing: 6) {
                            ForEach(["on", "name-only", "user-invocable-only", "off"], id: \.self) { st in
                                ActionButton(title: st) {
                                    _ = await model.gov("skill_set", ["name": s.str("name"), "state": st])
                                }
                            }
                        }
                    }
                    Divider()
                }
                if !skills.strings("parked").isEmpty {
                    KV("Parked", skills.strings("parked").joined(separator: ", "))
                }
            }
            Card("Plugins") {
                if pluginList.isEmpty { Text("No plugins installed.").foregroundStyle(.secondary) }
                ForEach(Array(pluginList.enumerated()), id: \.offset) { pair in
                    let p = pair.element
                    HStack(alignment: .top, spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("\(p.str("id")) \(p.str("version"))").font(.callout.monospaced())
                            Text("\(p.int("skills")) skills · \(p.int("commands")) commands · \(p.int("agents")) agents · \(p.int("hooks")) hooks · \(p.int("mcp")) MCP")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Badge(text: p.bool("enabled") ? "enabled" : "disabled", color: p.bool("enabled") ? .green : .secondary)
                        ActionButton(title: p.bool("enabled") ? "Disable" : "Enable") {
                            _ = await model.gov("plugin_set", ["id": p.str("id"), "enabled": !p.bool("enabled")])
                        }
                    }
                    Divider()
                }
            }
            Card("MCP servers") {
                if mcp.isEmpty { Text("None configured.").foregroundStyle(.secondary) }
                ForEach(Array(mcp.enumerated()), id: \.offset) { pair in
                    let m = pair.element
                    HStack(alignment: .top, spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 6) {
                                Text(m.str("name")).font(.callout.weight(.medium))
                                Badge(text: m.str("scope"), color: .secondary)
                                if m.bool("denied") { Badge(text: "denied", color: .red) }
                            }
                            Text(m.str("target")).font(.caption.monospaced()).foregroundStyle(.secondary).lineLimit(1)
                        }
                        Spacer()
                        ActionButton(title: "Remove", destructive: true, confirmText: "Remove MCP server \(m.str("name"))") {
                            let isUser = m.str("scope") == "all projects"
                            var b: [String: Any] = ["a": "gov", "op": "mcp_remove", "name": m.str("name"), "scope": isUser ? "user" : "project"]
                            if !isUser, m.has("cwd") { b["cwd"] = m.str("cwd") }
                            _ = await model.perform("/api/manage", b)
                        }
                    }
                    Divider()
                }
                Text("Add a server (runs Claude's own `claude mcp add`)").font(.caption).foregroundStyle(.secondary)
                HStack(spacing: 8) {
                    TextField("name", text: $name).textFieldStyle(.roundedBorder).frame(width: 140)
                    Picker("", selection: $transport) {
                        Text("stdio").tag("stdio")
                        Text("http").tag("http")
                        Text("sse").tag("sse")
                    }
                    .labelsHidden().frame(width: 90)
                    Picker("", selection: $scope) {
                        Text("user").tag("user")
                        Text("project").tag("project")
                    }
                    .labelsHidden().frame(width: 90)
                }
                if transport == "stdio" {
                    HStack(spacing: 8) {
                        TextField("command", text: $command).textFieldStyle(.roundedBorder)
                        TextField("args (space separated)", text: $args).textFieldStyle(.roundedBorder)
                    }
                } else {
                    TextField("https://host/mcp", text: $url).textFieldStyle(.roundedBorder)
                }
                ActionButton(title: "Add MCP server") {
                    var spec: [String: Any] = ["name": name, "transport": transport, "scope": scope]
                    if transport == "stdio" {
                        spec["command"] = command
                        spec["args"] = args.split(separator: " ").map { String($0) }
                    } else {
                        spec["url"] = url
                    }
                    _ = await model.gov("mcp_add", ["spec": spec])
                }
            }
        }
    }
}

struct OwnershipView: View {
    @EnvironmentObject var model: AppModel
    @State private var commitText = ""
    @State private var prText = ""
    @State private var days = "30"
    @State private var loaded = false

    var body: some View {
        let gov = model.manage.obj("gov")
        let attr = gov.obj("attribution")
        let audit = gov.objs("audit")
        let sw = gov.obj("switches")
        VStack(alignment: .leading, spacing: 16) {
            Card("Git attribution") {
                HStack(spacing: 8) {
                    Text("Mode:").font(.callout)
                    Badge(text: attr.str("mode"), color: attr.str("mode") == "removed" ? .green : (attr.str("mode") == "custom" ? .blue : .orange))
                    Spacer()
                    ActionButton(title: "Remove AI credit", destructive: true) {
                        _ = await model.gov("attribution", ["mode": "removed"])
                    }
                    ActionButton(title: "Restore default") {
                        _ = await model.gov("attribution", ["mode": "default"])
                    }
                }
                Text("Removed sets attribution to empty commit/PR text and no session link; Claude Code stops adding Co-Authored-By and Generated-with lines.")
                    .font(.caption).foregroundStyle(.secondary)
                HStack(spacing: 8) {
                    TextField("commit trailer", text: $commitText).textFieldStyle(.roundedBorder)
                    TextField("PR text", text: $prText).textFieldStyle(.roundedBorder)
                    ActionButton(title: "Save custom") {
                        _ = await model.gov("attribution", ["mode": "custom", "commit": commitText, "pr": prText])
                    }
                }
                .onAppear {
                    if !loaded {
                        commitText = attr.str("commit")
                        prText = attr.str("pr")
                        loaded = true
                    }
                }
                let overrides = attr.objs("project_overrides")
                if !overrides.isEmpty {
                    Divider()
                    Text("Projects whose own settings override the global attribution:").font(.caption).foregroundStyle(.orange)
                    ForEach(Array(overrides.enumerated()), id: \.offset) { pair in
                        KV("\(pair.element.str("cwd"))/\(pair.element.str("file"))", pair.element.has("attribution") ? pair.element.str("attribution") : "none")
                    }
                }
            }
            Card("Commit history audit (last 500 per repo)") {
                if audit.isEmpty { Text("No repositories found.").foregroundStyle(.secondary) }
                ForEach(Array(audit.enumerated()), id: \.offset) { pair in
                    let r = pair.element
                    HStack(alignment: .top, spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(r.str("repo")).font(.callout.monospaced()).lineLimit(1)
                            Text("\(r.int("commits")) commits · \(r.int("coauthor")) with Co-Authored-By · \(r.int("generated")) generated-with · \(r.int("authored")) authored")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Badge(text: r.bool("hook") ? "hook on" : "no hook", color: r.bool("hook") ? .green : .secondary)
                        ActionButton(title: r.bool("hook") ? "Remove hook" : "Install hook", destructive: r.bool("hook"), confirmText: r.bool("hook") ? "Remove commit-msg hook" : "Install commit-msg hook") {
                            _ = await model.gov(r.bool("hook") ? "hook_remove" : "hook_install", ["repo": r.str("repo")])
                        }
                    }
                    Divider()
                }
                ActionButton(title: "Install guard in all repos") {
                    _ = await model.gov("hook_all", ["enable": true])
                }
                Text("Existing history is never rewritten. Command to strip a repo yourself:").font(.caption).foregroundStyle(.secondary)
                HStack {
                    Text(gov.str("rewrite_cmd")).font(.caption.monospaced()).textSelection(.enabled).lineLimit(3)
                    Spacer()
                    ActionButton(title: "Copy") {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(gov.str("rewrite_cmd"), forType: .string)
                        model.message = "Copied rewrite command"
                    }
                }
            }
            Card("Privacy switches") {
                let rows = sw.objs("switches")
                ForEach(Array(rows.enumerated()), id: \.offset) { pair in
                    let s = pair.element
                    HStack(alignment: .top, spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(s.str("title")).font(.callout.weight(.medium))
                            Text(s.str("desc")).font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Badge(text: s.bool("on") ? "on" : "off", color: s.bool("on") ? .green : .secondary)
                        ActionButton(title: s.bool("on") ? "Turn off" : "Turn on") {
                            _ = await model.gov("switch", ["id": s.str("id"), "on": !s.bool("on")])
                        }
                    }
                    Divider()
                }
                HStack(spacing: 8) {
                    Text("Transcript retention (days):").font(.callout)
                    TextField("30", text: $days).textFieldStyle(.roundedBorder).frame(width: 70)
                    ActionButton(title: "Save") {
                        if let d = Int(days) { _ = await model.gov("cleanup", ["days": d]) }
                    }
                    Spacer()
                }
                Text("Current: \(sw["cleanup_days"] == nil || sw["cleanup_days"] is NSNull ? "default" : String(sw.int("cleanup_days"))) days · \(sw.str("path"))")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}
