"""DeClaude: native GTK4/libadwaita app. Talks to the local guard daemon over its loopback API."""
import json, os, subprocess, sys, threading, time, urllib.request
os.environ.setdefault("GSK_RENDERER", "gl")   # default Vulkan renderer aborts on hybrid-GPU Wayland here
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango, GObject, Graphene  # noqa: E402


CSS = """
/* Claude Desktop palette, brand accent in red */
@define-color window_bg_color #262624;
@define-color window_fg_color #faf9f5;
@define-color view_bg_color #262624;
@define-color view_fg_color #faf9f5;
@define-color headerbar_bg_color #262624;
@define-color headerbar_fg_color #faf9f5;
@define-color headerbar_border_color transparent;
@define-color sidebar_bg_color #1f1e1d;
@define-color sidebar_fg_color #faf9f5;
@define-color sidebar_backdrop_color #1f1e1d;
@define-color card_bg_color #30302e;
@define-color card_fg_color #faf9f5;
@define-color dialog_bg_color #30302e;
@define-color popover_bg_color #30302e;
@define-color accent_bg_color #d4423b;
@define-color accent_color #ff8a80;
@define-color accent_fg_color #faf9f5;
:root{--window-bg-color:#262624;--window-fg-color:#faf9f5;--view-bg-color:#262624;--view-fg-color:#faf9f5;
 --headerbar-bg-color:#262624;--headerbar-fg-color:#faf9f5;--headerbar-border-color:transparent;--headerbar-backdrop-color:#262624;
 --sidebar-bg-color:#1f1e1d;--sidebar-fg-color:#faf9f5;--sidebar-backdrop-color:#1f1e1d;--sidebar-border-color:rgba(250,249,245,.06);
 --card-bg-color:#30302e;--card-fg-color:#faf9f5;--dialog-bg-color:#30302e;--popover-bg-color:#30302e;
 --accent-bg-color:#d4423b;--accent-color:#ff8a80;--accent-fg-color:#faf9f5;}

window.background,.background,viewport,scrolledwindow,toolbarview{background-color:#262624;}
headerbar{background:#262624;background-color:#262624;box-shadow:none;border:none;}
.sidebar-pane,.sidebar-pane headerbar,.sidebar-pane .navigation-sidebar{background-color:#1f1e1d;}
.navigation-sidebar{background:#1f1e1d;}
.navigation-sidebar > row{border-radius:9px;margin:2px 8px;color:#c2c0b6;}
.navigation-sidebar > row:hover{background:rgba(250,249,245,.05);}
.navigation-sidebar > row:selected{background:rgba(250,249,245,.09);color:#faf9f5;}
.brand{font-family:"Noto Serif Display","Noto Serif",serif;font-size:19px;font-weight:500;letter-spacing:-.2px;}
.pagetitle{font-family:"Noto Serif Display","Noto Serif",serif;font-size:34px;font-weight:400;letter-spacing:-.5px;margin-bottom:2px;}
.sub{color:#9b9990;font-size:13.5px;}
list.boxed-list{background:#30302e;border:1px solid rgba(250,249,245,.07);border-radius:12px;}
row.expander{background:transparent;}
frame{border:1px solid rgba(250,249,245,.08);border-radius:12px;}

.tile{background:#30302e;border-radius:14px;padding:16px 18px;border:1px solid rgba(250,249,245,.08);}
.tile .big{font-family:"Noto Serif Display","Noto Serif",serif;font-size:32px;font-weight:400;letter-spacing:-.4px;}
.tile .cap{font-size:11px;letter-spacing:1.3px;color:#9b9990;font-weight:600;}
.tile .sub{font-size:12px;}

.hero{border-radius:18px;padding:30px 32px;border:1px solid rgba(250,249,245,.08);background:#30302e;}
.hero.bad{background:rgba(212,66,59,.11);border-color:rgba(212,66,59,.38);}
.hero.mid{background:rgba(217,165,74,.10);border-color:rgba(217,165,74,.32);}
.hero.good{background:rgba(134,183,111,.10);border-color:rgba(134,183,111,.32);}
.hero .title{font-family:"Noto Serif Display","Noto Serif",serif;font-size:36px;font-weight:400;letter-spacing:-.6px;}
.hero .body{color:#c2c0b6;font-size:14.5px;}
.check{font-size:13.5px;}
.check.ok{color:#a3cf8b;}.check.no{color:#ff8f86;}

.pill{border-radius:99px;padding:1px 9px;font-size:10px;font-weight:700;letter-spacing:1px;}
.pill.high{background:rgba(212,66,59,.24);color:#ff9a90;}
.pill.warn{background:rgba(217,165,74,.20);color:#e8c27a;}
.pill.info{background:rgba(250,249,245,.08);color:#c2c0b6;}
.pill.ok,.pill.run{background:rgba(134,183,111,.20);color:#a3cf8b;}
.pill.off{background:rgba(250,249,245,.07);color:#9b9990;}
.mono{font-family:monospace;font-size:12px;}
.sev-high{color:#ff8f86;}
.sev-medium{color:#e8c27a;}
.sev-low,.sev-info{color:#9b9990;}
viewswitcher button{border-radius:99px;}
viewswitcher button:checked{background:rgba(250,249,245,.10);}
.section{font-size:11px;letter-spacing:1.6px;font-weight:700;color:#9b9990;margin-top:8px;}
.rulebox{background:#1f1e1d;border:1px solid rgba(250,249,245,.07);border-radius:10px;padding:14px;font-family:monospace;font-size:12px;color:#c2c0b6;}
switch:checked{background:#6f9f5b;}
switch:checked slider{background:#faf9f5;}
button.suggested-action{background:#d4423b;color:#faf9f5;border-radius:99px;}
button.suggested-action:hover{background:#de4a42;}
button.destructive-action{background:rgba(212,66,59,.22);color:#ff9a90;}
treeview{background:transparent;}
"""


from .ui_common import *  # noqa: F401,F403,E402
from .ui_common import esc, ago, icon_btn, text_btn  # noqa: E402
from .manage_ui import ManageUI  # noqa: E402
from .gov_ui import GovUI  # noqa: E402
from .home_ui import HomeUI  # noqa: E402
from .help_text import page_help  # noqa: E402
from .advice import guard_checks  # noqa: E402


class Spark(Gtk.Widget):
    """Bar sparkline drawn with GTK's snapshot API (no cairo bridge needed)."""
    def __init__(self, idx, color, floor):
        super().__init__(hexpand=True)
        self.idx, self.color, self.floor, self.h = idx, color, floor, []
        self.set_size_request(-1, 54)

    def set_history(self, h):
        self.h = h; self.queue_draw()

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        bg = Gdk.RGBA(); bg.red = bg.green = bg.blue = 1; bg.alpha = .035
        r = Graphene.Rect(); r.init(0, 0, w, h); snap.append_color(bg, r)
        if len(self.h) < 2: return
        mx = max(self.floor, max(x[self.idx] for x in self.h) * 1.15)
        n = len(self.h); bw = w / n
        c = Gdk.RGBA(); c.red, c.green, c.blue = self.color
        for i, x in enumerate(self.h):
            bh = max(1.5, x[self.idx] / mx * (h - 4))
            c.alpha = .35 + .55 * (i / n)
            rr = Graphene.Rect(); rr.init(i * bw, h - bh, max(bw - 0.6, 1), bh); snap.append_color(c, rr)


