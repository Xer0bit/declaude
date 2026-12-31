import AppKit
import SwiftUI

struct SessionsView: View {
    @EnvironmentObject var model: AppModel
    @State private var days = 30

    var body: some View {
        let sessions = model.manage.obj("sessions")
        let active = sessions.objs("active")
        let recent = sessions.objs("recent")
        let totals = sessions.obj("totals")
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 12) {
                StatCard(title: "Live sessions", value: "\(active.count)")
                StatCard(title: "Transcripts", value: "\(totals.int("sessions"))", sub: fmtBytes(totals.num("bytes") ?? 0))
                StatCard(title: "Projects", value: "\(totals.int("projects"))")
            }
            .fixedSize(horizontal: false, vertical: true)
            Card("Live sessions") {
                if active.isEmpty { Text("No live agent sessions.").foregroundStyle(.secondary) }
                ForEach(Array(active.enumerated()), id: \.offset) { pair in
                    let s = pair.element
                    let pid = s.int("pid")
                    VStack(alignment: .leading, spacing: 4) {
                        HStack(spacing: 8) {
                            Text(s.str("first_prompt").ifEmpty("(untitled session)")).font(.callout.weight(.medium)).lineLimit(1)
                            Spacer()
                            Badge(text: "pid \(pid)", color: .secondary)
                        }
                        Text("\(s.str("cwd")) · \(s.str("branch")) · \(s.str("origin"))")
                            .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                        HStack(spacing: 6) {
                            ActionButton(title: "Pause") { _ = await model.manageAction(["a": "proc", "pid": pid, "action": "stop"]) }
                            ActionButton(title: "Resume") { _ = await model.manageAction(["a": "proc", "pid": pid, "action": "cont"]) }
                            ActionButton(title: "End", destructive: true, confirmText: "End session pid \(pid)") {
                                _ = await model.manageAction(["a": "proc", "pid": pid, "action": "term"])
                            }
                            ActionButton(title: "Copy resume command") {
                                let cmd = "claude --resume \(s.str("session_id"))"
                                NSPasteboard.general.clearContents()
                                NSPasteboard.general.setString(cmd, forType: .string)
                                model.message = "Copied: \(cmd)"
                            }
                        }
                    }
                    Divider()
                }
            }
            Card("Transcript history") {
                HStack(spacing: 8) {
                    Stepper("Older than \(days) days", value: $days, in: 1...365)
                    Spacer()
                    ActionButton(title: "Preview deletion") {
                        let r = await model.manageAction(["a": "trash_old", "days": days, "dry_run": true])
                        if r.has("error") { return }
                        model.message = "Would trash \(r.int("files")) files (\(fmtBytes(r.num("bytes") ?? 0)))."
                    }
                    ActionButton(title: "Trash old transcripts", destructive: true, confirmText: "Move transcripts older than \(days) days to Trash") {
                        let r = await model.manageAction(["a": "trash_old", "days": days, "dry_run": false])
                        if r.has("error") { return }
                        model.message = "Trashed \(r.int("files")) files (\(fmtBytes(r.num("bytes") ?? 0)))."
                    }
                }
                if recent.isEmpty { Text("No transcripts.").foregroundStyle(.secondary) }
                ForEach(Array(recent.enumerated()), id: \.offset) { pair in
                    let t = pair.element
                    HStack(alignment: .top, spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(t.str("first_prompt").ifEmpty("(no prompt)")).font(.callout).lineLimit(1)
                            Text("\(t.str("cwd")) · \(t.int("kb")) KB · \(fmtClock(t.num("mtime") ?? 0))")
                                .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                        }
                        Spacer()
                        ActionButton(title: "Trash", destructive: true, confirmText: "Move this transcript to Trash") {
                            _ = await model.manageAction(["a": "trash_transcript", "path": t.str("path")])
                        }
                    }
                    Divider()
                }
            }
        }
    }
}

struct BrainView: View {
    @EnvironmentObject var model: AppModel
    @State private var sheet: TextSheetItem?

