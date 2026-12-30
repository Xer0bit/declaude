"""declaude CLI.

  declaude serve                 start proxy (8899) + dashboard (8898)
  declaude run [--sandbox]       launch Claude Desktop through the proxy
"""
import argparse, os, subprocess, sys, time, urllib.request
from . import __version__
from .policy import Policy
from . import sandbox


def daemon_up(ui_port=8898, timeout=1.5):
    try:
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{ui_port}/api/state", headers={"X-Guard": "1"}), timeout=timeout).read(1)
        return True
    except Exception:
        return False


def ensure_daemon(ui_port=8898, wait=10.0, spawn=None):
    """Start the daemon if it is not running (the proxy that guards Claude lives in it), and wait until it answers.
    `declaude run` needs it, and someone who just installed the package may not have enabled the login service."""
    if daemon_up(ui_port):
        return True
    (spawn or _spawn_daemon)()
    end = time.time() + wait
    while time.time() < end:
        if daemon_up(ui_port, timeout=1):
            return True
        time.sleep(0.25)
    return False


def _spawn_daemon():
    pkg_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.Popen([sys.executable, "-m", "declaude.cli", "serve"], start_new_session=True, cwd=pkg_parent,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def cmd_serve(a):
    from .daemon import Daemon
    Daemon(a.proxy_port, a.ui_port, demo=a.demo).run()


def cmd_run(a):
    """Start Claude Desktop inside the guard (scope + proxy + firewall + sandbox). Quit Claude first."""
    from . import manage
    if not ensure_daemon():
        sys.exit("declaude: the daemon did not start; try `declaude serve` in a terminal to see why")
    print("declaude: applied queued changes:", manage.apply_pending()) if (manage.pending()["clear"] or manage.pending()["prefs"]) else None
    if sys.platform == "darwin":
        from . import macos
        if not macos.daemon_up(a.proxy_port):
            sys.exit("declaude: daemon is not running. Start it with install.sh or 'launchctl bootstrap gui/$(id -u) "
                     "~/Library/LaunchAgents/dev.declaude.daemon.plist', or run 'declaude serve'.")
        sb = Policy().snapshot()["sandbox"]
        hide = a.hide or [d for d, on in sb["hide"].items() if on]
        fake = None
        if getattr(a, "fake_id", False):
            f = {}
            if sb.get("machine_id", True):
                f["machine_id"] = macos.fake_machine_id()
            if sb.get("hostname", True):
                f["hostname"] = a.fake_hostname
            fake = f or None
        sys.exit(macos.launch(a.proxy_port, hide, sandbox=bool(a.sandbox and not a.no_sandbox and hide),
                              extra_args=a.args, fake=fake).wait())
    if getattr(a, "fake_id", False):
        sys.exit("declaude: --fake-id is macOS-only")
    sb = Policy().snapshot()["sandbox"]
    hide = a.hide or [d for d, on in sb["hide"].items() if on]
    if a.no_firewall or a.user_data_dir:
        sys.exit(sandbox.run(f"127.0.0.1:{a.proxy_port}", a.sandbox, hide,
                             (a.fake_hostname if sb["hostname"] else None), a.args, a.user_data_dir, fake_id=sb["machine_id"]))
    sandbox.launch_guarded(a.proxy_port, a.sandbox, hide, (a.fake_hostname if sb["hostname"] else None),
                           sb["machine_id"], True, a.args)
    print("declaude: Claude started inside the guard (scope declaude-claude, firewall loaded)")


def cmd_app(a):
    from .app import main as app_main
    sys.exit(app_main(a.screenshot, a.page, a.selftest))


def main():
    ap = argparse.ArgumentParser(prog="declaude")
    ap.add_argument("--version", action="version", version=f"declaude {__version__}")
    ap.add_argument("--proxy-port", type=int, default=8899)
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("serve"); s.add_argument("--ui-port", type=int, default=8898); s.add_argument("--demo", action="store_true", help="serve fictional data (no /proc, no firewall)"); s.set_defaults(f=cmd_serve)
    r = sp.add_parser("run")
    r.add_argument("--sandbox", action="store_true", help="Linux: namespace sandbox (fake machine-id/hostname, hide secret dirs); macOS: opt-in sandbox-exec folder hiding (disables Chromium's sandbox)")
    r.add_argument("--hide", action="append", help="extra $HOME-relative dir to hide (repeatable)")
    r.add_argument("--fake-hostname", default="guarded-host")
    r.add_argument("--user-data-dir", help="separate Electron profile (testing)")
    r.add_argument("--no-firewall", action="store_true", help="skip the egress firewall (proxy only)")
    r.add_argument("--no-sandbox", action="store_true", help="macOS: skip sandbox-exec secret-folder hiding")
    r.add_argument("--fake-id", action="store_true", help="macOS: run a re-signed Claude copy with a fake machine ID/hostname (per policy; needs clang, ~730 MB copy, one keychain prompt)")
    r.add_argument("args", nargs="*"); r.set_defaults(f=cmd_run)
    g = sp.add_parser("app"); g.add_argument("--screenshot"); g.add_argument("--page", default="overview"); g.add_argument("--selftest", action="store_true"); g.set_defaults(f=cmd_app)
    a = ap.parse_args(); a.f(a)


if __name__ == "__main__":
    main()
