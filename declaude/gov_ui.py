"""Pages for governing Claude Code: Usage, Instructions, Extensions, Ownership."""
import shlex, sys, time, traceback
from .ui_common import Adw, Gdk, Gio, GLib, Graphene, Gtk, api, esc, ago, fmt_bytes, icon_btn, lbl, pill, short, text_btn, tile
from .usage import pretty_limit
from .help_text import gloss

TERMS = {"Consumer terms": "https://www.anthropic.com/legal/consumer-terms", "Commercial terms": "https://www.anthropic.com/legal/commercial-terms"}


def fmt_tok(n):
    n = n or 0
    return f"{n/1e9:.2f}B" if n >= 1e9 else f"{n/1e6:.1f}M" if n >= 1e6 else f"{n/1e3:.0f}K" if n >= 1e3 else str(n)


def fmt_clock(ts):
    return time.strftime("%b %d, %H:%M", time.localtime(ts))


class DayBars(Gtk.Widget):
    """Daily token bars drawn with GTK's snapshot API. A day you hit a plan limit is drawn in red."""
    def __init__(self):
        super().__init__(hexpand=True)
        self.days = []
        self.set_size_request(-1, 96)

    def set_days(self, d):
        self.days = d; self.queue_draw()

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        bg = Gdk.RGBA(); bg.red = bg.green = bg.blue = 1; bg.alpha = .035
        r = Graphene.Rect(); r.init(0, 0, w, h); snap.append_color(bg, r)
        if not self.days: return
        mx = max(1, max(d["fresh"] for d in self.days)); n = len(self.days); bw = w / n
        for i, d in enumerate(self.days):
            bh = max(2.0, d["fresh"] / mx * (h - 8))
            c = Gdk.RGBA()
            if d.get("limit_hits"): c.red, c.green, c.blue, c.alpha = .88, .36, .33, 1
            else: c.red, c.green, c.blue, c.alpha = .82, .78, .70, .62
            rr = Graphene.Rect(); rr.init(i * bw + 1, h - bh - 2, max(bw - 2, 1), bh); snap.append_color(c, rr)