    var body: some View {
        let memory = model.manage.objs("memory")
        let caches = model.manage.objs("caches")
        let pending = model.manage.obj("pending")
        VStack(alignment: .leading, spacing: 16) {
            Card("Memory files") {
                if memory.isEmpty { Text("No memory files.").foregroundStyle(.secondary) }
                ForEach(Array(memory.enumerated()), id: \.offset) { pair in
                    let m = pair.element
                    HStack(alignment: .top, spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("\(m.str("kind")) · \(m.str("path"))").font(.callout.monospaced()).lineLimit(1)
                            Text(m.str("preview")).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                        }
                        Spacer()
                        ActionButton(title: "Read") {
                            let r = await model.manageAction(["a": "memory_read", "path": m.str("path")])
                            if let e = r["error"] as? String {
                                model.error = e
                                return
                            }
                            sheet = TextSheetItem(title: m.str("path"), text: r.str("text"), editable: false)
                        }
                        ActionButton(title: "Trash", destructive: true, confirmText: "Move memory file to Trash") {
                            _ = await model.manageAction(["a": "memory_trash", "path": m.str("path")])
                        }
                    }
                    Divider()
                }
            }
            Card("Caches, logs and history") {
                if caches.isEmpty { Text("Nothing found.").foregroundStyle(.secondary) }
                ForEach(Array(caches.enumerated()), id: \.offset) { pair in
                    let c = pair.element
                    HStack(alignment: .top, spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 6) {
                                Text(c.str("label")).font(.callout.weight(.medium))
                                Badge(text: c.str("tier"), color: c.bool("recoverable") ? .orange : .secondary)
                                if c.bool("blocked_now") { Badge(text: "needs Claude closed", color: .orange) }
                            }
                            Text("\(fmtBytes(c.num("bytes") ?? 0)) · \(c.strings("paths").joined(separator: ", "))")
                                .font(.caption.monospaced()).foregroundStyle(.secondary).lineLimit(2)
                            Text(c.str("why")).font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        ActionButton(title: "Clear", destructive: true, confirmText: "Clear \(c.str("label"))") {
                            _ = await model.manageAction(["a": "cache_clear", "id": c.str("id"), "dry_run": false])
                        }
                    }
                    Divider()
                }
            }
            Card("Pending (applied at next guarded restart)") {
                let clear = pending.strings("clear")
                let prefs = pending.arr("prefs")
                if clear.isEmpty && prefs.isEmpty { Text("Nothing queued.").foregroundStyle(.secondary) }
                ForEach(Array(clear.enumerated()), id: \.offset) { pair in KV("clear cache", pair.element) }
                ForEach(Array(prefs.enumerated()), id: \.offset) { pair in KV("preference change", "\(pair.element)") }
                if !clear.isEmpty || !prefs.isEmpty {
                    ActionButton(title: "Cancel all queued changes", destructive: true) {
                        _ = await model.manageAction(["a": "pending_cancel"])
                    }
                }
            }
        }
        .sheet(item: $sheet) { TextSheet(item: $0) }
    }
}

struct PermissionsView: View {
    @EnvironmentObject var model: AppModel
    @State private var newRule = ""
    @State private var newMcp = ""

