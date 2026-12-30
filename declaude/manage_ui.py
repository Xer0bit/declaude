"""Management pages: Sessions, Permissions, Brain & caches, and the process / process-group controls."""
import json, shlex, sys, traceback
from .ui_common import Adw, Gdk, GLib, Gtk, api, esc, ago, fmt_bytes, fmt_dur, icon_btn, lbl, pill, short, text_btn
from .help_text import gloss

TIER_PILL = {"cache": ("cache", "info"), "logs": ("logs", "warn"), "privacy": ("privacy", "high"), "history": ("history", "ok")}


class ManageUI:
    """Mixin for the main window. Expects: self.toast, self.pages, self.data, self.changed(), self.clear(), self.post()."""

    mg = None
    force_mg = False

    # ------------------------------------------------------------------ shared helpers
    def confirm(self, heading, body, label, on_yes, destructive=True):
        d = Adw.AlertDialog(heading=heading, body=body)
        d.add_response("cancel", "Cancel"); d.add_response("go", label)
        d.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE if destructive else Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("cancel")
        d.connect("response", lambda dlg, r: on_yes() if r == "go" else None)
        d.present(self)

    def mdo(self, body, ok_msg=None, after=None):
        def done(res):
            self.toast.add_toast(Adw.Toast(title=res.get("note") or ok_msg or "Done"))
            self.force_mg = True; self.wake.set()                 # refresh right away instead of waiting out the poll sleep
            if after:
                after(res)
        self.post("/api/manage", body, done)

    def copy(self, text, what="Copied"):
        try:
            self.get_clipboard().set(text)
        except Exception:
            pass
        self.toast.add_toast(Adw.Toast(title=what))

    def view_text(self, title, text):
        d = Adw.Dialog(title=title, content_width=720, content_height=560)
        tv = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD, monospace=True,
                          left_margin=16, right_margin=16, top_margin=14, bottom_margin=14)
        tv.get_buffer().set_text(text)
        sw = Gtk.ScrolledWindow(); sw.set_child(tv)
        tb = Adw.ToolbarView(); tb.add_top_bar(Adw.HeaderBar()); tb.set_content(sw)
        d.set_child(tb); d.present(self)

    def update_manage(self, mg):
        self.mg = mg
        fns = [self.update_sessions, self.update_permissions, self.update_brain, self.update_scope_controls]
        fns += [getattr(self, n) for n in ("update_recs", "update_usage", "update_instructions", "update_extensions", "update_ownership") if hasattr(self, n)]
        import os, time as _t
        prof = os.environ.get("DC_PROFILE")
        for fn in fns:
            try:
                t0 = _t.perf_counter()
                fn(mg)
                if prof:
                    print(f"[profile] {fn.__name__:<24} {(_t.perf_counter() - t0) * 1000:7.1f} ms", file=sys.stderr, flush=True)
            except Exception:
                print(f"[declaude] {fn.__name__} failed:\n{traceback.format_exc()}", file=sys.stderr, flush=True)

    # ------------------------------------------------------------------ SESSIONS
    def update_sessions(self, mg):
        S = mg["sessions"]
        procs = {p["pid"]: p for p in (self.data["snap"]["procs"] if self.data else [])}
        key = ([(a["pid"], a["session_id"], procs.get(a["pid"], {}).get("state"), a["transcript_kb"] // 200, int((a["last_active"] or 0) // 60)) for a in S["active"]],
               [(r["session_id"], r["kb"] // 50) for r in S["recent"]], [(p["dir"], p["bytes"] // 5_000_000) for p in S["projects"]], S["totals"])
        if not self.changed("sessions", key):
            return
        b = self.pages["sessions"]; self.clear(b)
        b.append(lbl("Live agent sessions and the history they leave behind. Pause, end or resume them, and decide what stays on disk. Claude itself has no screen for this.", "sub", wrap=True))
        g = Adw.PreferencesGroup(title="ACTIVE SESSIONS", description="Pausing freezes the agent without losing anything. Ending stops it; the transcript stays and can be resumed.")
        for a in S["active"]:
            st = procs.get(a["pid"], {}).get("state")
            paused = st == "T"
            sub = f"{a.get('branch') or 'no branch'} · up {fmt_dur(a['age_s'])} · last activity {ago(a['last_active'])} · transcript {a['transcript_kb']/1024:.1f} MB · {a['children']} child processes · {a['pss_mb']:.0f} MB"
            title = short(a["cwd"])
            r = Adw.ActionRow(title=esc(title), subtitle=esc((a["first_prompt"][:90] + "\n" if a.get("first_prompt") else "") + sub), subtitle_lines=3)
            r.add_suffix(pill("paused" if paused else "running", "warn" if paused else "run"))
            if a["session_id"]:
                r.add_suffix(icon_btn("edit-copy-symbolic", "Copy the command that resumes this session",
                                      lambda a=a: self.copy(f"cd {shlex.quote(a['cwd'])} && claude --resume {a['session_id']}", "Resume command copied")))
            r.add_suffix(icon_btn("media-playback-start-symbolic" if paused else "media-playback-pause-symbolic", "Resume" if paused else "Pause this session",
                                  lambda a=a, paused=paused: self.mdo({"a": "proc", "pid": a["pid"], "action": "cont" if paused else "stop"}, "Session resumed" if paused else "Session paused")))
            r.add_suffix(icon_btn("process-stop-symbolic", "End this session", lambda a=a: self.confirm(
                f"End the session in {short(a['cwd'])}?", "The agent stops and its tool processes exit. Its transcript stays on disk, so you can resume it later with the copied command.", "End session",
                lambda: self.mdo({"a": "proc", "pid": a["pid"], "action": "term"}, "Session ended")), css="destructive-action"))
            g.add(r)
        if not S["active"]:
            g.add(Adw.ActionRow(title="No active sessions", subtitle="Start one in Claude Desktop or a terminal."))
        b.append(g)

        ret = Adw.PreferencesGroup(title="RETENTION", description=f"{S['totals']['sessions']} transcripts across {S['totals']['projects']} projects take {fmt_bytes(S['totals']['bytes'])}. Everything removed goes to the Trash first.")
        combo = Adw.ComboRow(title="Move transcripts older than", model=Gtk.StringList.new(["30 days", "60 days", "90 days", "180 days"]))
        combo.set_selected(2)
        combo.add_suffix(text_btn("Review…", lambda c=combo: self.review_retention([30, 60, 90, 180][c.get_selected()])))
        ret.add(combo); b.append(ret)

        pg = Adw.PreferencesGroup(title="WHERE THE HISTORY LIVES", description="Largest projects by transcript size.")
        for p in S["projects"][:10]:
            r = Adw.ActionRow(title=esc(short(p["cwd"]) if p.get("cwd") else p["dir"]), subtitle=f"{p['sessions']} sessions · last used {ago(p['newest'])}")
            r.add_suffix(lbl(fmt_bytes(p["bytes"]), "mono")); pg.add(r)
        b.append(pg)

        hg = Adw.PreferencesGroup(title="RECENT SESSIONS", description="Newest transcripts across all projects.")
        for rcd in S["recent"][:25]:
            r = Adw.ActionRow(title=esc(rcd["first_prompt"] or "(no prompt recorded)"), title_lines=2,
                              subtitle=esc(f"{short(rcd['cwd']) if rcd.get('cwd') else '?'} · {rcd.get('branch') or ''} · {rcd['kb']/1024:.1f} MB · {ago(rcd['mtime'])}"))
            if rcd.get("cwd"):
                r.add_suffix(icon_btn("edit-copy-symbolic", "Copy resume command", lambda rcd=rcd: self.copy(f"cd {shlex.quote(rcd['cwd'])} && claude --resume {rcd['session_id']}", "Resume command copied")))
            r.add_suffix(icon_btn("user-trash-symbolic", "Move this transcript to the Trash", lambda rcd=rcd: self.confirm(
                "Move this transcript to the Trash?", f"{rcd['first_prompt'][:100] or rcd['session_id']}\n\nYou can restore it from the Trash.", "Move to Trash",
                lambda: self.mdo({"a": "trash_transcript", "path": rcd["path"]}, "Moved to the Trash"))))
            hg.add(r)
        b.append(hg)

    def review_retention(self, days):
        def got(res):
            if not res["files"]:
                self.toast.add_toast(Adw.Toast(title=f"Nothing older than {days} days")); return
            self.confirm(f"Move {res['files']} transcripts to the Trash?", f"They are older than {days} days and take {fmt_bytes(res['bytes'])}. Projects with a live session are skipped. You can restore them from the Trash.",
                         "Move to Trash", lambda: self.mdo({"a": "trash_old", "days": days, "dry_run": False}, "Old transcripts moved to the Trash"))
        self.post("/api/manage", {"a": "trash_old", "days": days, "dry_run": True}, got)

    # ------------------------------------------------------------------ PERMISSIONS
    def update_permissions(self, mg):
        D, S = mg["desktop"], mg["settings"]
        mcp = sorted({m["name"] for m in (self.data["access"]["mcp"] if self.data and self.data.get("access") else [])})
        key = (D, {k: v for k, v in S.items() if k != "backups"}, S["backups"][:1], mg["project_rules"], mg["pending"], mcp, mg["running"], self.advanced)
        if not self.changed("perms", key):
            return
        b = self.pages["permissions"]; self.clear(b)
        b.append(lbl("What Claude may do without asking you. Claude Code rules apply at once and every edit can be undone. Claude Desktop's own settings wait for a restart, because the app rewrites that file while it runs.", "sub", wrap=True))
        tg = Adw.PreferencesGroup()
        sw = Adw.SwitchRow(title="Show advanced settings", subtitle="Individual rules, per-server switches, per-project approvals and folder lists. Most people never need these."); sw.set_active(self.advanced)
        sw.connect("notify::active", lambda r, _: r.get_active() != self.advanced and self.set_advanced(r.get_active())); tg.add(sw); b.append(tg)
        pend = mg["pending"]
        if pend["prefs"] or pend["clear"]:
            pg = Adw.PreferencesGroup(title="WAITING FOR THE NEXT RESTART")
            r = Adw.ActionRow(title=f"{len(pend['prefs'])} setting change(s) and {len(pend['clear'])} cache clear(s) queued", subtitle="Applied when you restart Claude from DeClaude, after it has fully closed.")
            r.add_suffix(text_btn("Discard", lambda: self.mdo({"a": "pending_cancel"}, "Queued changes discarded"))); pg.add(r); b.append(pg)

        # ---- Claude Desktop internal
        g = Adw.PreferencesGroup(title="CLAUDE DESKTOP: INTERNAL PERMISSIONS", description="Stored in Claude Desktop's own config. " + ("Claude is running, so changes are queued." if mg["running"] else "Claude is closed, so changes apply now."))
        r = Adw.ActionRow(title="Agents can skip approval prompts", subtitle="Your account has opted in to letting agents skip approval prompts." if D["bypass_opted_in"] else "Not opted in.", subtitle_lines=3)
        r.add_suffix(pill("opted in" if D["bypass_opted_in"] else "off", "high" if D["bypass_opted_in"] else "ok"))
        if D["bypass_opted_in"]:
            r.add_suffix(text_btn("Revoke", lambda: self.confirm("Revoke bypass-permissions opt-in?", "Agents started from Claude Desktop will no longer be able to skip approval prompts. You can opt in again in Claude.", "Revoke",
                                                                  lambda: self.mdo({"a": "pref", "op": {"revoke_bypass": True}}), destructive=False), "suggested-action"))
        r.add_suffix(gloss("bypass")); g.add(r)
        if D["browser_paired"]:
            r = Adw.ActionRow(title="Browser extension pairing", subtitle=esc(f"Paired with '{D['browser_paired']}'. Claude can act in that browser."), subtitle_lines=2)
            r.add_suffix(pill("paired", "high")); r.add_suffix(text_btn("Unpair", lambda: self.confirm("Unpair the browser?", "Claude will lose its link to your browser extension.", "Unpair",
                                                                                                         lambda: self.mdo({"a": "pref", "op": {"unpair_browser": True}}))))
            g.add(r)
        for k, v in D["bools"].items():
            sw = Adw.SwitchRow(title=esc({"coworkBrowserToolsEnabled": "Cowork browser tools", "coworkWebSearchEnabled": "Cowork web search", "coworkScheduledTasksEnabled": "Cowork scheduled tasks",
                                          "ccdScheduledTasksEnabled": "Claude Code scheduled tasks"}.get(k, k)), subtitle=esc(v["why"]), subtitle_lines=2)
            sw.set_active(bool(v["value"]))
            sw.connect("notify::active", lambda row, _, k=k, cur=bool(v["value"]): row.get_active() != cur and self.mdo({"a": "pref", "op": {"set": k, "value": row.get_active()}}))
            g.add(sw)
        if D.get("remote_device"):
            g.add(Adw.ActionRow(title="Remote-control device", subtitle=esc(f"Registered as '{D['remote_device']}'. Folders below control what remote sessions may reach.")))
        lg_ = Adw.PreferencesGroup(title="CLAUDE DESKTOP: ORIGINS AND FOLDERS", description="Websites the preview browser may use and folders remote sessions may reach.")
        for k, items in D["lists"].items():
            ex = Adw.ExpanderRow(title=esc({"launchPreviewAllowedOrigins": "Preview browser: allowed origins", "launchPreviewLocalNetworkAccessOrigins": "Preview browser: may reach your local network",
                                            "remoteControlExcludedFolders": "Remote control: excluded folders", "remoteControlPinnedFolders": "Remote control: pinned folders"}.get(k, k)), subtitle=f"{len(items)} entr{'y' if len(items) == 1 else 'ies'}")
            for it in items:
                row = Adw.ActionRow(title=esc(short(it)))
                row.add_suffix(icon_btn("list-remove-symbolic", "Remove", lambda k=k, it=it: self.mdo({"a": "pref", "op": {"list_remove": k, "item": it}})))
                ex.add_row(row)
            lg_.add(ex)
        b.append(g)

        # ---- Claude Code rules
        cg = Adw.PreferencesGroup(title="CLAUDE CODE: PERMISSION RULES", description=f"Global rules in {short(S['path'])}. Applied immediately; new sessions are guaranteed to pick them up.")
        mode = Adw.ComboRow(title="Default permission mode", subtitle="How agents ask before acting. Bypass mode is deliberately not offered here.", model=Gtk.StringList.new(["default (ask)", "acceptEdits", "plan"]))
        modes = ["default", "acceptEdits", "plan"]; mode.set_selected(modes.index(S["defaultMode"]) if S["defaultMode"] in modes else 0)
        mode.add_suffix(gloss("mode")); mode.connect("notify::selected", lambda r, _: modes[r.get_selected()] != S["defaultMode"] and self.mdo({"a": "settings", "op": {"op": "default_mode", "mode": modes[r.get_selected()]}}))
        cg.add(mode)
        for title, sub, flag, val in (("Block bypass-permissions mode", "Even if Claude Desktop offers it, agents can never skip approval prompts.", "bypass_disabled", S["bypass_disabled"]),
                                      ("Disable all hooks", "Stops every auto-run shell command (PreToolUse, PostToolUse, Stop, ...).", "hooks_disabled", S["hooks_disabled"])):
            sw = Adw.SwitchRow(title=title, subtitle=sub); sw.set_active(bool(val))
            sw.connect("notify::active", lambda row, _, flag=flag, cur=bool(val): row.get_active() != cur and self.mdo({"a": "settings", "op": {"op": flag, "value": row.get_active()}}))
            cg.add(sw)
        b.append(cg)

        pr = Adw.PreferencesGroup(title="ONE-CLICK PROTECTION", description="Deny rules agents cannot override from inside a session.")
        for name, p in S["presets"].items():
            sw = Adw.SwitchRow(title=esc(p["title"]), subtitle=esc(p["desc"] + f"  ({len(p['rules'])} rules)"), subtitle_lines=2); sw.set_active(bool(p["applied"]))
            sw.connect("notify::active", lambda row, _, name=name, cur=bool(p["applied"]): row.get_active() != cur and self.mdo({"a": "settings", "op": {"op": "preset" if row.get_active() else "unpreset", "name": name}}))
            pr.add(sw)
        b.append(pr)

        rg = Adw.PreferencesGroup(title="RULES IN FORCE")
        for lst in ("deny", "allow", "ask"):
            ex = Adw.ExpanderRow(title=f"{lst.capitalize()} rules", subtitle=f"{len(S[lst])} rule{'' if len(S[lst]) == 1 else 's'}")
            for rule in S[lst]:
                row = Adw.ActionRow(title=esc(rule)); row.add_suffix(icon_btn("list-remove-symbolic", "Remove rule", lambda lst=lst, rule=rule: self.mdo({"a": "settings", "op": {"op": "remove_rule", "list": lst, "rule": rule}})))
                ex.add_row(row)
            add = Adw.EntryRow(title=f"Add a {lst} rule, for example Bash(curl:*)"); add.set_show_apply_button(True)
            add.connect("apply", lambda e, lst=lst: (e.get_text().strip() and self.mdo({"a": "settings", "op": {"op": "add_rule", "list": lst, "rule": e.get_text().strip()}}, "Rule added")))
            ex.add_row(add); rg.add(ex)
        undo = Adw.ActionRow(title="Undo the last change", subtitle=esc("Restores " + short(S["backups"][0]) if S["backups"] else "No backup yet"))
        undo.add_suffix(text_btn("Undo", lambda: self.mdo({"a": "settings_undo"}, "Previous settings restored")))
        undo.set_sensitive(bool(S["backups"])); rg.add(undo); adv = [lg_, rg]

        if mcp:
            mg_ = Adw.PreferencesGroup(title="MCP SERVERS", description="Turn a server off and Claude Code refuses to start or use it.")
            for n in mcp:
                denied = n in S["denied_mcp"]
                sw = Adw.SwitchRow(title=esc(n), subtitle="Blocked" if denied else "Allowed"); sw.set_active(not denied)
                sw.connect("notify::active", lambda row, _, n=n, cur=not denied: row.get_active() != cur and self.mdo({"a": "settings", "op": {"op": "deny_mcp", "name": n, "value": not row.get_active()}}))
                mg_.add(sw)
            adv.append(mg_)
        for pr_ in mg["project_rules"]:
            ex = Adw.ExpanderRow(title=esc(f"{short(pr_['cwd'])}/.claude/{pr_['file']}"), subtitle=f"{len(pr_['allow'])} pre-approved tools")
            for rule in pr_["allow"]:
                row = Adw.ActionRow(title=esc(rule))
                row.add_suffix(icon_btn("list-remove-symbolic", "Revoke", lambda pr_=pr_, rule=rule: self.mdo({"a": "settings", "cwd": pr_["cwd"], "op": {"op": "remove_rule", "list": "allow", "rule": rule}})))
                ex.add_row(row)
            if pr_ is mg["project_rules"][0]:
                pgp = Adw.PreferencesGroup(title="PRE-APPROVED IN PROJECTS", description="Tools agents may use without asking, per project. Revoke any of them."); adv.append(pgp)
            pgp.add(ex)
        if self.advanced:
            for grp in adv: b.append(grp)

    # ------------------------------------------------------------------ BRAIN & CACHES
    def update_brain(self, mg):
        mem, caches, pend = mg["memory"], mg["caches"], mg["pending"]
        key = ([(m["path"], m["bytes"]) for m in mem], [(c["id"], c["bytes"] // 1_000_000, c["blocked_now"]) for c in caches], pend["clear"])
        if not self.changed("brain", key):
            return
        b = self.pages["brain"]; self.clear(b)
        b.append(lbl("What Claude remembers and keeps. Memory files steer every session. Caches and logs are the app's own leftovers. Anything irreplaceable goes to the Trash, never straight to deletion.", "sub", wrap=True))
        g = Adw.PreferencesGroup(title="MEMORY", description=f"{len(mem)} files that agents read at the start of sessions.")
        by = {}
        for m in mem: by.setdefault(m["kind"], []).append(m)
        for kind in ("global instructions", "project instructions", "auto memory"):
            items = by.get(kind, [])
            if not items: continue
            ex = Adw.ExpanderRow(title=kind.capitalize(), subtitle=f"{len(items)} file{'' if len(items) == 1 else 's'} · {fmt_bytes(sum(i['bytes'] for i in items))}")
            for m in items[:60]:
                name = m["path"].rsplit("/", 1)[-1]
                r = Adw.ActionRow(title=esc(name if kind != "project instructions" else short(m["project"] or m["path"])), subtitle=esc(m["preview"] or "(empty)"), subtitle_lines=2)
                r.add_suffix(lbl(fmt_bytes(m["bytes"]), "mono"))
                r.add_suffix(icon_btn("document-open-symbolic", "Read it", lambda m=m: self.post("/api/manage", {"a": "memory_read", "path": m["path"]}, lambda res, m=m: self.view_text(m["path"].rsplit("/", 1)[-1], res["text"]))))
                r.add_suffix(icon_btn("user-trash-symbolic", "Move to the Trash", lambda m=m: self.confirm("Move this memory file to the Trash?", f"{m['path']}\n\nAgents will no longer see it. You can restore it from the Trash.", "Move to Trash",
                                                                                                          lambda: self.mdo({"a": "memory_trash", "path": m["path"]}, "Moved to the Trash"))))
                ex.add_row(r)
            g.add(ex)
        b.append(g)
        cg = Adw.PreferencesGroup(title="CACHES, LOGS AND HISTORY", description="Claude Desktop's files can only be cleared while it is closed: if it is running, the clear is queued for the next restart from DeClaude.")
        for c in caches:
            kind, css = TIER_PILL.get(c["tier"], (c["tier"], "info"))
            queued = c["id"] in pend["clear"]
            r = Adw.ActionRow(title=esc(c["label"]), subtitle=esc(c["why"] + "\n" + ", ".join(c["paths"][:2])), subtitle_lines=3)
            r.add_suffix(pill("queued" if queued else kind, "run" if queued else css)); r.add_suffix(lbl(fmt_bytes(c["bytes"]), "mono"))
            when = "Clear on next restart" if c["blocked_now"] else ("Move to Trash" if c["recoverable"] else "Clear")
            btn = text_btn(when, lambda c=c: self.confirm(f"{'Queue clearing' if c['blocked_now'] else 'Clear'} {c['label'].lower()}?",
                                                         f"{fmt_bytes(c['bytes'])}. {c['why']}" + ("\n\nClaude Desktop is running, so this happens the next time you restart it from DeClaude." if c["blocked_now"] else "") +
                                                         ("\n\nRecoverable from the Trash." if c["recoverable"] else ""), "Queue" if c["blocked_now"] else "Clear",
                                                         lambda: self.mdo({"a": "cache_clear", "id": c["id"]}), destructive=not c["blocked_now"]))
            btn.set_sensitive(c["bytes"] > 0 and not queued); r.add_suffix(btn); cg.add(r)
        b.append(cg)

    # ------------------------------------------------------------------ PROCESS + PROCESS-GROUP CONTROLS (Resources page)
    def make_procbar(self, tv):
        bar = Gtk.Box(spacing=8, margin_bottom=2)
        self.sel_lbl = lbl("Select a process to act on it", "sub"); self.sel_lbl.set_hexpand(True); bar.append(self.sel_lbl)
        self.sel_btns = []
        for label, css, act in (("Pause", None, "stop"), ("Resume", None, "cont"), ("Lower priority", None, "nice"), ("End", "destructive-action", "term"), ("Force end", "destructive-action", "kill")):
            bt = text_btn(label, lambda act=act: self.proc_do(act), css); bt.set_sensitive(False); bar.append(bt); self.sel_btns.append(bt)
        tv.get_selection().connect("changed", self.on_proc_sel)
        self.tv = tv
        return bar

    def on_proc_sel(self, sel):
        model, it = sel.get_selected()
        self.sel_pid = model[it][0] if it else None
        role = model[it][1] if it else ""
        self.sel_lbl.set_label(f"pid {self.sel_pid} · {role}" if it else "Select a process to act on it")
        for bt in self.sel_btns: bt.set_sensitive(bool(it))

    def proc_do(self, act):
        pid = getattr(self, "sel_pid", None)
        if not pid: return
        proc = next((p for p in self.data["snap"]["procs"] if p["pid"] == pid), None)
        if not proc: return
        body = {"a": "proc", "pid": pid, "action": act, "nice": 15}
        if act in ("term", "kill"):
            heavy = proc["role"] in ("desktop main", "claude code")
            self.confirm(f"{'Force end' if act == 'kill' else 'End'} pid {pid} ({proc['role']})?",
                         ("This is a core process: ending it closes " + ("Claude Desktop and every session in it." if proc["role"] == "desktop main" else "that agent session.") if heavy else "Child processes it started may also exit.") +
                         ("\n\nForce end cannot be caught and may lose unsaved work." if act == "kill" else ""), "Force end" if act == "kill" else "End", lambda: self.mdo(body, "Done"))
        else:
            self.mdo(body, {"stop": "Paused", "cont": "Resumed", "nice": "Priority lowered"}[act])

    def update_scope_controls(self, mg):
        sc, orphans = mg["scope"], mg["orphans"]
        key = (sc and {k: v for k, v in sc.items() if k not in ("memory_current", "pids")}, [o["pid"] for o in orphans], bool(sc))
        if not self.changed("scope", key) or not hasattr(self, "ctl_box"):
            return
        self.clear(self.ctl_box)
        g = Adw.PreferencesGroup(title="EVERYTHING CLAUDE RUNS", description="Limits and controls for all of Claude at once." if sc else "Claude is not running.")
        if sc:
            hold = Adw.ActionRow(title="Using right now", subtitle=f"{sc['memory_current']/1e9:.1f} GB of memory (including cache) across {sc['pids']} programs")
            g.add(hold)
            fz = Adw.SwitchRow(title="Freeze everything", subtitle="Stops every Claude process instantly with nothing lost. Switch off to continue exactly where it was.")
            fz.add_suffix(gloss("freeze")); fz.set_active(bool(sc["frozen"]))
            fz.connect("notify::active", lambda r, _: r.get_active() != bool(sc["frozen"]) and self.mdo({"a": "scope", "action": "freeze" if r.get_active() else "thaw"}, "Frozen" if r.get_active() else "Resumed"))
            g.add(fz)
            mem = Adw.ComboRow(title="Memory ceiling", subtitle="Past this, Claude is slowed and made to give memory back. Nothing is killed.", model=Gtk.StringList.new(["No ceiling", "4 GB", "6 GB", "8 GB", "12 GB"]))
            mem.add_suffix(gloss("memcap")); vals = [None, 4, 6, 8, 12]; cur = sc.get("memory_high"); mem.set_selected(vals.index(round(cur / 2**30)) if cur and round(cur / 2**30) in vals else 0)
            mem.connect("notify::selected", lambda r, _: self.mdo({"a": "scope", "action": "memory_high", "value": (vals[r.get_selected()] or 0) * 2**30}, "Memory ceiling updated"))
            g.add(mem)
            cpu = Adw.ComboRow(title="CPU ceiling", subtitle="Total CPU all of Claude may use (100% = one core). Needs administrator rights.", model=Gtk.StringList.new(["No ceiling", "100%", "200%", "400%", "800%"]))
            cpu.add_suffix(gloss("cpucap")); cv = [None, 100, 200, 400, 800]; cc = sc.get("cpu_percent"); cpu.set_selected(cv.index(cc) if cc in cv else 0)
            cpu.connect("notify::selected", lambda r, _: self.mdo({"a": "scope", "action": "cpu_max", "value": cv[r.get_selected()] or 0}, "CPU ceiling updated"))
            g.add(cpu)
        orow = Adw.ActionRow(title="Leftover tool servers", subtitle=(f"{len(orphans)} tool server{'s' if len(orphans) != 1 else ''} whose session is gone: " + ", ".join(str(o['pid']) for o in orphans[:6])) if orphans else "None. Every MCP server still belongs to a live session.")
        if orphans:
            orow.add_suffix(text_btn("End them", lambda: self.confirm(f"End {len(orphans)} leftover MCP servers?", "Their session no longer exists, so nothing is using them.", "End them", lambda: self.mdo({"a": "orphans_term"}, "Leftovers ended"))))
        g.add(orow)
        self.ctl_box.append(g)
