"""macOS platform layer: paths, Trash, sandbox-exec profile, guarded launch, daemon probe."""
import json, os, shutil, socket, subprocess, sys, time
from pathlib import Path
from .policy import CONF_DIR

IS_MAC = sys.platform == "darwin"
HOME = Path.home()
TRASH_DIR = HOME / ".Trash"


def claude_app():
    return Path(os.environ.get("DECLAUDE_CLAUDE_APP", "/Applications/Claude.app"))


def claude_binary():
    return claude_app() / "Contents/MacOS/Claude"


def logs_dir():
    return HOME / "Library/Logs/Claude"


def trash(path):
    """Move into the user's Trash without overwriting. Raises rather than falling back to rm."""
    path = Path(path)
    TRASH_DIR.mkdir(parents=True, exist_ok=True)
    dest = TRASH_DIR / path.name
    if dest.exists():
        stamp = int(time.time())
        dest = TRASH_DIR / f"{path.name} {stamp}"
        n = 1
        while dest.exists():
            dest = TRASH_DIR / f"{path.name} {stamp}-{n}"; n += 1
    try:
        shutil.move(str(path), str(dest))
    except OSError as e:
        raise RuntimeError(f"cannot move to Trash: {e}")


def _hide_paths(hide_dirs):
    home = Path(HOME).resolve()
    out = []
    for rel in hide_dirs:
        try:
            rp = (home / rel).resolve()
        except OSError:
            continue
        if rp == home or not rp.is_relative_to(home) or not rp.is_dir():
            continue
        out.append(rp)
    return out


def sandbox_profile(hide_dirs):
    lines = ["(version 1)", "(allow default)"]
    for p in _hide_paths(hide_dirs):
        q = str(p).replace("\\", "\\\\").replace('"', '\\"')
        lines.append(f'(deny file-read* (subpath "{q}"))')
    return "\n".join(lines) + "\n"


def write_profile(hide_dirs):
    p = CONF_DIR / "sandbox-claude.sb"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(sandbox_profile(hide_dirs))
    p.chmod(0o600)
    return p


def build_launch(proxy_port, hide_dirs, sandbox, extra_args=()):
    url = f"http://127.0.0.1:{proxy_port}"
    env = os.environ.copy()
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY"):
        env[k] = url
    env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1,::1"
    env["NODE_USE_ENV_PROXY"] = "1"
    argv = [str(claude_binary())] + (["--no-sandbox"] if sandbox else []) + \
        [f"--proxy-server={url}", "--proxy-bypass-list=<-loopback>", *extra_args]
    if sandbox:
        # Chromium's own seatbelt sandbox cannot initialize inside sandbox-exec, so its renderer
        # sandbox is off in this mode (verified against Claude Desktop 20.3155.2).
        argv = ["/usr/bin/sandbox-exec", "-f", str(write_profile(hide_dirs)), *argv]
    return argv, env


def record_launch(pid, start, sandboxed):
    """Remember which pid/start we started and whether it was sandboxed (sandbox-exec execs in place,
    so the running image is Claude itself and cannot be recognised by its exe path)."""
    try:
        CONF_DIR.mkdir(parents=True, exist_ok=True)
        (CONF_DIR / "last-launch.json").write_text(json.dumps({"pid": pid, "start": start, "sandboxed": bool(sandboxed)}))
    except OSError:
        pass


def last_launch():
    try:
        return json.loads((CONF_DIR / "last-launch.json").read_text())
    except Exception:
        return {}


def launch(proxy_port, hide_dirs, sandbox, extra_args=(), env_extra=None):
    # env_extra is accepted for signature parity with Linux and ignored: the Mac launch needs no
    # display variables, and the API must not inject environment into Claude.
    argv, env = build_launch(proxy_port, hide_dirs, sandbox, extra_args)
    p = subprocess.Popen(argv, env=env, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    start = None
    try:
        from . import libproc
        start = (libproc.bsdinfo(p.pid) or {}).get("start")
    except Exception:
        pass
    record_launch(p.pid, start, bool(sandbox))
    return p


def daemon_up(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False