class Chart(Gtk.Box):
    def __init__(self, height=140):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.cap_cpu = lbl("", "mono"); self.cap_ram = lbl("", "mono")
        self.cpu = Spark(1, (0.88, 0.39, 0.36), 50.0); self.ram = Spark(2, (0.76, 0.72, 0.65), 1.0)
        for w in (self.cap_cpu, self.cpu, self.cap_ram, self.ram): self.append(w)

    def set_history(self, h):
        self.cpu.set_history(h); self.ram.set_history(h)
        if h:
            self.cap_cpu.set_label(f"CPU   now {h[-1][1]:.0f}%   peak {max(x[1] for x in h):.0f}%   (of one core)")
            self.cap_ram.set_label(f"RAM   now {h[-1][2]:.0f} MB   peak {max(x[2] for x in h):.0f} MB")


# ------------------------------------------------------------------ window
# Five places to go, with related pages as tabs inside each. (section id, label, icon, [(page id, tab label)])
SECTIONS = [
    ("home", "Home", "go-home-symbolic", [("overview", "Overview")]),
    ("activity", "Activity", "view-list-symbolic", [("usage", "Usage & limits"), ("sessions", "Sessions"), ("resources", "Processes")]),
    ("protect", "Protect", "security-high-symbolic", [("network", "Network"), ("protection", "Firewall & identity"), ("ownership", "Ownership & privacy")]),
    ("control", "Control", "preferences-system-symbolic", [("permissions", "Permissions"), ("instructions", "Instructions"), ("extensions", "Extensions")]),
    ("audit", "Audit", "system-search-symbolic", [("findings", "Findings"), ("access", "What Claude can reach"), ("brain", "Memory & caches")]),
]
PAGES = [(pid, title, "") for _, _, _, subs in SECTIONS for pid, title in subs]
# Only icons that exist in BOTH the stock Adwaita theme and common desktop themes (verified; see tests/test_icons.py)
PAGE_ICONS = {"overview": "go-home-symbolic", "usage": "document-properties-symbolic", "sessions": "media-playback-start-symbolic", "resources": "applications-system-symbolic",
              "network": "network-wired-symbolic", "protection": "emblem-system-symbolic", "ownership": "preferences-system-privacy-symbolic", "permissions": "security-medium-symbolic",
              "instructions": "document-edit-symbolic", "extensions": "application-x-addon-symbolic", "findings": "dialog-warning-symbolic", "access": "folder-symbolic", "brain": "drive-harddisk-symbolic"}
CAT_TITLES = {"secrets": "Secrets and credentials", "browser": "Browser", "files": "Files and folders", "exec": "Running code",
              "network": "Network", "cost": "Resource cost", "isolation": "Isolation", "persistence": "Persistence"}


