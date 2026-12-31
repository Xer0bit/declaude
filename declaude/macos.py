"""macOS platform layer: paths, Trash, sandbox-exec profile, guarded launch, daemon probe."""
import json, os, plistlib, secrets, shutil, socket, subprocess, sys, time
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


def fake_app_path():
    return CONF_DIR / "Claude-fake.app"


def fake_machine_id():
    """Persistent fake machine id (same file as the Linux sandbox's fake /etc/machine-id)."""
    p = CONF_DIR / "fake-machine-id"
    try:
        v = p.read_text().strip()
        if v:
            return v
    except OSError:
        pass
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    v = secrets.token_hex(16)
    p.write_text(v + "\n")
    p.chmod(0o600)
    return v


def _app_version(app):
    try:
        with open(app / "Contents" / "Info.plist", "rb") as f:
            return plistlib.load(f).get("CFBundleShortVersionString", "")
    except Exception:
        return ""


def prepare_fake_app():
    """Copy Claude.app and ad-hoc re-sign it (hardened runtime off) so the hook dylibs can be injected.
    The copy is reused while the source app's version and executable mtime are unchanged."""
    src = claude_app()
    dst = fake_app_path()
    exe = src / "Contents" / "MacOS" / "Claude"
    if not exe.is_file():
        raise RuntimeError(f"Claude Desktop not found at {src}")
    mark = {"src": str(src), "version": _app_version(src), "mtime_ns": exe.stat().st_mtime_ns}
    try:
        cached = dst.is_dir() and json.loads((CONF_DIR / "fake-app.json").read_text()) == mark
    except Exception:
        cached = False
    if cached:
        return dst
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONF_DIR / "Claude-fake.tmp.app"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        subprocess.run(["ditto", str(src), str(tmp)], check=True, capture_output=True, text=True)
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(tmp)], check=True, capture_output=True, text=True)
        shutil.rmtree(dst, ignore_errors=True)
        tmp.rename(dst)
        (CONF_DIR / "fake-app.json").write_text(json.dumps(mark))
    except Exception as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError(f"could not prepare the re-signed Claude copy: {e}")
    return dst


def ensure_hooks(hostname=False):
    """Compile the IOKit / gethostname hook dylibs with clang if missing or stale."""
    src_dir = Path(__file__).resolve().parent.parent / "native"
    out_dir = CONF_DIR / "native"
    out_dir.mkdir(parents=True, exist_ok=True)
    hooks = []
    for name in (["fakeid"] + (["gethost"] if hostname else [])):
        src = src_dir / f"{name}.c"
        dst = out_dir / f"{name}.dylib"
        stale = (not dst.exists()) or dst.stat().st_mtime_ns < src.stat().st_mtime_ns
        if stale:
            r = subprocess.run(["clang", "-dynamiclib", "-O2", "-o", str(dst), str(src),
                                "-framework", "CoreFoundation", "-framework", "IOKit"],
                               capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(f"could not compile {name} hook (clang needed): {r.stderr.strip()[:200]}")
        hooks.append(dst)
    return hooks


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
        if rp == home or not rp.is_relative_to(home) or not rp.exists():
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


def build_launch(proxy_port, hide_dirs, sandbox, extra_args=(), fake=None):
    url = f"http://127.0.0.1:{proxy_port}"
    env = os.environ.copy()
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY"):
        env[k] = url
    env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1,::1"
    env["NODE_USE_ENV_PROXY"] = "1"
    binary = claude_binary()
    if fake:
        binary = fake_app_path() / "Contents" / "MacOS" / "Claude"
        hooks = ensure_hooks(hostname=bool(fake.get("hostname")))
        env["DYLD_INSERT_LIBRARIES"] = ":".join(str(h) for h in hooks)
        if fake.get("machine_id"):
            env["DECLAUDE_FAKE_MACHINE_ID"] = fake["machine_id"]
        if fake.get("hostname"):
            env["DECLAUDE_FAKE_HOSTNAME"] = fake["hostname"]
    argv = [str(binary)] + (["--no-sandbox"] if sandbox else []) + \
        [f"--proxy-server={url}", "--proxy-bypass-list=<-loopback>", *extra_args]
    if sandbox:
        # Chromium's own seatbelt sandbox cannot initialize inside sandbox-exec, so its renderer
        # sandbox is off in this mode (verified against Claude Desktop 20.3155.2).
        argv = ["/usr/bin/sandbox-exec", "-f", str(write_profile(hide_dirs)), *argv]
    return argv, env


def record_launch(pid, start, sandboxed, fake_machine_id=False, fake_hostname=False):
    """Remember which pid/start we started and how (sandbox-exec execs in place, so the running
    image is Claude itself and cannot be recognised by its exe path)."""
    try:
        CONF_DIR.mkdir(parents=True, exist_ok=True)
        (CONF_DIR / "last-launch.json").write_text(json.dumps({
            "pid": pid, "start": start, "sandboxed": bool(sandboxed),
            "fake_machine_id": bool(fake_machine_id), "fake_hostname": bool(fake_hostname)}))
    except OSError:
        pass


def last_launch():
    try:
        return json.loads((CONF_DIR / "last-launch.json").read_text())
    except Exception:
        return {}


def launch(proxy_port, hide_dirs, sandbox, extra_args=(), env_extra=None, fake=None):
    # env_extra is accepted for signature parity with Linux and ignored: the Mac launch needs no
    # display variables, and the API must not inject environment into Claude.
    argv, env = build_launch(proxy_port, hide_dirs, sandbox, extra_args, fake)
    p = subprocess.Popen(argv, env=env, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    start = None
    try:
        from . import libproc
        start = (libproc.bsdinfo(p.pid) or {}).get("start")
    except Exception:
        pass
    record_launch(p.pid, start, bool(sandbox),
                  bool(fake and fake.get("machine_id")), bool(fake and fake.get("hostname")))
    return p


def daemon_up(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False
