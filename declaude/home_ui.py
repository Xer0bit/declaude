"""Home: the recommendations that turn what DeClaude knows into things you can do with one press."""
import json, threading, time
from . import advice as ADV
from .ui_common import Adw, GLib, Gtk, api, esc, lbl, text_btn, icon_btn

SEV_ICON = {"high": "dialog-warning-symbolic", "medium": "dialog-information-symbolic", "low": "emblem-system-symbolic", "info": "dialog-information-symbolic"}
SEV_WORD = {"high": "Important", "medium": "Worth doing", "low": "Optional", "info": "For your information"}
SNOOZE_DAYS = 7


class HomeUI:
    """Mixin for the main window. Expects: self.data, self.state, self.changed(), self.clear(), self.toast, self.confirm_restart(), self.go_page()."""
    show_all_recs = False

    # ------------------------------------------------------------------ small persistent UI preferences
    def ui_load(self):
        from .ui_common import load_ui
        self.ui = load_ui()
        self.advanced = bool(self.ui.get("advanced"))

    def ui_save(self):
        from .ui_common import save_ui
        save_ui(self.ui)

    def set_advanced(self, on):
        self.advanced = bool(on); self.ui["advanced"] = self.advanced; self.ui_save()
        for k in ("perms", "brain", "instr", "ext"):
            self.sig.pop(k, None)
        self.force_mg = True; self.wake.set()

    def dismissed(self):
        now = time.time()
        return {k for k, t in (self.ui.get("dismissed") or {}).items() if now - t < SNOOZE_DAYS * 86400}

    def unsnooze_all(self):
        self.ui["dismissed"] = {}; self.ui_save(); self.sig.pop("recs", None); self.update_recs(self.mg)

    def snooze(self, rid):
        self.ui.setdefault("dismissed", {})[rid] = time.time(); self.ui_save()
        self.sig.pop("recs", None); self.update_recs(self.mg)

    # ------------------------------------------------------------------ running what a card says
    def run_actions(self, actions, done_msg="Done"):
        """Run a card's steps in order. A restart is always confirmed; a goto just opens the page."""
        def work():
            try:
                for a in actions:
                    if "post" in a:
                        api(a["post"], a["body"], timeout=60)
                    elif "restart" in a:
                        GLib.idle_add(lambda: self.confirm_restart() or False); return
                    elif "goto" in a:
                        GLib.idle_add(lambda a=a: self.go_page(a["goto"]) or False); return
                GLib.idle_add(lambda: (self.toast.add_toast(Adw.Toast(title=done_msg)), self._poke()) and False)
            except Exception as e:
                GLib.idle_add(lambda e=e: self.toast.add_toast(Adw.Toast(title=f"That did not work: {e}")) or False)
        threading.Thread(target=work, daemon=True).start()

    def _poke(self):
        for k in ("recs", "perms", "instr", "ext", "own", "brain", "scope"):
            self.sig.pop(k, None)
        self.force_mg = True; self.wake.set()

    # ------------------------------------------------------------------ the recommendation cards
    def update_recs(self, mg):
        if not mg or not self.data or not hasattr(self, "rec_box"):
            return
        items = ADV.recommend(self.data, mg, self.state)
        hide = self.dismissed()
        shown = [a for a in items if a["id"] not in hide]
        self._recs_shown = shown
        n_hidden = len(items) - len(shown)
        key = ([(a["id"], a["title"], a["label"]) for a in shown], self.show_all_recs, n_hidden)
        if not self.changed("recs", key):
            return
        important = len([a for a in shown if a["sev"] in ("high", "medium")])
        bd = self.badges.get("home")
        if bd is not None:
            bd.set_visible(important > 0); bd.set_label(str(important)); bd.remove_css_class("info"); bd.add_css_class("high")
        self.clear(self.rec_box)
        g = Adw.PreferencesGroup(title="RECOMMENDED FOR YOU", description="Things worth doing, most important first. Each one says what it will change.")
        batch = ADV.one_click_batch(shown)
        if len(batch) >= 2:
            r = Adw.ActionRow(title=f"Apply all {len(batch)} recommended changes", subtitle="You choose which ones on the next screen. Nothing changes until you confirm.")
            r.add_suffix(text_btn("Review and apply…", lambda b=batch: self.apply_all_dialog(b))); g.add(r)
        if not shown:
            r = Adw.ActionRow(title="You're all set", subtitle="Nothing needs your attention right now." + (f" {n_hidden} suggestion{'s' if n_hidden != 1 else ''} snoozed." if n_hidden else ""))
            r.add_prefix(Gtk.Image.new_from_icon_name("object-select-symbolic"))
            if n_hidden: r.add_suffix(text_btn("Show them again", self.unsnooze_all))
            g.add(r)
        limit = len(shown) if self.show_all_recs else 4
        for a in shown[:limit]:
            r = Adw.ActionRow(title=esc(a["title"]), subtitle=esc(a["why"]), title_lines=2, subtitle_lines=4)
            im = Gtk.Image.new_from_icon_name(SEV_ICON[a["sev"]]); im.add_css_class(f"sev-{a['sev']}"); r.add_prefix(im)
            r.add_suffix(icon_btn("window-close-symbolic", f"Not now. Hide for {SNOOZE_DAYS} days.", lambda a=a: self.snooze(a["id"])))
            primary = "suggested-action" if a["one_click"] and a["sev"] == "high" else None       # only the serious ones shout
            r.add_suffix(text_btn(a["label"], lambda a=a: self.run_card(a), primary)); g.add(r)
        if shown and n_hidden:
            tail = Adw.ActionRow(title=f"{n_hidden} snoozed suggestion{'s' if n_hidden != 1 else ''}"); tail.add_suffix(text_btn("Show them again", self.unsnooze_all)); g.add(tail)
        if len(shown) > 4:
            more = Adw.ActionRow(title=("Show fewer" if self.show_all_recs else f"Show {len(shown) - 4} more"))
            more.set_activatable(True); more.add_suffix(Gtk.Image.new_from_icon_name("pan-down-symbolic" if not self.show_all_recs else "pan-up-symbolic"))
            more.connect("activated", lambda *_: (setattr(self, "show_all_recs", not self.show_all_recs), self.sig.pop("recs", None), self.update_recs(self.mg))); g.add(more)
        self.rec_box.append(g)

    def run_card(self, a):
        """One card's button. Anything that changes things asks first; restart and navigation have their own handling."""
        acts = a["actions"]
        if any("restart" in x or "goto" in x for x in acts) or not a["one_click"]:
            return self.run_actions(acts)
        self.confirm(a["title"], f"{a['why']}\n\nPressing “{a['label']}” will make this change now. You can undo it later from the page it belongs to.", a["label"],
                     lambda: self.run_actions(acts, "Done. " + a["title"]), destructive=False)

    def apply_all_dialog(self, batch):
        d = Adw.Dialog(title="Apply recommended changes", content_width=560, content_height=520)
        tb = Adw.ToolbarView(); hb = Adw.HeaderBar(); tb.add_top_bar(hb)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=14, margin_bottom=18, margin_start=18, margin_end=18)
        box.append(lbl("Untick anything you do not want. Each change can be undone from its own page.", "sub", wrap=True))
        g = Adw.PreferencesGroup(); checks = []
        for a in batch:
            r = Adw.ActionRow(title=esc(a["title"]), subtitle=esc(a["why"]), subtitle_lines=3, title_lines=2)
            cb = Gtk.CheckButton(active=True, valign=Gtk.Align.CENTER); r.add_prefix(cb); r.set_activatable_widget(cb); g.add(r); checks.append((cb, a))
        box.append(g)
        def go():
            acts = [x for cb, a in checks if cb.get_active() for x in a["actions"]]
            d.close()
            if acts: self.run_actions(acts, f"Applied {sum(1 for cb, _ in checks if cb.get_active())} changes")
        hb.pack_end(text_btn("Apply", go, "suggested-action"))
        sc = Gtk.ScrolledWindow(vexpand=True); sc.set_child(box); tb.set_content(sc); d.set_child(tb); d.present(self)