class Win(HomeUI, ManageUI, GovUI, Adw.ApplicationWindow):
    def __init__(self, app, start_page="overview"):
        super().__init__(application=app, title="DeClaude", default_width=1240, default_height=820)
        self.data, self.state = None, None
        self.sig = {}
        self.toast = Adw.ToastOverlay()
        split = Adw.NavigationSplitView(min_sidebar_width=210, max_sidebar_width=250)
        # sidebar
        sb = Adw.ToolbarView(); hb = Adw.HeaderBar(show_title=True)
        brand = Gtk.Box(spacing=9)
        logo = Gtk.Image.new_from_file(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.svg")); logo.set_pixel_size(26)
        name = Gtk.Label(xalign=0); name.add_css_class("brand"); name.set_markup('<span foreground="#e8665e">De</span>Claude')
        brand.append(logo); brand.append(name)
        hb.set_title_widget(brand)
        sb.add_top_bar(hb)
        self.lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE); self.lb.add_css_class("navigation-sidebar")
        self.badges = {}
        for i, (sid, title, icon, subs) in enumerate(SECTIONS):
            row = Gtk.ListBoxRow(); row.pid = sid; row.set_tooltip_text(f"{title}  (Ctrl+{i + 1})")
            box = Gtk.Box(spacing=10, margin_top=10, margin_bottom=10, margin_start=10, margin_end=10)
            box.append(Gtk.Image.new_from_icon_name(icon)); t = Gtk.Label(label=title, xalign=0, hexpand=True); box.append(t)
            b = Gtk.Label(label="", valign=Gtk.Align.CENTER); b.add_css_class("pill"); b.add_css_class("info"); b.set_visible(False)
            box.append(b); self.badges[sid] = b
            row.set_child(box); self.lb.append(row)
        self.lb.connect("row-selected", self.on_nav)
        sb.set_content(self.lb)
        split.set_sidebar(Adw.NavigationPage(child=sb, title="DeClaude"))
        # content
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=160)
        self.wake = threading.Event(); self.ui_load()
        self.build_pages()
        ct = Adw.ToolbarView(); self.chead = Adw.HeaderBar()
        self.switcher = Adw.ViewSwitcher(policy=Adw.ViewSwitcherPolicy.WIDE); self.chead.set_title_widget(self.switcher)
        self.live = Gtk.Label(label="connecting…"); self.live.add_css_class("pill"); self.live.add_css_class("off"); self.chead.pack_end(self.live)
        ct.add_top_bar(self.chead); ct.set_content(self.stack)
        split.set_content(Adw.NavigationPage(child=ct, title="Overview"))
        self.toast.set_child(split); self.set_content(self.toast)
        self.start_page = start_page
        GLib.idle_add(self.go_page, start_page)
        threading.Thread(target=self.poll, daemon=True).start()

    # ---------------- navigation
    def go_page(self, name):
        sid = self.page_section.get(name) or (name if name in self.sections else None)
        if not sid: return False
        self.lb.select_row(self.lb.get_row_at_index([x[0] for x in SECTIONS].index(sid)))
        if name in self.page_section:
            self.sections[sid].set_visible_child_name(name)
        return False

    def on_nav(self, lb, row):
        if not row: return
        vs = self.sections[row.pid]
        self.stack.set_visible_child_name(row.pid)
        self.switcher.set_stack(vs)
        self.switcher.set_visible(vs.get_pages().get_n_items() > 1)

    def build_pages(self):
        self.pages, self.sections, self.page_section, self.page_scroller, self._box_scroller = {}, {}, {}, {}, {}
        for sid, stitle, _, subs in SECTIONS:
            vs = Adw.ViewStack(); self.sections[sid] = vs
            for pid, ptitle in subs:
                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
                box.append(lbl("Reading your system…", "sub"))                       # replaced by the first real build
                self.pages[pid] = box
                outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
                head = Gtk.Box(spacing=6); head.append(lbl(ptitle, "pagetitle")); h = page_help(pid); h.set_valign(Gtk.Align.CENTER); head.append(h)
                outer.append(head); outer.append(box)
                sc = page_scroller(outer, 1200 if pid == "resources" else 980)
                self.page_scroller[pid], self.page_section[pid], self._box_scroller[id(box)] = sc, sid, sc
                vs.add_titled_with_icon(sc, pid, ptitle, PAGE_ICONS[pid])
            self.stack.add_named(vs, sid)
        self.init_overview(); self.init_resources(); self.install_shortcuts()

    def install_shortcuts(self):
        sc = Gtk.ShortcutController(); sc.set_scope(Gtk.ShortcutScope.GLOBAL)
        for i, (sid, _, _, _) in enumerate(SECTIONS):
            sc.add_shortcut(Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string(f"<Control>{i + 1}"), Gtk.CallbackAction.new(lambda *_a, sid=sid: self.go_page(sid) or True)))
        self.add_controller(sc)

    # ---------------- polling
    def poll(self):
        n = 0
        while True:
            try:
                d = api("/api/inspect"); s = api("/api/state")
                mg = None
                if n % 3 == 0 or self.force_mg:
                    self.force_mg = False
                    mg = api("/api/manage", timeout=25)
                GLib.idle_add(self.refresh, d, s, mg)
            except Exception as e:
                GLib.idle_add(self.offline, str(e))
            n += 1
            self.wake.wait(2); self.wake.clear()

    def scroll_top(self):
        for sc in self.page_scroller.values():
            sc.get_vadjustment().set_value(0)
        return False

    def offline(self, msg):
        self.live.set_label("DAEMON OFFLINE"); self.live.remove_css_class("run"); self.live.add_css_class("off")

    def user_is_busy(self):
        """True while you are typing in a field or have a dropdown open: a rebuild now would wipe what you are doing."""
        w = self.get_focus()
        while w is not None:
            if isinstance(w, (Gtk.Popover, Gtk.TextView)) or (isinstance(w, Gtk.Editable) and not isinstance(w, Gtk.SpinButton) and w.get_text() != ""):
                return True
            w = w.get_parent()
        return False

    def changed(self, key, obj):
        h = hash(json.dumps(obj, sort_keys=True, default=str))
        if self.sig.get(key) == h: return False
        if self.sig.get(key) is not None and self.user_is_busy(): return False      # try again on the next refresh
        self.sig[key] = h; return True

    def refresh(self, d, s, mg=None):
        self.data, self.state = d, s
        self.live.set_label("MONITORING"); self.live.remove_css_class("off"); self.live.add_css_class("run")
        if not d.get("snap"):          # daemon is up but has not taken its first sample yet
            return False
        first = not getattr(self, "_seen", False); self._seen = True
        import traceback
        import os, time as _t
        for fn, args in ((self.update_overview, (d, s)), (self.update_findings, (d,)), (self.update_resources, (d,)),
                         (self.update_access, (d,)), (self.update_network, (d, s)), (self.update_protection, (d, s))):
            try:
                t0 = _t.perf_counter()
                fn(*args)
                if os.environ.get("DC_PROFILE"):
                    print(f"[profile] {fn.__name__:<24} {(_t.perf_counter() - t0) * 1000:7.1f} ms", file=sys.stderr, flush=True)
            except Exception:
                print(f"[declaude] {fn.__name__} failed:\n{traceback.format_exc()}", file=sys.stderr, flush=True)
        if mg:
            self.update_manage(mg)
        if first:
            GLib.idle_add(self.scroll_top); GLib.timeout_add(1500, self.scroll_top)   # again once content has grown
        f = d["access"]["findings"] if d.get("access") else []
        hi = len([x for x in f if x["sev"] == "high"])
        self.badges["audit"].set_visible(hi > 0); self.badges["audit"].set_label(str(hi)); self.badges["audit"].remove_css_class("info"); self.badges["audit"].add_css_class("high")
        return False

    # ---------------- helpers
    def clear(self, box):
        sc = getattr(self, "_box_scroller", {}).get(id(box))
        if sc is not None:                                    # a page is being rebuilt: put the scroll position back afterwards
            adj = sc.get_vadjustment(); keep = adj.get_value()
            if keep > 1:
                GLib.idle_add(lambda: adj.set_value(min(keep, max(0, adj.get_upper() - adj.get_page_size()))) and False)
        c = box.get_first_child()
        while c:
            n = c.get_next_sibling(); box.remove(c); c = n

    def post(self, path, body, done=None):
        def work():
            try:
                r = api(path, body, timeout=40)
                GLib.idle_add(lambda: (done(r) if done else None) or False)
            except Exception as e:
                GLib.idle_add(lambda: self.toast.add_toast(Adw.Toast(title=f"Failed: {e}")) or False)
        threading.Thread(target=work, daemon=True).start()

    def guard_score(self, g, fw):
        return guard_checks(g, fw)

    # ================= OVERVIEW
    def init_overview(self):
        b = self.pages["overview"]; self.clear(b)
        self.hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8); self.hero.add_css_class("hero")
        self.hero_title = lbl("", "title", wrap=True); self.hero_body = lbl("", "body", wrap=True)
        self.hero_checks = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, margin_top=6)
        self.hero_btn = Gtk.Button(label="Restart Claude inside the guard…", halign=Gtk.Align.START, margin_top=10); self.hero_btn.add_css_class("suggested-action"); self.hero_btn.add_css_class("pill"); self.hero_btn.set_focusable(False)
        self.hero_btn.connect("clicked", lambda *_: self.confirm_restart())
        for w in (self.hero_title, self.hero_body, self.hero_checks, self.hero_btn): self.hero.append(w)
        b.append(self.hero)
        self.rec_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL); b.append(self.rec_box)
        self.tiles = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6, min_children_per_line=2, column_spacing=12, row_spacing=12, homogeneous=True)
        self.t = {k: tile(c, "–") for k, c in (("proc", "Programs running"), ("cpu", "Processor"), ("ram", "Memory"), ("net", "Connections"), ("blk", "Blocked"), ("drop", "Leaks stopped"))}
        for t in self.t.values(): self.tiles.append(t)
        b.append(self.tiles)
        b.append(lbl("WHAT CLAUDE COSTS YOUR COMPUTER · LAST FEW MINUTES", "section")); self.ov_chart = Chart(130); b.append(self.ov_chart)
        self.attn = Adw.PreferencesGroup(); b.append(self.attn)

    def update_overview(self, d, s):
        snap, acc, g, fw = d["snap"], d["access"], d["guard"], d["firewall"]
        if not g.get("running"):
            self.hero.set_css_classes(["hero", "mid"]); self.hero_title.set_label("Claude isn't running")
            self.hero_body.set_label("Start it from DeClaude and it is protected from its very first connection.")
            self.clear(self.hero_checks); self.hero_btn.set_label("Start Claude protected"); self.hero_btn.set_visible(True)
        else:
            checks, n = self.guard_score(g, fw)
            cls, title = ("good", "Claude is protected") if n == 4 else ("bad", "Claude isn't protected") if n == 0 else ("mid", "Claude is partly protected")
            self.hero.set_css_classes(["hero", cls]); self.hero_title.set_label(title)
            self.hero_body.set_label({"good": "Everything it does online goes through DeClaude, it cannot go around it, and your computer's identity is hidden.",
                                      "bad": "It was started outside DeClaude, so it reaches the internet directly and can see your real machine ID. Restart it protected to fix that.",
                                      "mid": "Some protections are on, but not all of them. The checklist shows which."}[cls])
            self.clear(self.hero_checks)
            for text, ok in checks:
                self.hero_checks.append(lbl(("✓  " if ok else "✕  ") + text, "check", "ok" if ok else "no"))
            self.hero_btn.set_visible(n < 4); self.hero_btn.set_label("Restart protected…")
        self.t["proc"].big.set_label(str(snap["count"]))
        roles = {}
        for p in snap["procs"]: roles[p["role"]] = roles.get(p["role"], 0) + 1
        self.t["proc"].sub.set_label(f"{roles.get('claude code',0)} agent sessions · {roles.get('mcp server',0)} tool servers")
        self.t["cpu"].big.set_label(f"{snap['total_cpu']:.0f}%"); self.t["cpu"].sub.set_label("all of Claude together (100% = one core)")
        self.t["ram"].big.set_label(f"{snap['total_pss_mb']/1024:.1f} GB"); self.t["ram"].sub.set_label("what Claude really uses")
        ev = s["events"]; blk = len([e for e in ev if e["action"] == "block"])
        self.t["net"].big.set_label(str(len(ev))); self.t["net"].sub.set_label("times Claude reached out")
        self.t["blk"].big.set_label(str(blk)); self.t["blk"].sub.set_label("stopped by your rules")
        self.t["drop"].big.set_label(str(fw.get("drops_packets", 0)) if fw.get("active") else "off")
        self.t["drop"].sub.set_label("attempts to go around DeClaude" if fw.get("active") else "firewall not loaded")
        self.ov_chart.set_history(d["history"])
        f = acc["findings"] if acc else []
        nh, nw = len([x for x in f if x["sev"] == "high"]), len([x for x in f if x["sev"] == "warn"])
        if self.changed("attn", (nh, nw)):
            self.pages["overview"].remove(self.attn); self.attn = Adw.PreferencesGroup()
            r = Adw.ActionRow(title="Everything DeClaude noticed", subtitle=f"{nh} serious and {nw} worth a look" if (nh or nw) else "Nothing serious found")
            r.add_suffix(text_btn("Open Findings", lambda: self.go_page("findings"))); self.attn.add(r); self.pages["overview"].append(self.attn)

    def confirm_restart(self):
        sess = [p for p in (self.data["snap"]["procs"] if self.data else []) if p["role"] == "claude code"]
        running = self.data["guard"].get("running")
        body = ("This closes Claude Desktop and starts it again inside the guard (proxy, firewall, masked identity).\n\n" +
                (f"{len(sess)} Claude Code session(s) will end:\n" + "\n".join("  • " + short(p["cwd"] or "?") for p in sess[:8]) +
                 "\n\nThey can be resumed afterwards. Save anything unsaved first." if sess else "")) if running else "Starts Claude Desktop inside the guard."
        d = Adw.AlertDialog(heading="Restart Claude inside the guard?", body=body)
        d.add_response("cancel", "Cancel"); d.add_response("go", "Restart"); d.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("cancel")
        def resp(dlg, r):
            if r == "go":
                self.toast.add_toast(Adw.Toast(title="Restarting Claude inside the guard…"))
                self.post("/api/restart", {"confirm": True, "env": {k: os.environ[k] for k in SESSION_ENV if k in os.environ}}, lambda res: self.toast.add_toast(Adw.Toast(title="Claude started inside the guard" if res.get("ok") else res.get("error", "failed"))))
        d.connect("response", resp); d.present(self)

    # ================= FINDINGS
    def update_findings(self, d):
        acc = d["access"]
        if not acc or not self.changed("findings", acc["findings"]): return
        b = self.pages["findings"]; self.clear(b)
        b.append(lbl("Everything below was read from your running system and Claude's own config files. Secret values are never read, only their names.", "sub", wrap=True))
        cats = {}
        for f in acc["findings"]: cats.setdefault(f.get("cat", "other"), []).append(f)
        for cat in ["secrets", "browser", "files", "exec", "network", "cost", "isolation", "persistence"]:
            items = cats.get(cat)
            if not items: continue
            g = Adw.PreferencesGroup(title=CAT_TITLES.get(cat, cat).upper())
            for f in items:
                r = Adw.ExpanderRow(title=GLib.markup_escape_text(f["title"]), title_lines=3)
                r.add_suffix(pill(f["sev"], f["sev"]))
                det = Adw.ActionRow(title="What it means", subtitle=GLib.markup_escape_text(f["detail"]), subtitle_lines=0)
                src = Adw.ActionRow(title="Evidence", subtitle=GLib.markup_escape_text(f["src"]), subtitle_lines=0)
                r.add_row(det); r.add_row(src); g.add(r)
            b.append(g)

    # ================= RESOURCES
    def init_resources(self):
        b = self.pages["resources"]; self.clear(b)
        b.append(lbl("Where your processor time and memory go. Memory is counted fairly: pages Claude's programs share are counted once, not once each.", "sub", wrap=True))
        self.res_chart = Chart(150); b.append(self.res_chart)
        self.ctl_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12); b.append(self.ctl_box)
        b.append(lbl("WHAT'S RUNNING", "section")); self.roles_grp = Adw.PreferencesGroup(); b.append(self.roles_grp)
        b.append(lbl("ALL PROGRAMS", "section"))
        self.store = Gtk.ListStore(int, str, float, float, int, str, str, str, str)
        self.iters = {}
        tv = Gtk.TreeView(model=self.store, enable_search=False); tv.set_headers_clickable(True)
        for i, (name, w) in enumerate([("PID", 70), ("Role", 150), ("CPU %", 70), ("RAM MB", 80), ("Threads", 70), ("CPU time", 80), ("Age", 70), ("Working dir / why", 380)]):
            r = Gtk.CellRendererText(); r.props.ellipsize = Pango.EllipsizeMode.END
            if i in (2, 3): r.props.xalign = 1.0
            c = Gtk.TreeViewColumn(name, r); c.set_resizable(True); c.set_min_width(w)
            if i not in (2, 3): c.add_attribute(r, "text", i)
            if i in (2, 3):
                c.set_cell_data_func(r, lambda col, cell, model, it, k: cell.set_property("text", f"{model[it][k]:.1f}"), i)
            c.set_sort_column_id(i); tv.append_column(c)
        b.append(self.make_procbar(tv))
        sw = Gtk.ScrolledWindow(min_content_height=420, vexpand=True, hscrollbar_policy=Gtk.PolicyType.AUTOMATIC); sw.set_child(tv)
        fr = Gtk.Frame(); fr.set_child(sw); b.append(fr)
        self.store.set_sort_column_id(2, Gtk.SortType.DESCENDING)

    def update_resources(self, d):
        snap = d["snap"]; self.res_chart.set_history(d["history"])
        roles = {}
        for p in snap["procs"]:
            r = roles.setdefault(p["role"], {"n": 0, "cpu": 0.0, "ram": 0.0, "why": p["why"]}); r["n"] += 1; r["cpu"] += p["cpu"] or 0; r["ram"] += p["pss_mb"]
        key = {k: (v["n"], round(v["cpu"], 0), round(v["ram"], -1)) for k, v in roles.items()}
        if self.changed("roles", key):
            parent = self.pages["resources"]; idx_before = self.roles_grp.get_prev_sibling()
            new = Adw.PreferencesGroup()
            parent.insert_child_after(new, idx_before); parent.remove(self.roles_grp); self.roles_grp = new
            for role, v in sorted(roles.items(), key=lambda kv: -kv[1]["ram"]):
                row = Adw.ActionRow(title=GLib.markup_escape_text(f"{role}  ×{v['n']}"), subtitle=GLib.markup_escape_text(v["why"] or ""), subtitle_lines=2)
                row.add_suffix(lbl(f"{v['cpu']:.1f}% CPU", "mono")); row.add_suffix(lbl(f"{v['ram']:.0f} MB", "mono"))
                new.add(row)
        seen = set()
        for p in snap["procs"]:
            vals = [p["pid"], p["role"], float(p["cpu"] or 0), float(p["pss_mb"]), p["threads"], fmt_dur(p["cpu_time_s"]), fmt_dur(p["age_s"]),
                    short(p["cwd"]) if p["cwd"] else (p["why"] or ""), ""]
            seen.add(p["pid"])
            if p["pid"] in self.iters:
                it = self.iters[p["pid"]]
                for i, v in enumerate(vals): 
                    if self.store[it][i] != v: self.store.set_value(it, i, v)
            else:
                self.iters[p["pid"]] = self.store.append(vals)
        for pid in [x for x in self.iters if x not in seen]:
            self.store.remove(self.iters.pop(pid))

    # ================= ACCESS
    def update_access(self, d):
        acc = d["access"]
        if not acc: return
        key = {k: acc[k] for k in ("perm", "mcp", "desktop", "listening", "persistence", "disk", "env_exposure")}
        key["procs"] = [(p["pid"], p["role"]) for p in d["snap"]["procs"] if p["role"] in ("claude code",)]
        if not self.changed("access", key): return
        b = self.pages["access"]; self.clear(b)
        b.append(lbl("What Claude is allowed to touch on this machine, straight from its configuration and the live processes.", "sub", wrap=True))
        P, snap = acc["perm"], d["snap"]

        def group(title, desc=None):
            g = Adw.PreferencesGroup(title=title.upper(), description=desc or ""); b.append(g); return g

        sess = [p for p in snap["procs"] if p["role"] == "claude code"]
        g = group("Folders agents work in", "A session can read and write anything your user can. The folder is only its starting point.")
        projmap = {x["cwd"]: x for x in P["projects"]}
        for p in sess:
            pr = projmap.get(p["cwd"], {})
            n_allow = sum(len(v["allow"]) for v in pr.get("local", {}).values())
            sub = f"pid {p['pid']} · trusted: {'yes' if pr.get('trusted') else 'NO' if pr.get('trusted') is False else 'unknown'} · {n_allow} pre-approved tools · MCP: {', '.join(pr.get('mcp', [])) or 'none'}"
            r = Adw.ActionRow(title=GLib.markup_escape_text(short(p["cwd"] or "?")), subtitle=GLib.markup_escape_text(sub), subtitle_lines=2)
            r.add_suffix(pill("trusted" if pr.get("trusted") else "untrusted", "ok" if pr.get("trusted") else "warn")); g.add(r)
        if not sess: g.add(Adw.ActionRow(title="No agent sessions running"))

        gl = P["global"]
        g = group("Tool permissions", "Whether agents must ask before running commands and editing files.")
        g.add(Adw.ActionRow(title="Default mode", subtitle=GLib.markup_escape_text(str(gl.get("defaultMode"))), subtitle_lines=0))
        g.add(Adw.ActionRow(title="Globally pre-approved", subtitle=GLib.markup_escape_text(", ".join(gl["allow"]) or "none"), subtitle_lines=0))
        g.add(Adw.ActionRow(title="Globally denied", subtitle=GLib.markup_escape_text(", ".join(gl["deny"]) or "none"), subtitle_lines=0))
        if gl.get("autoMode"):
            ar = Adw.ActionRow(title="Auto mode", subtitle="A classifier approves actions instead of asking you. Configured: " + ", ".join(gl["autoMode"].keys()), subtitle_lines=0); ar.add_suffix(pill("on", "warn")); g.add(ar)
        for pr in P["projects"]:
            for f, v in pr["local"].items():
                if v["allow"]:
                    ex = Adw.ExpanderRow(title=GLib.markup_escape_text(f"{short(pr['cwd'])}/{f}"), subtitle=f"{len(v['allow'])} pre-approved tools")
                    for a in v["allow"]: ex.add_row(Adw.ActionRow(title=GLib.markup_escape_text(a), title_lines=2))
                    g.add(ex)

        g = group("Hooks that run automatically", "Shell commands that execute around every matching tool call, using your permissions.")
        for h in P["hooks"]:
            r = Adw.ActionRow(title=GLib.markup_escape_text(f"{h['event']} · {h['matcher']}"), subtitle=GLib.markup_escape_text(h["command"]), subtitle_lines=2); g.add(r)
        if not P["hooks"]: g.add(Adw.ActionRow(title="None"))

        g = group("MCP servers", "Tool servers. Local ones are programs started with your full permissions. Remote ones receive what the agent sends.")
        for m in acc["mcp"]:
            sub = f"{m['kind']} · {m['scope']} · {m['target']}" + (f"\nreceives: {', '.join(m['env_names'] + m['header_names'])}" if m["env_names"] or m["header_names"] else "")
            r = Adw.ActionRow(title=GLib.markup_escape_text(m["name"]), subtitle=GLib.markup_escape_text(sub), subtitle_lines=3)
            if m["running"]: r.add_suffix(pill("running", "run"))
            if m["secret_env"]: r.add_suffix(pill("secrets", "warn"))
            if m["kind"] != "stdio": r.add_suffix(pill("remote", "info"))
            g.add(r)
        if not acc["mcp"]: g.add(Adw.ActionRow(title="None configured"))

        D = acc["desktop"]; pf = D["prefs"]
        g = group("Browser and Cowork", "Standing channels into your browser and local files.")
        ce = pf.get("chromeExtension") or {}
        r = Adw.ActionRow(title="Browser extension pairing", subtitle=GLib.markup_escape_text(f"device '{ce.get('pairedDeviceName','-')}' · bridge wss://bridge.claudeusercontent.com" if ce else "not paired"), subtitle_lines=2)
        r.add_suffix(pill("paired" if ce else "none", "high" if ce else "ok")); g.add(r)
        r = Adw.ActionRow(title="Cowork browser tools", subtitle=f"preferred browser: {pf.get('coworkPreferredBrowser','-')}"); r.add_suffix(pill("enabled" if pf.get("coworkBrowserToolsEnabled") else "off", "warn" if pf.get("coworkBrowserToolsEnabled") else "ok")); g.add(r)
        if D.get("files_path"): g.add(Adw.ActionRow(title="Cowork file area", subtitle=GLib.markup_escape_text(short(D["files_path"]))))
        for k in ("launchPreviewAllowedOrigins", "launchPreviewLocalNetworkAccessOrigins"):
            if pf.get(k): g.add(Adw.ActionRow(title=k.replace("launchPreview", "Preview: ").replace("Origins", " origins"), subtitle=GLib.markup_escape_text(", ".join(pf[k])), subtitle_lines=0))
        for h in D["native_hosts"]:
            g.add(Adw.ActionRow(title=f"Native messaging host ({h['browser']})", subtitle=GLib.markup_escape_text(f"{h['binary']}\nstarted by {len(h['extensions'])} extension(s): " + ", ".join(x.replace('chrome-extension://', '').strip('/')[:14] + '…' for x in h['extensions'])), subtitle_lines=3))

        g = group("Secrets visible to Claude processes", "Names only. Values are never read or shown.")
        for pid, names in acc["env_exposure"].items():
            if names:
                role = next((p["role"] for p in snap["procs"] if str(p["pid"]) == str(pid)), "?")
                g.add(Adw.ActionRow(title=GLib.markup_escape_text(f"pid {pid} ({role})"), subtitle=GLib.markup_escape_text(", ".join(names)), subtitle_lines=0))
        if not any(acc["env_exposure"].values()): g.add(Adw.ActionRow(title="None found"))

        g = group("Open ports and sockets", "Where Claude processes accept connections.")
        for l in acc["listening"]:
            if l["port"]: g.add(Adw.ActionRow(title=f"127.0.0.1:{l['port']}" if l["scope"] == "loopback" else f"{l['scope']} port {l['port']}", subtitle=f"pid {l['pid']}"))
        for l in acc["listening"]:
            if l["scope"] == "unix": g.add(Adw.ActionRow(title=GLib.markup_escape_text(l.get("path", "")), subtitle=f"unix socket · pid {l['pid']}"))

        g = group("Persistence", "How Claude starts itself or gets started.")
        for p in acc["persistence"]: g.add(Adw.ActionRow(title=p["kind"], subtitle=GLib.markup_escape_text(p["path"])))
        if not acc["persistence"]: g.add(Adw.ActionRow(title="No autostart entries"))

        g = group("What it keeps on disk", "Transcripts, caches and state that Claude accumulates.")
        for x in acc.get("disk") or []:
            ex = Adw.ExpanderRow(title=GLib.markup_escape_text(x["label"]), subtitle=f"{x['path']}  ·  {x['mb']/1024:.1f} GB")
            for t in x["top"]: ex.add_row(Adw.ActionRow(title=GLib.markup_escape_text(t["path"]), subtitle=f"{t['mb']} MB"))
            g.add(ex)
        if not acc.get("disk"): g.add(Adw.ActionRow(title="measuring…"))

    # ================= NETWORK
    def update_network(self, d, s):
        pol, ev = s["policy"], s["events"]
        key = (pol, [(e["id"], e["action"], e.get("up", 0) // 512) for e in ev[-120:]])
        if not self.changed("net", key): return
        b = self.pages["network"]; self.clear(b)
        b.append(lbl("Hosts Claude talks to, grouped by what they do. Toggle a capability off and the proxy refuses it on the next connection. Only hostnames are visible, not the encrypted content.", "sub", wrap=True))
        import fnmatch

        def spec(p): return (0 if "*" in p else 1, len(p))
        def gid(h):
            h = h.lower(); best = None
            for g in pol["groups"]:
                for p in g["patterns"]:
                    if fnmatch.fnmatch(h, p.lower()):
                        k = spec(p)
                        if best is None or k > best[0]: best = (k, g["id"])
            return best[1] if best else None
        by = {g["id"]: [] for g in pol["groups"]}; unc = {}
        for e in ev:
            x = gid(e["host"])
            if x: by[x].append(e)
            else: unc.setdefault(e["host"], []).append(e)
        grp = Adw.PreferencesGroup(title="CAPABILITIES", description="On = allowed. Off = blocked.")
        mode = Adw.ComboRow(title="Hosts not listed below", subtitle="Learn allows and records them. Strict blocks them.", model=Gtk.StringList.new(["Learn (allow)", "Strict (block)"]))
        mode.set_selected(0 if pol["default"] == "allow" else 1)
        mode.connect("notify::selected", lambda r, _: self.post("/api/default", {"action": "allow" if r.get_selected() == 0 else "block"}) if (r.get_selected() == 0) != (pol["default"] == "allow") else None)
        grp.add(mode)
        for g in pol["groups"]:
            evs = by[g["id"]]; att = len([e for e in evs if e["action"] == "block"])
            sub = g["desc"] + "\n" + ", ".join(g["patterns"][:4]) + (f"\n{len(evs)} connections · {fmt_bytes(sum((e.get('up',0) or 0) + (e.get('down',0) or 0) for e in evs))}" + (f" · {att} blocked" if att else "") if evs else "\nno traffic yet")
            r = Adw.SwitchRow(title=GLib.markup_escape_text(g["name"]), subtitle=GLib.markup_escape_text(sub), subtitle_lines=4)
            r.set_active(g["action"] == "allow"); r.add_suffix(pill(g["tag"], "warn" if g.get("essential") else "info"))
            r._gid, r._ess, r._act = g["id"], g.get("essential"), g["action"]
            r.connect("notify::active", self.on_group_toggle); grp.add(r)
        b.append(grp)
        ug = Adw.PreferencesGroup(title="UNCLASSIFIED HOSTS", description="Contacted by Claude, claimed by no capability.")
        custom = {c["pattern"]: c["action"] for c in pol["custom"]}
        for h, evs in unc.items():
            cur = custom.get(h.lower()); act = cur or pol["default"]
            r = Adw.ActionRow(title=GLib.markup_escape_text(h), subtitle=f"{len(evs)} connections" + (" · your rule" if cur else ""))
            for lab, a in (("Allow", "allow"), ("Block", "block")):
                bt = Gtk.Button(label=lab, valign=Gtk.Align.CENTER); bt.add_css_class("flat" if act != a else ("suggested-action" if a == "allow" else "destructive-action"))
                bt.connect("clicked", lambda _b, h=h, a=a: self.post("/api/custom", {"pattern": h, "action": a})); r.add_suffix(bt)
            ug.add(r)
        if not unc: ug.add(Adw.ActionRow(title="Nothing unclassified", subtitle="Every host seen so far belongs to a capability above."))
        b.append(ug)
        lg = Adw.PreferencesGroup(title="LIVE CONNECTIONS", description=f"last {min(40, len(ev))} of {len(ev)}")
        for e in reversed(ev[-40:]):
            r = Adw.ActionRow(title=GLib.markup_escape_text(e["host"]), subtitle=GLib.markup_escape_text(f"{time.strftime('%H:%M:%S', time.localtime(e['ts']))} · {e.get('proc','?')[:40]} · ↑ {fmt_bytes(e.get('up',0) or 0)} ↓ {fmt_bytes(e.get('down',0) or 0)}"))
            r.add_suffix(pill("blocked" if e["action"] == "block" else "allowed", "high" if e["action"] == "block" else "ok")); lg.add(r)
        if not ev: lg.add(Adw.ActionRow(title="No connections recorded yet", subtitle="Traffic appears once Claude is started inside the guard."))
        b.append(lg)

    def on_group_toggle(self, row, _):
        want = "allow" if row.get_active() else "block"
        if want == row._act: return
        if want == "block" and row._ess:
            d = Adw.AlertDialog(heading="Block Claude core?", body="This stops Claude Desktop working: chat, sign-in and the API all use these hosts.")
            d.add_response("cancel", "Cancel"); d.add_response("go", "Block anyway"); d.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)
            def resp(dlg, r, row=row):
                if r == "go": self.post("/api/group", {"id": row._gid, "action": "block"})
                else: row.set_active(True)
            d.connect("response", resp); d.present(self); return
        self.post("/api/group", {"id": row._gid, "action": want})

    # ================= PROTECTION
    def update_protection(self, d, s):
        g, fw, pol = d["guard"], d["firewall"], s["policy"]
        key = (g, {k: v for k, v in fw.items() if k not in ("drops_bytes", "drops", "drops_packets")}, pol["sandbox"], pol.get("firewall"))
        if not self.changed("prot", key): return
        b = self.pages["protection"]; self.clear(b)
        b.append(lbl("Four layers, each read back from the running system rather than from settings.", "sub", wrap=True))
        lay = Adw.PreferencesGroup(title="LAYERS")
        def row(title, sub, ok, na=False):
            r = Adw.ActionRow(title=title, subtitle=GLib.markup_escape_text(sub), subtitle_lines=3); r.add_suffix(pill("n/a" if na else "active" if ok else "inactive", "off" if na else "ok" if ok else "high")); lay.add(r)
        run = g.get("running")
        row("Proxy routing", "Claude's connections go to 127.0.0.1:8899 where they are logged and filtered. Verified from the process command line.", g.get("proxied"), not run)
        row("Egress firewall", "nftables drops every packet from Claude's process scope except loopback, so anything that ignores the proxy fails closed. Verified by reading the rule back from the kernel.", fw.get("active") and g.get("in_scope"), not run)
        row("Identity mask", "Claude reads a different /etc/machine-id and hostname than your real ones. Verified from the process mount namespace.", g.get("sandboxed") and g.get("fake_machine_id"), not run)
        row("Process scope", "Claude runs in its own systemd scope so the firewall can single it out without touching anything else on your machine.", g.get("in_scope"), not run)
        b.append(lay)

        fg = Adw.PreferencesGroup(title="FIREWALL", description="Needs Claude to be running inside the guard's scope.")
        sw = Adw.SwitchRow(title="Block direct internet access", subtitle="Only loopback and the proxy. Ports you allow below are the exception.")
        sw.set_active(bool(fw.get("active")))
        def on_fw(r, _):
            if r.get_active() == bool(fw.get("active")): return
            self.post("/api/firewall", {"action": "enable" if r.get_active() else "disable"}, lambda res: self.toast.add_toast(Adw.Toast(title="Firewall updated")))
        sw.connect("notify::active", on_fw); fg.add(sw)
        if fw.get("active"):
            fg.add(Adw.ActionRow(title="Dropped so far", subtitle=f"{fw.get('drops_packets',0)} packets · {fmt_bytes(fw.get('drops_bytes',0))}"))
        b.append(fg)
        pg = Adw.PreferencesGroup(title="ALLOWED WITHOUT THE PROXY", description="Raw ports an agent may reach directly, for things an HTTP proxy cannot carry. Turning any on also allows DNS lookups.")
        names = {"22": "SSH and git over SSH", "5432": "PostgreSQL", "3306": "MySQL", "6379": "Redis", "27017": "MongoDB"}
        for port, on in pol.get("firewall", {}).get("allow_ports", {}).items():
            r = Adw.SwitchRow(title=f"Port {port}", subtitle=names.get(port, "")); r.set_active(bool(on))
            r.connect("notify::active", lambda rr, _, port=port, on=on: rr.get_active() != bool(on) and self.post("/api/fwport", {"port": port, "on": rr.get_active()}))
            pg.add(r)
        b.append(pg)
        if fw.get("active") and fw.get("drops"):
            dg = Adw.PreferencesGroup(title="REFUSED DESTINATIONS", description="Things Claude tried to reach directly.")
            seen = {}
            for x in fw["drops"]: seen[(x["dst"], x["proto"], x["port"])] = seen.get((x["dst"], x["proto"], x["port"]), 0) + 1
            for (dst, proto, port), n in list(seen.items())[:10]: dg.add(Adw.ActionRow(title=GLib.markup_escape_text(f"{dst}:{port or '-'}"), subtitle=f"{proto} · {n}×"))
            b.append(dg)
        if fw.get("active"):
            b.append(lbl("RULES IN THE KERNEL", "section")); rb = lbl(fw.get("rules", "").strip(), "rulebox", sel=True); b.append(rb)

        lp = Adw.PreferencesGroup(title="LAUNCH PROTECTIONS", description="Applied each time Claude is started by the guard. Changes take effect on the next restart.")
        sb = pol["sandbox"]
        def swrow(title, sub, key, on, dirn=None):
            r = Adw.SwitchRow(title=title, subtitle=sub); r.set_active(on)
            r.connect("notify::active", lambda rr, _: rr.get_active() != on and self.post("/api/sandbox", {"key": key, "value": rr.get_active(), "dir": dirn})); lp.add(r)
        swrow("Fake machine ID", "Hides the device fingerprint derived from /etc/machine-id. Claude will see a new device.", "machine_id", sb["machine_id"])
        swrow("Fake hostname", "Claude sees 'guarded-host'.", "hostname", sb["hostname"])
        nice = {".gnupg": "GnuPG keys", ".aws": "AWS credentials", ".config/gcloud": "Google Cloud credentials", ".azure": "Azure credentials", ".kube": "Kubernetes config", ".docker": "Docker config", ".netrc": "Stored logins", ".ssh": "SSH keys. Hiding breaks git over ssh inside Claude Code."}
        for dn, on in sb["hide"].items(): swrow(f"Hide ~/{dn}", nice.get(dn, ""), "hide", on, dn)
        b.append(lp)
        lim = Adw.PreferencesGroup(title="WHAT THIS DOES NOT COVER")
        for t, s2 in (("Encrypted content", "Only destination hostnames are visible, never what is sent. Two things on one host (for example crash reports and chat on claude.ai) cannot be separated."),
                      ("Claude's own permission prompts", "Files, shell and screen access that Claude grants to its apps happen inside Claude. Review those in Claude."),
                      ("Processes outside Claude's scope", "Containers started through the Docker daemon run outside it, so a docker run from an agent is not firewalled."),
                      ("Your SSH agent", "Agents inherit SSH_AUTH_SOCK and can use loaded keys. Unset it for Claude or hide ~/.ssh and the agent socket if that is a concern.")):
            lim.add(Adw.ActionRow(title=t, subtitle=s2, subtitle_lines=0))
        b.append(lim)


class App(Adw.Application):
    def __init__(self, screenshot=None, page="overview", selftest=False):
        from gi.repository import Gio
        super().__init__(application_id="dev.declaude.App",
                         flags=Gio.ApplicationFlags.NON_UNIQUE if (screenshot or selftest) else Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.screenshot, self.page, self.selftest = screenshot, page, selftest

    def do_activate(self):
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        css = Gtk.CssProvider(); css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Gtk.Window.set_default_icon_name("dev.declaude.App")
        win = Win(self, self.page); win.present()
        if self.screenshot:
            GLib.timeout_add(7000, self.shoot, win)
        if self.selftest:
            GLib.timeout_add(9000, self.run_selftest, win)

    def run_selftest(self, win):
        """Click every control on every page against the DEMO daemon, auto-accepting confirm dialogs.
        Python exceptions inside GTK callbacks are printed to stderr by PyGObject; the caller greps for them."""
        ManageUI.confirm = lambda self_, heading, body, label, on_yes, destructive=True: on_yes()
        def walk(w):
            c = w.get_first_child()
            while c:
                yield c
                yield from walk(c)
                c = c.get_next_sibling()
        tot = {"buttons": 0, "switches": 0, "combos": 0, "entries": 0}
        win.advanced = True                                    # advanced groups are hidden by default; cover them too
        for k in ("perms", "brain", "instr", "ext"): win.sig.pop(k, None)
        if win.mg: win.update_manage(win.mg)
        for pid, _, _ in PAGES:
            win.go_page(pid)
            if pid == "resources":
                win.tv.get_selection().select_path(Gtk.TreePath.new_first())
            for w in list(walk(win.page_scroller[pid])):
                try:
                    if isinstance(w, Adw.SwitchRow):
                        w.set_active(not w.get_active()); tot["switches"] += 1
                    elif isinstance(w, Adw.ComboRow):
                        n = w.get_model().get_n_items(); w.set_selected((w.get_selected() + 1) % n); tot["combos"] += 1
                    elif isinstance(w, Adw.EntryRow):
                        w.set_text("Bash(ls:*)"); w.emit("apply"); tot["entries"] += 1
                    elif isinstance(w, Gtk.MenuButton):
                        # every (i) button must carry a real explanation; opening is proven by the real-click test below
                        pop = w.get_popover(); lab = pop.get_child() if pop else None
                        assert isinstance(lab, Gtk.Label) and len(lab.get_label()) > 30, "info popover has no real explanation"
                        tot["popovers"] = tot.get("popovers", 0) + 1
                    elif isinstance(w, Gtk.Button) and not isinstance(w.get_parent(), Gtk.MenuButton) and w.get_sensitive() and w.get_mapped() is not None:
                        w.emit("clicked"); tot["buttons"] += 1
                except Exception as e:
                    print(f"SELFTEST-ERROR on {pid}: {type(w).__name__}: {e}", file=sys.stderr, flush=True)
        print("SELFTEST-DONE", tot, flush=True)
        GLib.timeout_add(3500, self.run_clicktest, win)           # let the requests the synthetic clicks started finish first
        return False

    def run_clicktest(self, win):
        """A REAL pointer click through the X server (xdotool), not a synthetic signal: does an (i) button open its popover,
        and does Escape close it? Only meaningful on a virtual display, so it is skipped when xdotool is missing."""
        import shutil, subprocess
        def finish(msg):
            print("CLICKTEST", msg, flush=True); GLib.timeout_add(800, lambda: (self.quit(), False)[1]); return False
        if not shutil.which("xdotool") or os.environ.get("WAYLAND_DISPLAY"):
            return finish("skipped")
        win.go_page("permissions")
        while win.get_visible_dialog() is not None:          # the synthetic clicks above opened dialogs; a modal one blocks real clicks
            win.get_visible_dialog().force_close()
        def walk(w):
            c = w.get_first_child()
            while c:
                yield c; yield from walk(c); c = c.get_next_sibling()
        def step():
            while win.get_visible_dialog() is not None:      # replies to earlier requests open viewer dialogs late: close them right before clicking
                win.get_visible_dialog().force_close()
            btn = next((w for w in walk(win.page_scroller["permissions"]) if isinstance(w, Gtk.MenuButton) and w.get_mapped()), None)
            if btn is None: return finish("no info button found on the page")
            ok, pt = btn.compute_point(win, Graphene.Point().init(btn.get_width() / 2, btn.get_height() / 2))
            g = subprocess.run("xdotool search --onlyvisible --name DeClaude | head -1 | xargs xdotool getwindowgeometry --shell", shell=True, capture_output=True, text=True).stdout
            geo = dict(l.split("=") for l in g.split() if "=" in l)
            x, y = int(geo.get("X", 0)) + int(pt.x), int(geo.get("Y", 0)) + int(pt.y)
            if os.environ.get("DC_DEBUG_CLICK"):
                hit = win.pick(pt.x, pt.y, Gtk.PickFlags.DEFAULT)
                chain = []; w = hit
                while w is not None and len(chain) < 7: chain.append(type(w).__name__); w = w.get_parent()
                print(f"[click] widget under the point: {' < '.join(chain)} | visible dialog now: {win.get_visible_dialog()} | stack visible section: {win.stack.get_visible_child_name()} | page: {win.sections['control'].get_visible_child_name()} | is btn mapped/visible: {btn.get_mapped()}/{btn.is_visible()}", flush=True)
                print(f"[click] button {btn.get_width()}x{btn.get_height()} at window ({pt.x:.0f},{pt.y:.0f}) | window geometry {geo} | screen target ({x},{y}) | mapped={btn.get_mapped()} sensitive={btn.get_sensitive()}", flush=True)
            subprocess.run("xdotool search --onlyvisible --name DeClaude | head -1 | xargs xdotool windowfocus", shell=True)    # no window manager here: give it focus like a desktop would
            subprocess.run(["xdotool", "mousemove", str(x), str(y)]); GLib.timeout_add(350, clicked, btn, x, y); return False
        def clicked(btn, x, y):
            if os.environ.get("DC_DEBUG_CLICK"):
                print("[click] pointer is at", subprocess.run(["xdotool", "getmouselocation"], capture_output=True, text=True).stdout.strip(), flush=True)
                subprocess.run("import -window root /tmp/click-before.png", shell=True)
            subprocess.run(["xdotool", "click", "1"]); GLib.timeout_add(700, check_open, btn); return False
        def check_open(btn):
            opened = btn.get_popover().is_visible()
            subprocess.run(["xdotool", "key", "Escape"]); GLib.timeout_add(500, check_closed, btn, opened); return False
        def check_closed(btn, opened):
            closed = not btn.get_popover().is_visible()
            return finish(f"real click opened the popover: {opened} | Escape closed it: {closed}")
        GLib.timeout_add(700, step)
        return False

    def shoot(self, win, tries=0):
        w, h = win.get_width(), win.get_height()
        p = Gtk.WidgetPaintable.new(win); snap = Gtk.Snapshot(); p.snapshot(snap, w, h)
        node = snap.to_node()
        rend = win.get_native().get_renderer() if win.get_native() else None
        if os.environ.get("DC_DEBUG_SHOT"):
            print(f"[shoot try {tries}] size={w}x{h} node={'yes' if node else 'None'} renderer={'yes' if rend else 'None'} mapped={win.get_mapped()} visible={win.is_visible()}", file=sys.stderr, flush=True)
        if node is None or rend is None:            # no frame drawn yet: try again shortly
            if tries < 10:
                GLib.timeout_add(700, self.shoot, win, tries + 1)
            else:
                print("screenshot failed: window never produced a frame", file=sys.stderr); self.quit()
            return False
        rend.render_texture(node, None).save_to_png(self.screenshot)
        print("screenshot", self.screenshot, w, h, flush=True); self.quit(); return False


def main(screenshot=None, page="overview", selftest=False):
    if not ensure_daemon():
        print("could not start the guard daemon", file=sys.stderr); return 1
    return App(screenshot, page, selftest).run([])