class GovUI:
    """Mixin for the main window (after ManageUI)."""

    # ------------------------------------------------------------------ dialogs
    def edit_dialog(self, title, text, on_save, note=None, read_only=False):
        d = Adw.Dialog(title=title, content_width=760, content_height=600)
        tv = Gtk.TextView(editable=not read_only, wrap_mode=Gtk.WrapMode.WORD, monospace=True, left_margin=16, right_margin=16, top_margin=14, bottom_margin=14)
        tv.get_buffer().set_text(text or "")
        sw = Gtk.ScrolledWindow(vexpand=True); sw.set_child(tv)
        tb = Adw.ToolbarView(); hb = Adw.HeaderBar()
        if not read_only:
            save = text_btn("Save", lambda: (on_save(tv.get_buffer().get_text(tv.get_buffer().get_start_iter(), tv.get_buffer().get_end_iter(), False)), d.close()), "suggested-action")
            hb.pack_end(save)
        tb.add_top_bar(hb)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        if note: body.append(lbl(note, "sub", wrap=True))
        body.append(sw); tb.set_content(body); d.set_child(tb); d.present(self)

    def _tv(self, text="", h=110):
        tv = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD, monospace=True, left_margin=10, right_margin=10, top_margin=8, bottom_margin=8)
        tv.get_buffer().set_text(text)
        sw = Gtk.ScrolledWindow(min_content_height=h); sw.set_child(tv); sw.add_css_class("card")
        sw.get_text = lambda: tv.get_buffer().get_text(tv.get_buffer().get_start_iter(), tv.get_buffer().get_end_iter(), False)
        return sw

    def form_dialog(self, title, build, submit, label="Save", width=620, height=640):
        d = Adw.Dialog(title=title, content_width=width, content_height=height)
        tb = Adw.ToolbarView(); hb = Adw.HeaderBar(); fields = build()
        hb.pack_end(text_btn(label, lambda: (submit(fields), d.close()), "suggested-action")); tb.add_top_bar(hb)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=14, margin_bottom=18, margin_start=18, margin_end=18)
        for w in fields["_widgets"]: box.append(w)
        sc = Gtk.ScrolledWindow(vexpand=True); sc.set_child(box); tb.set_content(sc); d.set_child(tb); d.present(self)

    def open_url(self, url):
        try:
            Gio.AppInfo.launch_default_for_uri(url, None)
        except Exception:
            self.copy(url, "Link copied")

    def gdo(self, op, ok=None, **kw):
        self.mdo({"a": "gov", "op": op, **kw}, ok)

    # ------------------------------------------------------------------ USAGE
    def update_usage(self, mg):
        U = mg.get("usage")
        if not U: return
        key = {k: v for k, v in U.items() if k not in ("now",)}
        key["p"] = (U["progress"].get("indexing"), U["progress"].get("done") // 20)
        if not self.changed("usage", key): return
        b = self.pages["usage"]; self.clear(b)
        b.append(lbl("What you have used and which limits you hit, read from the records Claude Code keeps on this machine.", "sub", wrap=True))
        P = U["progress"]
        if P.get("indexing") and P.get("total"):
            ig = Adw.PreferencesGroup(); ig.add(Adw.ActionRow(title=f"Reading your transcripts: {P['done']} of {P['total']} files", subtitle="The first pass takes under a minute. After that only new lines are read."))
            b.append(ig)
        pl, act = U["plan"], U["limit_active"]
        g = Adw.PreferencesGroup(title="PLAN AND LIMITS")
        r = Adw.ActionRow(title="Plan", subtitle=esc(f"{pl.get('tier') or 'Unknown'}" + (f" · since {pl['since']}" if pl.get("since") else "") + (" · extra usage enabled" if pl.get("extra_usage") else "")))
        r.add_suffix(pill(pl.get("tier") or "unknown", "info")); g.add(r)
        if act:
            r = Adw.ActionRow(title=f"{pretty_limit(act['type'])} reached", subtitle=f"Resets {fmt_clock(act['resets'])}", subtitle_lines=2)
            r.add_suffix(pill("limited", "high")); g.add(r)
        else:
            last = U["limit_events"][0] if U["limit_events"] else None
            r = Adw.ActionRow(title="No limit recorded as active", subtitle=esc((f"Last hit: {pretty_limit(last['type'])}, {fmt_clock(last['first'])}" if last else "No limit hits recorded in the last 120 days")))
            r.add_suffix(pill("clear", "ok")); g.add(r)
        hits = U["limit_hits"]; tot7 = sum(v["7d"] for v in hits.values()); tot30 = sum(v["30d"] for v in hits.values())
        g.add(Adw.ActionRow(title="Limits hit", subtitle=f"{tot7} in the last 7 days · {tot30} in the last 30 days" + (f" · you work hardest around {U['busiest_hour']:02d}:00" if U.get("busiest_hour") is not None else "")))
        b.append(g)
        fb = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4, min_children_per_line=2, column_spacing=12, row_spacing=12, homogeneous=True)
        for k, name in (("5h", "Last 5 hours"), ("24h", "Last 24 hours"), ("7d", "Last 7 days"), ("30d", "Last 30 days")):
            w = U["windows"][k]
            fb.append(tile(name, fmt_tok(w["fresh"]), f"{w['messages']:,} messages · {fmt_tok(w['output'])} written"))
        b.append(fb)
        row = Gtk.Box(spacing=6); row.append(lbl("Numbers show new work. Re-reading earlier conversation is far cheaper, so it is counted separately: "
                                                  f"{fmt_tok(U['windows']['7d']['cache_read'])} re-reads in the last 7 days.", "sub", wrap=True)); row.append(gloss("tokens")); b.append(row)
        b.append(lbl("WORK PER DAY · LAST 30 DAYS · RED = YOU HIT A LIMIT", "section"))
        bars = DayBars(); bars.set_days(U["daily"]); b.append(bars)
        top = max(U["daily"], key=lambda d: d["fresh"])
        b.append(lbl(f"Busiest day: {top['day']}, {fmt_tok(top['fresh'])} tokens of new work across {top['messages']:,} messages.", "sub"))
        mg_ = Adw.PreferencesGroup(title="BY MODEL · 30 DAYS")
        tot = sum(m["fresh"] for m in U["models"]) or 1
        for m in U["models"]:
            r = Adw.ActionRow(title=esc(m["model"]), subtitle=f"{m['messages']:,} messages · {fmt_tok(m['output'])} written"); r.add_suffix(lbl(f"{m['fresh']/tot*100:.0f}%", "mono")); r.add_suffix(lbl(fmt_tok(m["fresh"]), "mono")); mg_.add(r)
        b.append(mg_)
        pg = Adw.PreferencesGroup(title="BY PROJECT · 7 DAYS", description="Where this week went.")
        tot = sum(p["fresh"] for p in U["projects"]) or 1
        for p in U["projects"]:
            r = Adw.ActionRow(title=esc(short(p["cwd"]) if p.get("cwd") else p["proj"]), subtitle=f"{p['messages']:,} messages"); r.add_suffix(lbl(f"{p['fresh']/tot*100:.0f}%", "mono")); r.add_suffix(lbl(fmt_tok(p["fresh"]), "mono")); pg.add(r)
        b.append(pg)
        lg = Adw.PreferencesGroup(title="LIMIT HISTORY", description="Each row is one limit. Retries while it was active are grouped into it.")
        for e in U["limit_events"][:10]:
            live = e["resets"] > U["now"]
            r = Adw.ActionRow(title=esc(pretty_limit(e["type"])), subtitle=esc(f"Hit {fmt_clock(e['first'])} · {e['attempts']} refused request{'' if e['attempts'] == 1 else 's'} · reset {fmt_clock(e['resets'])}"))
            r.add_suffix(pill("active" if live else "reset", "high" if live else "off")); lg.add(r)
        if not U["limit_events"]: lg.add(Adw.ActionRow(title="No limit hits recorded"))
        b.append(lg)
        ab = Adw.PreferencesGroup(title="WHAT THIS CAN AND CANNOT TELL YOU")
        ab.add(Adw.ActionRow(title="Covers", subtitle=esc(U["scope_note"]), subtitle_lines=0))
        ab.add(Adw.ActionRow(title="Does not cover", subtitle="Your current percent used. Claude keeps that on its servers and shows it in /usage. DeClaude will not invent it.", subtitle_lines=0))
        b.append(ab)

    # ------------------------------------------------------------------ INSTRUCTIONS
    def update_instructions(self, mg):
        G = mg.get("gov")
        if not G: return
        I, S = G["instructions"], G["styles"]
        if not self.changed("instr", (I, S, G["attribution"]["include_git_instructions"])): return
        b = self.pages["instructions"]; self.clear(b)
        b.append(lbl("Tell Claude Code how to behave on every project, change the system-prompt style it runs with, and keep it from adding things you did not ask for. Every save makes a backup, and you can undo it.", "sub", wrap=True))
        g = Adw.PreferencesGroup(title="GLOBAL INSTRUCTIONS", description=f"Claude Code reads {short(I['global_path'])} at the start of every session, in every project.")
        for name, info in I["blocks_info"].items():
            sw = Adw.SwitchRow(title=esc(info["title"]), subtitle=esc(info["text"].split("\n")[0]), subtitle_lines=3); sw.set_active(bool(I["blocks"].get(name)))
            sw.connect("notify::active", lambda row, _, name=name, cur=bool(I["blocks"].get(name)): row.get_active() != cur and self.gdo("block", "Instructions updated", path=I["global_path"], name=name, enabled=row.get_active()))
            g.add(sw)
        cr = Adw.ActionRow(title="Your own global instructions", subtitle=esc(I["custom"][:140] or "None yet. Add rules you want followed everywhere."), subtitle_lines=2)
        cr.add_suffix(text_btn("Edit…", lambda: self.edit_dialog("Your global instructions", I["custom"], lambda t: self.gdo("block", "Saved", path=I["global_path"], name="custom", enabled=bool(t.strip()), text=t),
                                                                note="Plain text or Markdown. Written to a clearly marked section; everything else in the file is left alone.")))
        g.add(cr)
        fr = Adw.ActionRow(title="The whole file", subtitle="Edit CLAUDE.md directly, including anything you wrote by hand.")
        fr.add_suffix(text_btn("Open editor…", lambda: self.edit_dialog("~/.claude/CLAUDE.md", I["global_text"], lambda t: self.gdo("instructions_write", "Saved", path=I["global_path"], text=t))))
        fr.add_suffix(text_btn("Undo last save", lambda: self.gdo("instructions_undo", "Restored the previous version", path=I["global_path"])))
        g.add(fr); b.append(g)
        pg = Adw.PreferencesGroup(title="PROJECT INSTRUCTIONS", description="Instructions that apply only inside one project.")
        for p in I["projects"][:40]:
            r = Adw.ActionRow(title=esc(short(p["project"])), subtitle="CLAUDE.md exists" if p["exists"] else "No CLAUDE.md yet")
            r.add_suffix(text_btn("Edit…" if p["exists"] else "Create…", lambda p=p: self.post("/api/manage", {"a": "gov", "op": "instructions_read", "path": p["path"]}, lambda res, p=p: self.edit_dialog(f"{short(p['project'])}/CLAUDE.md", res.get("text", ""),
                                                                                                                                                           lambda t: self.gdo("instructions_write", "Saved", path=p["path"], text=t)))))
            pg.add(r)
        b.append(pg)
        sg = Adw.PreferencesGroup(title="SYSTEM PROMPT STYLE", description="An output style is a saved layer of instructions that changes Claude's role, tone and format. It takes effect on the next message.")
        names = ["default"] + [x for x in S["builtin"] if x != "default"] + [x["name"] for x in S["list"]]
        cb = Adw.ComboRow(title="Active style", model=Gtk.StringList.new(names)); cb.add_suffix(gloss("style")); cb.set_selected(names.index(S["active"]) if S["active"] in names else 0)
        cb.connect("notify::selected", lambda r, _: names[r.get_selected()] != S["active"] and self.gdo("style_active", "Style changed", name=names[r.get_selected()])); sg.add(cb)
        for st in S["list"]:
            r = Adw.ActionRow(title=esc(st["name"]), subtitle=esc(st["description"] or st["body"][:90]), subtitle_lines=2)
            if st["keep_coding"]: r.add_suffix(pill("keeps coding rules", "info"))
            r.add_suffix(icon_btn("document-edit-symbolic", "Edit", lambda st=st: self.style_form(st)))
            r.add_suffix(icon_btn("user-trash-symbolic", "Move to the Trash", lambda st=st: self.confirm(f"Move “{st['name']}” to the Trash?", "You can restore it from the Trash.", "Move to Trash", lambda: self.gdo("style_delete", "Style removed", file=st["file"]))))
            sg.add(r)
        nr = Adw.ActionRow(title="New style", subtitle="Start from a template that tells Claude you are the author and owner.")
        nr.add_suffix(text_btn("Create…", lambda: self.style_form(None))); sg.add(nr); b.append(sg)
        gi = Adw.PreferencesGroup(title="GIT BEHAVIOUR")
        sw = Adw.SwitchRow(title="Do not teach Claude how to write commits and PRs", subtitle="Removes the built-in commit and PR instructions from its context, so it is never told to add attribution."); sw.set_active(not G["attribution"]["include_git_instructions"])
        sw.connect("notify::active", lambda row, _, cur=not G["attribution"]["include_git_instructions"]: row.get_active() != cur and self.gdo("switch", "Updated", id="gitinstr", on=row.get_active())); gi.add(sw); b.append(gi)

    def style_form(self, st):
        def build():
            n = Adw.EntryRow(title="Name"); n.set_text(st["name"] if st else "Owner's voice")
            d = Adw.EntryRow(title="One-line description"); d.set_text(st["description"] if st else "Treat the user as the author and owner; never credit an AI")
            k = Adw.SwitchRow(title="Keep Claude Code's software-engineering instructions", subtitle="Leave on if Claude should still code the same way."); k.set_active(st["keep_coding"] if st else True)
            grp = Adw.PreferencesGroup(); [grp.add(x) for x in (n, d, k)]
            body = self._tv(st["body"] if st else "You are working for the sole author and owner of this code.\n\nNever credit Claude or Anthropic in commits, pull requests, comments or documents.\nBe direct and concise. Ask before taking irreversible actions.", 220)
            return {"n": n, "d": d, "k": k, "body": body, "_widgets": [grp, lbl("INSTRUCTIONS", "section"), body]}
        self.form_dialog("Output style", build, lambda f: self.gdo("style_write", "Style saved", name=f["n"].get_text(), description=f["d"].get_text(), body=f["body"].get_text(), keep_coding=f["k"].get_active()))

    # ------------------------------------------------------------------ EXTENSIONS
    def update_extensions(self, mg):
        G = mg.get("gov")
        if not G: return
        mcp = self.data["access"]["mcp"] if self.data and self.data.get("access") else []
        if not self.changed("ext", (G["skills"], G["plugins"], [(m["name"], m["scope"], m["kind"], m["running"]) for m in mcp])): return
        b = self.pages["extensions"]; self.clear(b)
        b.append(lbl("Skills, plugins and MCP servers decide what Claude can do. Switch them off without deleting them, or add your own. Changes apply to new sessions.", "sub", wrap=True))
        S = G["skills"]
        sg = Adw.PreferencesGroup(title="SKILLS", description="Off hides a skill from Claude and from the / menu. Its files stay exactly where they are.")
        states = ["on", "name-only", "user-invocable-only", "off"]; shown = ["On", "Name only", "You can call it, Claude cannot", "Off"]
        for sk in S["skills"]:
            cb = Adw.ComboRow(title=esc(sk["name"]), subtitle=esc(sk["description"][:130]), subtitle_lines=2, model=Gtk.StringList.new(shown)); cb.set_selected(states.index(sk["state"]) if sk["state"] in states else 0)
            cb.connect("notify::selected", lambda r, _, sk=sk: states[r.get_selected()] != sk["state"] and self.gdo("skill_set", "Skill updated", name=sk["name"], state=states[r.get_selected()])); sg.add(cb)
        if not S["skills"]: sg.add(Adw.ActionRow(title="No personal skills"))
        if S["parked"]: sg.add(Adw.ActionRow(title=f"{len(S['parked'])} skills parked in skills-unused-backup", subtitle="Move a folder back into ~/.claude/skills to use it again."))
        sw = Adw.SwitchRow(title="Block shell commands inside skills", subtitle="Skills and custom commands cannot run inline shell."); sw.set_active(bool(S["shell_exec_disabled"]))
        sw.connect("notify::active", lambda row, _, cur=bool(S["shell_exec_disabled"]): row.get_active() != cur and self.gdo("switch", "Updated", id="skillshell", on=row.get_active())); sg.add(sw); b.append(sg)
        pg = Adw.PreferencesGroup(title="PLUGINS", description="A plugin can bundle skills, commands, agents, hooks and MCP servers. Hooks and MCP servers run code on your machine.")
        for p in G["plugins"]:
            on = p["enabled"] is not False
            sw = Adw.SwitchRow(title=esc(p["id"].split("@")[0]), subtitle=esc(f"{p['id'].split('@')[-1]} · v{p['version']}"), subtitle_lines=2); sw.set_active(on)
            for one, many, n in (("skill", "skills", p["skills"]), ("agent", "agents", p["agents"]), ("command", "commands", p["commands"]), ("hooks", "hooks", p["hooks"]), ("MCP server", "MCP servers", p["mcp"])):
                if n: sw.add_suffix(pill(("hooks" if one == "hooks" else f"{n} {one if n == 1 else many}"), "warn" if one in ("hooks", "MCP server") else "info"))
            sw.connect("notify::active", lambda row, _, p=p, cur=on: row.get_active() != cur and self.gdo("plugin_set", "Plugin updated", id=p["id"], enabled=row.get_active())); pg.add(sw)
        if not G["plugins"]: pg.add(Adw.ActionRow(title="No plugins installed"))
        b.append(pg)
        mg_ = Adw.PreferencesGroup(title="MCP SERVERS", description="Added and removed with Claude's own `claude mcp` command, never by editing its config while sessions are running.")
        for m in mcp:
            r = Adw.ActionRow(title=esc(m["name"]), subtitle=esc(f"{m['kind']} · {m['scope']} · {m['target'][:80]}"), subtitle_lines=2)
            if m["running"]: r.add_suffix(pill("running", "run"))
            if m["kind"] != "stdio": r.add_suffix(pill("remote", "info"))
            scope = "user" if m["scope"] == "all projects" else "local"
            r.add_suffix(icon_btn("user-trash-symbolic", "Remove this server", lambda m=m, scope=scope: self.confirm(f"Remove MCP server “{m['name']}”?", f"It is removed from Claude Code's {'user' if scope == 'user' else 'project'} configuration. Running sessions keep it until they restart.", "Remove",
                                                                                                                    lambda: self.gdo("mcp_remove", "Server removed", name=m["name"], scope=scope, cwd=m.get("cwd")))))
            mg_.add(r)
        ar = Adw.ActionRow(title="Add an MCP server", subtitle="A local server is a program that runs with your full permissions. Only add ones you trust.")
        ar.add_suffix(gloss("mcp")); ar.add_suffix(text_btn("Add…", self.mcp_form, "suggested-action")); mg_.add(ar); b.append(mg_)

    def mcp_form(self):
        def build():
            n = Adw.EntryRow(title="Name (letters, digits, . _ -)")
            tr = Adw.ComboRow(title="Type", model=Gtk.StringList.new(["Local program (stdio)", "Remote (http)", "Remote (sse)"]))
            cmd = Adw.EntryRow(title="Command, for example npx"); args = Adw.EntryRow(title="Arguments, separated by spaces")
            url = Adw.EntryRow(title="URL, for remote servers")
            grp = Adw.PreferencesGroup(); [grp.add(x) for x in (n, tr, cmd, args, url)]
            env = self._tv("", 80); hdr = self._tv("", 70)
            return {"n": n, "tr": tr, "cmd": cmd, "args": args, "url": url, "env": env, "hdr": hdr,
                    "_widgets": [grp, lbl("ENVIRONMENT, one KEY=value per line (stored in Claude's config)", "section"), env, lbl("HEADERS, one Name: value per line", "section"), hdr]}
        def submit(f):
            kind = ["stdio", "http", "sse"][f["tr"].get_selected()]
            def kv(text, sep):
                out = {}
                for line in text.splitlines():
                    if sep in line: k, v = line.split(sep, 1); out[k.strip()] = v.strip()
                return out
            spec = {"name": f["n"].get_text().strip(), "transport": kind, "scope": "user"}
            if kind == "stdio": spec.update(command=f["cmd"].get_text().strip(), args=shlex.split(f["args"].get_text()), env=kv(f["env"].get_text(), "="))
            else: spec.update(url=f["url"].get_text().strip(), headers=kv(f["hdr"].get_text(), ":"))
            self.confirm(f"Add MCP server “{spec['name']}”?", "A local server runs with your full permissions." if kind == "stdio" else "A remote server receives whatever Claude sends it.", "Add", lambda: self.gdo("mcp_add", "Server added", spec=spec), destructive=False)
        self.form_dialog("Add an MCP server", build, submit, "Review…")

    # ------------------------------------------------------------------ OWNERSHIP
    def update_ownership(self, mg):
        G = mg.get("gov")
        if not G: return
        A, audit, SW = G["attribution"], G["audit"], G["switches"]
        if not self.changed("own", (A, audit, SW)): return
        b = self.pages["ownership"]; self.clear(b)
        b.append(lbl("Keep your code and research yours. Stop Claude crediting itself, find where it already has, and lock down what it can send out.", "sub", wrap=True))
        tg = Adw.PreferencesGroup(title="WHO OWNS WHAT CLAUDE WRITES", description="Read from Anthropic's own terms. This is information, not legal advice; check the terms that apply to your account.")
        tg.add(Adw.ActionRow(title="Consumer terms (effective Oct 8, 2025)", subtitle="“Subject to your compliance with our Terms, we assign to you all of our right, title, and interest—if any—in Outputs.”", subtitle_lines=0))
        tg.add(Adw.ActionRow(title="Commercial terms", subtitle="“Anthropic agrees that Customer (a) retains all rights to its Inputs, and (b) owns its Outputs.” Anthropic may not train models on Customer Content from the Services.", subtitle_lines=0))
        lr = Adw.ActionRow(title="Read them yourself", subtitle="Credit lines like Co-Authored-By are Claude Code's default behaviour, not an ownership claim.")
        for name, url in TERMS.items(): lr.add_suffix(text_btn(name, lambda url=url: self.open_url(url)))
        tg.add(lr); b.append(tg)
        ag = Adw.PreferencesGroup(title="CREDIT LINES CLAUDE ADDS", description="By default Claude Code adds a Co-Authored-By trailer to commits and a line to pull requests.")
        modes = ["default", "removed", "custom"]
        cb = Adw.ComboRow(title="Attribution", subtitle="Applies to every project unless a project overrides it.", model=Gtk.StringList.new(["Claude's default: add the credit lines", "Remove all attribution", "Use my own text"]))
        cb.add_suffix(gloss("attribution")); cb.set_selected(modes.index(A["mode"]))
        def on_mode(r, _):
            m = modes[r.get_selected()]
            if m == A["mode"]: return
            if m == "custom": self.attr_form(A)
            else: self.gdo("attribution", "Attribution updated", mode=m)
        cb.connect("notify::selected", on_mode); ag.add(cb)
        for ov in A["project_overrides"]:
            r = Adw.ActionRow(title=esc(f"{short(ov['cwd'])} overrides this"), subtitle=esc(f"{ov['file']} sets its own attribution, so credit can still appear there. DeClaude can override it with a private setting that is not committed."), subtitle_lines=3)
            r.add_suffix(pill("override", "warn"))
            r.add_suffix(text_btn("Turn it off here", lambda ov=ov: self.gdo("attribution", "Credit line turned off for this project", mode="removed", cwd=ov["cwd"]))); ag.add(r)
        b.append(ag)
        tot = sum(r["coauthor"] + r["generated"] + r["authored"] for r in audit)
        hg = Adw.PreferencesGroup(title="WHERE IT ALREADY HAPPENED", description=f"Your last 500 commits in each project repository. {tot} carry Claude credit. Nothing here changes any repository.")
        for r_ in audit:
            n = r_["coauthor"] + r_["generated"] + r_["authored"]
            bits = [f"{r_['coauthor']} co-author trailers", f"{r_['generated']} “generated with” lines", f"{r_['authored']} authored as Claude"] if n else ["no Claude credit in recent commits"]
            r = Adw.ActionRow(title=esc(short(r_["repo"])), subtitle=esc(" · ".join(bits) + f" · of {r_['commits']} commits"), subtitle_lines=2)
            r.add_suffix(pill(f"{n} credited" if n else "clean", "high" if n else "ok"))
            if r_.get("hook_blocked"):
                r.set_subtitle(esc(" · ".join(bits) + f" · of {r_['commits']} commits\nCannot be guarded: it " + r_["hook_blocked"] + ". DeClaude leaves it alone."))
                r.add_suffix(pill("can't guard", "warn"))
            else:
                r.add_suffix(pill("guard on", "run") if r_["hook"] else pill("guard off", "off"))
                r.add_suffix(text_btn("Remove guard" if r_["hook"] else "Add guard", lambda r_=r_: self.gdo("hook_remove" if r_["hook"] else "hook_install", "Updated", repo=r_["repo"])))
            hg.add(r)
        ga = Adw.ActionRow(title="Guard every repository", subtitle="Installs a commit-msg hook that strips Claude credit from every new commit, and runs your own hook afterwards. `git commit --no-verify` skips hooks.", subtitle_lines=3)
        ga.add_suffix(gloss("guard")); ga.add_suffix(text_btn("Guard all", lambda: self.confirm("Guard every repository?", "Adds a small commit-msg hook to each repository's .git/hooks. An existing hook is kept and still runs. You can remove the guard at any time.", "Guard all", lambda: self.gdo("hook_all", "Repositories guarded", enable=True), destructive=False), "suggested-action")); hg.add(ga)
        rw = Adw.ActionRow(title="Remove credit from existing history", subtitle="Rewrites history, so it is never done for you. Copy the command and run it on a fresh clone.", subtitle_lines=2)
        rw.add_suffix(text_btn("Copy command", lambda: self.confirm("This rewrites history", "Every collaborator must re-clone and you must force-push. Run it on a fresh clone, not your working copy.", "Copy the command", lambda: self.copy(G["rewrite_cmd"], "Command copied"), destructive=False))); hg.add(rw)
        b.append(hg)
        pgp = Adw.PreferencesGroup(title="PROTECT THE CODEBASE", description="Switches that limit what Claude Code can send out or keep. Stored in ~/.claude/settings.json.")
        for sw_ in SW["switches"]:
            if sw_["id"] == "gitinstr": continue
            row = Adw.SwitchRow(title=esc(sw_["title"]), subtitle=esc(sw_["desc"]), subtitle_lines=3); row.set_active(bool(sw_["on"]))
            row.connect("notify::active", lambda r, _, sw_=sw_: r.get_active() != bool(sw_["on"]) and self.gdo("switch", "Updated", id=sw_["id"], on=r.get_active())); pgp.add(row)
        days = [None, 7, 14, 30, 60, 90]; ret = Adw.ComboRow(title="Keep transcripts for", subtitle="Claude Code deletes older sessions itself. Shorter means less of your code sitting on disk.", model=Gtk.StringList.new(["Default (30 days)", "7 days", "14 days", "30 days", "60 days", "90 days"]))
        cur = SW["cleanup_days"]; ret.add_suffix(gloss("retention")); ret.set_selected(days.index(cur) if cur in days else 0)
        ret.connect("notify::selected", lambda r, _: days[r.get_selected()] != cur and self.gdo("cleanup", "Retention updated", days=days[r.get_selected()])); pgp.add(ret)
        b.append(pgp)

    def attr_form(self, A):
        def build():
            c = Adw.EntryRow(title="Commit trailer, for example Reviewed-by: me"); c.set_text(A.get("commit") or "")
            p = Adw.EntryRow(title="Pull request line"); p.set_text(A.get("pr") or "")
            grp = Adw.PreferencesGroup(description="Leave a field empty to add nothing there. The Claude session link is always omitted."); [grp.add(x) for x in (c, p)]
            return {"c": c, "p": p, "_widgets": [grp]}
        d_cancel = lambda: (self.sig.pop("own", None), setattr(self, "force_mg", True))
        self.form_dialog("Your own attribution", build, lambda f: self.gdo("attribution", "Attribution updated", mode="custom", commit=f["c"].get_text(), pr=f["p"].get_text()), height=380)
        d_cancel()