    var body: some View {
        let settings = model.manage.obj("settings")
        let presetDict = settings.objDict("presets")
        let desktop = model.manage.obj("desktop")
        let rules = model.manage.objs("project_rules")
        VStack(alignment: .leading, spacing: 16) {
            Card("Claude Code permissions") {
                KV("File", settings.str("path"))
                HStack(spacing: 8) {
                    Text("Default mode:").font(.callout)
                    Badge(text: settings.str("defaultMode"), color: .blue)
                    Spacer()
                    ForEach(["default", "acceptEdits", "plan"], id: \.self) { m in
                        ActionButton(title: "Use \(m)") {
                            _ = await model.manageAction(["a": "settings", "op": ["op": "default_mode", "mode": m]])
                        }
                    }
                }
                HStack(spacing: 8) {
                    ActionButton(title: settings.bool("bypass_disabled") ? "Allow bypass mode" : "Block bypass mode") {
                        _ = await model.manageAction(["a": "settings", "op": ["op": "bypass_disabled", "value": !settings.bool("bypass_disabled")]])
                    }
                    ActionButton(title: settings.bool("hooks_disabled") ? "Enable hooks" : "Disable all hooks") {
                        _ = await model.manageAction(["a": "settings", "op": ["op": "hooks_disabled", "value": !settings.bool("hooks_disabled")]])
                    }
                }
            }
            Card("Deny presets") {
                ForEach(presetDict.keys.sorted(), id: \.self) { key in
                    let p = presetDict[key] ?? [:]
                    HStack(alignment: .top, spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 6) {
                                Text(p.str("title")).font(.callout.weight(.medium))
                                if p.bool("applied") { Badge(text: "applied", color: .green) }
                            }
                            Text(p.str("desc")).font(.caption).foregroundStyle(.secondary)
                            Text(p.strings("rules").joined(separator: ", ")).font(.caption2.monospaced()).foregroundStyle(.secondary).lineLimit(2)
                        }
                        Spacer()
                        ActionButton(title: p.bool("applied") ? "Remove" : "Apply", destructive: p.bool("applied")) {
                            _ = await model.manageAction(["a": "settings", "op": ["op": p.bool("applied") ? "unpreset" : "preset", "name": key]])
                        }
                    }
                    Divider()
                }
            }
            Card("Rules") {
                ForEach(Array(["allow", "deny", "ask"].enumerated()), id: \.offset) { pair in
                    let listName = pair.element
                    let items = settings.strings(listName)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(listName.uppercased()).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                        if items.isEmpty { Text("none").font(.caption).foregroundStyle(.secondary) }
                        ForEach(Array(items.enumerated()), id: \.offset) { it in
                            HStack {
                                Text(it.element).font(.caption.monospaced())
                                Spacer()
                                ActionButton(title: "Remove") {
                                    _ = await model.manageAction(["a": "settings", "op": ["op": "remove_rule", "list": listName, "rule": it.element]])
                                }
                            }
                        }
                    }
                }
                Divider()
                HStack(spacing: 8) {
                    TextField("e.g. Bash(curl:*)", text: $newRule).textFieldStyle(.roundedBorder).frame(width: 280)
                    ForEach(["allow", "deny", "ask"], id: \.self) { listName in
                        ActionButton(title: "Add to \(listName)") {
                            _ = await model.manageAction(["a": "settings", "op": ["op": "add_rule", "list": listName, "rule": newRule]])
                        }
                    }
                }
            }
            Card("Denied MCP servers") {
                let denied = settings.strings("denied_mcp")
                if denied.isEmpty { Text("none").font(.caption).foregroundStyle(.secondary) }
                ForEach(Array(denied.enumerated()), id: \.offset) { pair in
                    HStack {
                        Text(pair.element).font(.callout.monospaced())
                        Spacer()
                        ActionButton(title: "Remove") {
                            _ = await model.manageAction(["a": "settings", "op": ["op": "deny_mcp", "name": pair.element, "value": false]])
                        }
                    }
                }
                HStack(spacing: 8) {
                    TextField("server name", text: $newMcp).textFieldStyle(.roundedBorder).frame(width: 200)
                    ActionButton(title: "Deny MCP server") {
                        _ = await model.manageAction(["a": "settings", "op": ["op": "deny_mcp", "name": newMcp, "value": true]])
                    }
                }
            }
            Card("Backups") {
                let backups = settings.strings("backups")
                if backups.isEmpty { Text("No backups yet.").foregroundStyle(.secondary) }
                ForEach(Array(backups.enumerated()), id: \.offset) { pair in
                    Text(pair.element).font(.caption.monospaced()).foregroundStyle(.secondary)
                }
                ActionButton(title: "Undo last change (restore latest backup)", destructive: true, confirmText: "Restore the latest backup of the settings file") {
                    _ = await model.manageAction(["a": "settings_undo"])
                }
            }
            Card("Project rule files") {
                if rules.isEmpty { Text("No project rule files for active sessions.").foregroundStyle(.secondary) }
                ForEach(Array(rules.enumerated()), id: \.offset) { pair in
                    VStack(alignment: .leading, spacing: 2) {
                        Text("\(pair.element.str("cwd"))/.claude/\(pair.element.str("file"))").font(.caption.monospaced()).lineLimit(1)
                        Text(pair.element.strings("allow").joined(separator: ", ")).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            Card("Claude Desktop preferences") {
                KV("File", desktop.str("path"))
                let bools = desktop.objDict("bools")
                ForEach(bools.keys.sorted(), id: \.self) { key in
                    let b = bools[key] ?? [:]
                    HStack(alignment: .top, spacing: 8) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(key).font(.callout.monospaced())
                            Text(b.str("why")).font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Badge(text: b.bool("value") ? "on" : "off", color: b.bool("value") ? .orange : .secondary)
                        ActionButton(title: b.bool("value") ? "Turn off" : "Turn on") {
                            _ = await model.manageAction(["a": "pref", "op": ["set": key, "value": !b.bool("value")]])
                        }
                    }
                }
                if desktop.bool("bypass_opted_in") {
                    HStack {
                        Text("Bypass-permissions opt-in is active for \(desktop.int("bypass_accounts")) account(s)").font(.callout)
                        Spacer()
                        ActionButton(title: "Revoke opt-in", destructive: true, confirmText: "Revoke bypass-permissions opt-in") {
                            _ = await model.manageAction(["a": "pref", "op": ["revoke_bypass": true]])
                        }
                    }
                }
                if !desktop.str("browser_paired").isEmpty {
                    HStack {
                        Text("Browser paired: \(desktop.str("browser_paired"))").font(.callout)
                        Spacer()
                        ActionButton(title: "Unpair browser", destructive: true, confirmText: "Unpair the browser") {
                            _ = await model.manageAction(["a": "pref", "op": ["unpair_browser": true]])
                        }
                    }
                }
                let lists = desktop.obj("lists")
                ForEach(lists.keys.sorted(), id: \.self) { key in
                    let items = lists.strings(key)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(key).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                        ForEach(Array(items.enumerated()), id: \.offset) { it in
                            HStack {
                                Text(it.element).font(.caption.monospaced()).lineLimit(1)
                                Spacer()
                                ActionButton(title: "Remove") {
                                    _ = await model.manageAction(["a": "pref", "op": ["list_remove": key, "item": it.element]])
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

struct ProtectionView: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        let policy = model.state.obj("policy")
        let sb = policy.obj("sandbox")
        let hide = sb.obj("hide")
        let fw = model.inspect.obj("firewall")
        let guardSt = model.inspect.obj("guard")
        VStack(alignment: .leading, spacing: 16) {
            Card("Proxy rules") {
                let groups = policy.objs("groups")
                let blocked = groups.filter { $0.str("action") == "block" }.count
                KV("Unmatched hosts", policy.str("default") == "allow" ? "allowed (learn mode)" : "blocked (strict)")
                KV("Capabilities", "\(groups.count) groups, \(blocked) blocking")
                KV("Proxy", "127.0.0.1:8899 — Claude is launched with --proxy-server")
                Text("Edit rules on the Network page.").font(.caption).foregroundStyle(.secondary)
            }
            Card("Sandbox: hide secret folders from Claude") {
                Text("Applied only with `declaude run --sandbox` (sandbox-exec deny read, hidden dirs are unreadable rather than empty). That mode also has to disable Chromium's own sandbox because the two cannot nest; the default guarded launch is proxy-only with Chromium's sandbox on.")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                ForEach(hide.keys.sorted(), id: \.self) { dir in
                    HStack(spacing: 8) {
                        Image(systemName: hide.bool(dir) ? "checkmark.shield.fill" : "shield")
                            .foregroundStyle(hide.bool(dir) ? .green : .secondary)
                        Text("~/" + dir).font(.callout.monospaced())
                        Spacer()
                        ActionButton(title: hide.bool(dir) ? "Stop hiding" : "Hide") {
                            _ = await model.perform("/api/sandbox", ["key": "hide", "value": !hide.bool(dir), "dir": dir])
                        }
                    }
                }
                Divider()
                GuardRow(label: "~/.ssh is hidden", ok: hide.bool(".ssh"), note: hide.bool(".ssh") ? "" : "off by default: hiding it breaks git over SSH")
                KV("Fake machine ID", "opt-in: declaude run --fake-id (re-signed copy + IOKit hook; one keychain prompt per Claude version)")
                KV("Fake hostname", "opt-in with the same flag (gethostname hook)")
            }
            Card("Kernel firewall") {
                if fw.bool("available") {
                    KV("Status", fw.bool("active") ? "active" : "inactive")
                } else {
                    Text("Not available on macOS. Without it, apps that ignore the proxy are not blocked at the kernel (needs an Apple Network Extension entitlement).")
                        .font(.callout).foregroundStyle(.secondary)
                }
            }
            Card("Restart Claude inside the guard") {
                let anyHidden = hide.values.contains { ($0 as? Bool) == true }
                Text("Ends the running Claude Desktop cleanly (its agent sessions can be resumed), applies queued changes and starts Claude again through the proxy" + (anyHidden ? " (proxy only; folder hiding is opt-in via declaude run --sandbox)." : "."))
                    .font(.callout).foregroundStyle(.secondary)
                ActionButton(title: "Restart Claude inside the guard", confirmText: "Restart Claude Desktop now") {
                    let r = await model.perform("/api/restart", ["confirm": true])
                    if r.bool("ok") {
                        model.message = "Restarted inside the guard. Ended \(r.arr("ended_sessions").count) running session(s)."
                    } else if !r.str("error").isEmpty {
                        model.error = r.str("error")
                    }
                }
                if guardSt.bool("running") {
                    GuardRow(label: "Currently proxied", ok: guardSt.bool("proxied"))
                    GuardRow(label: "Currently sandboxed", ok: guardSt.bool("sandboxed"))
                }
            }
        }
    }
}
