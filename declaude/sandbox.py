"""Launch Claude Desktop through the guard proxy, optionally inside a user/mount/uts namespace.

What the sandbox actually changes (each item is something we saw Claude read in its code):
  - /etc/machine-id   -> a persistent *fake* id, so the "linked-computer" HMAC fingerprint is not your real one
  - hostname          -> fake (UTS namespace)
  - secret dirs       -> empty tmpfs overlays (ssh/gpg/cloud creds etc., configurable)
It does not hide /proc/meminfo, CPU count or your username; those are not worth faking here.
"""
import os, secrets, shlex, shutil, subprocess, sys
from pathlib import Path
from .policy import CONF_DIR

CLAUDE_BIN = "/usr/bin/claude-desktop"
HOME = Path.home()


def fake_machine_id():
    p = CONF_DIR / "fake-machine-id"
    if not p.exists():
        CONF_DIR.mkdir(parents=True, exist_ok=True)
        p.write_text(secrets.token_hex(16) + "\n")
        p.chmod(0o600)
    return p


def build_cmd(proxy, sandbox, hide, fake_host, extra_args, user_data_dir=None, fake_id=True):
    env = os.environ.copy()
    url = f"http://{proxy}"
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY"):
        env[k] = url
    env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1,::1"
    env["NODE_USE_ENV_PROXY"] = "1"   # Node >= 24: make fetch()/http honour HTTPS_PROXY in MCP servers and tools
    app = [CLAUDE_BIN, f"--proxy-server={url}", "--proxy-bypass-list=<-loopback>"]
    if user_data_dir:
        app.append(f"--user-data-dir={user_data_dir}")
    app += extra_args
    if not sandbox:
        return app, env
    if not shutil.which("unshare"):
        sys.exit("unshare not found (util-linux)")
    # Ubuntu's AppArmor profile for bwrap denies CAP_SYS_ADMIN to its children, which stops Chromium
    # from creating its own sandbox. Plain unshare is not confined, so: become root in a private
    # user+mount+uts namespace, set up the fakes, then drop back to our real uid in a nested userns.
    # Chromium's own userns sandbox stays ON (setuid helper can't work in a userns, hence the flag).
    app.insert(1, "--disable-setuid-sandbox")
    setup = []
    if fake_host:
        setup.append(f"hostname {shlex.quote(fake_host)}")
    if fake_id:
        setup.append(f"mount --bind {shlex.quote(str(fake_machine_id()))} /etc/machine-id")
    for rel in hide:
        if (HOME / rel).is_dir():
            setup.append(f"mount -t tmpfs -o size=1m tmpfs {shlex.quote(str(HOME / rel))}")
    uid, gid = os.getuid(), os.getgid()
    inner = f"exec unshare --user --map-user={uid} --map-group={gid} -- " + " ".join(shlex.quote(a) for a in app)
    script = " && ".join(setup + [inner])
    return ["unshare", "--user", "--map-root-user", "--mount", "--uts", "sh", "-c", script], env


def run(proxy, sandbox, hide, fake_host, extra_args, user_data_dir=None, wait=True, fake_id=True):
    cmd, env = build_cmd(proxy, sandbox, hide, fake_host, extra_args, user_data_dir, fake_id)
    print("guard: exec", " ".join(cmd), file=sys.stderr)
    p = subprocess.Popen(cmd, env=env, start_new_session=True)
    return p.wait() if wait else p


def launch_guarded(proxy_port, sandbox, hide, fake_host, fake_id, firewall=True, extra_args=(), user_data_dir=None, env_extra=None):
    """Start Claude inside the declaude scope, load the egress firewall for that cgroup, then let it run.
    The app is held at a barrier until the firewall is in place, so it never gets an unfiltered moment."""
    import time
    from . import firewall as fw
    cmd, env = build_cmd(f"127.0.0.1:{proxy_port}", sandbox, hide, fake_host, list(extra_args), user_data_dir, fake_id)
    ALLOWED = {"DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "XDG_SESSION_TYPE",
               "XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION"}
    env.update({k: v for k, v in (env_extra or {}).items() if k in ALLOWED and isinstance(v, str)})
    go = Path(f"/run/user/{os.getuid()}/declaude-go")
    go.unlink(missing_ok=True)
    gate = f'while [ ! -e {shlex.quote(str(go))} ]; do sleep 0.05; done; rm -f {shlex.quote(str(go))}; exec "$@"'
    full = ["systemd-run", "--user", "--scope", "--collect", "--quiet", "-u", fw.UNIT, "--", "sh", "-c", gate, "sh"] + cmd
    p = subprocess.Popen(full, env=env, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        if fw.scope_exists():
            break
        time.sleep(0.05)
    else:
        p.kill(); raise RuntimeError("scope did not appear")
    if firewall:
        try:
            from .policy import Policy
            fw.install(proxy_port=proxy_port, allow_ports=Policy().firewall_ports())
        except Exception:
            p.kill(); go.unlink(missing_ok=True); raise
    go.touch()
    return p
