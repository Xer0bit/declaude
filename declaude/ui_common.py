"""Shared constants and small widgets/helpers for the DeClaude UI."""
import json, os, subprocess, sys, time, urllib.error, urllib.request
os.environ.setdefault("GSK_RENDERER", "gl")
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gtk  # noqa: E402

API = os.environ.get("DECLAUDE_API", "http://127.0.0.1:8898")
SESSION_ENV = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION")
HOME = os.path.expanduser("~")

# ------------------------------------------------------------------ api
def api(path, body=None, timeout=8):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"X-Guard": "1", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error") or str(e)
        except Exception:
            msg = str(e)
        raise RuntimeError(msg)


def ensure_daemon():
    if os.environ.get("DECLAUDE_API"):      # pointed at a specific daemon (demo mode): never spawn another
        return True
    try:
        api("/api/state", timeout=1.5)
        return True
    except Exception:
        pass
    subprocess.Popen([sys.executable, "-m", "declaude.cli", "serve"], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for _ in range(40):
        time.sleep(0.25)
        try:
            api("/api/state", timeout=1)
            return True
        except Exception:
            continue
    return False


def short(p):
    return (p or "").replace(HOME, "~")


def fmt_bytes(n):
    n = n or 0
    return f"{n} B" if n < 1024 else f"{n/1024:.1f} KB" if n < 1048576 else f"{n/1048576:.1f} MB" if n < 1073741824 else f"{n/1073741824:.2f} GB"


def fmt_dur(s):
    if s is None: return "-"
    s = int(s)
    return f"{s}s" if s < 90 else f"{s//60}m" if s < 5400 else f"{s//3600}h{(s%3600)//60:02d}"


def pill(text, kind):
    l = Gtk.Label(label=text.upper(), valign=Gtk.Align.CENTER)
    l.add_css_class("pill"); l.add_css_class(kind)
    return l


def lbl(text, *classes, xalign=0, wrap=False, sel=False):
    l = Gtk.Label(label=text, xalign=xalign, wrap=wrap, selectable=sel)
    for c in classes: l.add_css_class(c)
    return l


def tile(cap, big, sub=""):
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2); b.add_css_class("tile"); b.set_hexpand(True)
    b.append(lbl(cap.upper(), "cap"))
    big_l = lbl(big, "big"); b.append(big_l)
    sub_l = lbl(sub, "sub", wrap=True); b.append(sub_l)
    b.big, b.sub = big_l, sub_l
    return b


def page_scroller(child, clamp=980):
    c = Adw.Clamp(maximum_size=clamp, tightening_threshold=clamp - 100, margin_top=18, margin_bottom=28, margin_start=18, margin_end=18)
    c.set_child(child)
    s = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
    s.set_child(c)
    return s


def esc(t):
    return GLib.markup_escape_text(str(t if t is not None else ""))


def ago(ts):
    if not ts: return "never"
    s = max(0, time.time() - ts)
    return "just now" if s < 20 else f"{int(s)}s ago" if s < 90 else f"{int(s//60)}m ago" if s < 5400 else f"{int(s//3600)}h ago" if s < 172800 else f"{int(s//86400)}d ago"


def icon_btn(icon, tip, cb, css="flat"):
    b = Gtk.Button.new_from_icon_name(icon); b.set_tooltip_text(tip); b.set_valign(Gtk.Align.CENTER)
    if css: b.add_css_class(css)
    b.connect("clicked", lambda *_: cb()); return b


def text_btn(label, cb, css=None):
    b = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
    if css: b.add_css_class(css)
    b.connect("clicked", lambda *_: cb()); return b


