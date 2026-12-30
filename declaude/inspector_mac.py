"""Read-only inspector for macOS: libproc + Claude's own config files. No root, no guessing.
Secret values are never returned: env vars and headers are reported by NAME only."""
import json, os, re, time, threading
from pathlib import Path
from . import libproc, macos

HOME = Path.home()
SECRET_NAME = re.compile(r"(token|secret|passw|passwd|api[_-]?key|private|credential|bearer|cookie|auth|_key$|^key$)", re.I)
SECRET_ARG = re.compile(r"((?:token|secret|passw\w*|api[_-]?key|key|auth\w*)=)\S+", re.I)
SENSITIVE_PATHS = [".ssh", ".gnupg", ".aws", ".config/gcloud", ".azure", ".kube", ".docker/config.json", ".netrc",
                   "Library/Keychains", "Library/Application Support/Google/Chrome",
                   "Library/Application Support/BraveSoftware", "Library/Application Support/Chromium",
                   ".config/Bitwarden", ".password-store", ".git-credentials", ".npmrc", ".pypirc"]
_STATE = {1: "I", 2: "R", 3: "S", 4: "T", 5: "Z"}


def _read(p, default=""):
    try:
        with open(p, "rb") as f:
            return f.read().decode("utf-8", "replace")
    except OSError:
        return default


def _json(p):
    try:
        return json.loads(_read(p))
    except Exception:
        return {}


def mask_cmd(cmd):
    return SECRET_ARG.sub(r"\1***", cmd)


# ---------------------------------------------------------------- process tree
def _is_root(exe, cmd):
    if exe == str(macos.claude_binary()) and "--type=" not in cmd:
        return True
    if "/claude-code/" in exe or exe.endswith("/.local/bin/claude") or os.path.basename(exe) == "claude":
        return True
    return False


def _role(pid, cmd, exe, parent_role):
    base = os.path.basename(exe)
    root = str(macos.claude_app())
    if exe == str(macos.claude_binary()) or exe.startswith(root + "/"):
        m = re.search(r"--type=([\w-]+)", cmd)
        sub = re.search(r"--utility-sub-type=[\w.]*\.(\w+)", cmd)
        if base == "chrome_crashpad_handler":
            return "crash reporter", "Sends crash dumps to claude.ai/api/landfill"
        if base == "chrome-native-host":
            return "browser native host", "Bridge for the Claude browser extension"
        if exe == str(macos.claude_binary()) and m is None:
            return "desktop main", "Electron main process: windows, auth, IPC, updates, MCP launcher"
        t = m.group(1) if m else (re.search(r"Claude Helper \(([^)]+)\)", base) or [None, None])[1]
        if t:
            return {"renderer": ("renderer", "Web UI (chat, artifacts, in-app browser)"),
                    "gpu-process": ("gpu", "Graphics for the app windows"),
                    "gpu": ("gpu", "Graphics for the app windows"),
                    "zygote": ("zygote", "Chromium process spawner"),
                    "utility": (f"utility:{sub.group(1) if sub else '?'}", "Chromium/Node utility service")}.get(t, (t, ""))
        return base, ""
    if "/claude-code/" in exe or base == "claude" or exe.endswith("/.local/bin/claude"):
        return "claude code", "Agent session: reads/edits files and runs shell commands in its working directory"
    if parent_role in ("claude code", "mcp server", "tool call", "mcp?"):
        interp = base in ("node", "python3", "python", "uv", "npx", "bun", "deno")
        if "mcp" in cmd.lower() or (interp and parent_role == "claude code"):
            return "mcp server", "Tool server started by a session; runs with your user's permissions"
        return "tool call", "Subprocess started by the agent (shell, grep, git, test runner, docker, ...)"
    return base, ""


def _under_sandbox(pid):
    a = pid
    for _ in range(40):
        bi = libproc.bsdinfo(a)
        if not bi:
            return False
        a = bi["ppid"]
        if not a:
            return False
        if os.path.basename(libproc.exe(a)) == "sandbox-exec":
            return True
    return False


class Sampler:
    """Keeps the previous CPU snapshot so cpu% is a real delta, plus a rolling history."""

    def __init__(self):
        self.prev, self.prev_t = {}, 0.0
        self.history = []
        self.lock = threading.Lock()
        self.last = None

    def sample(self):
        now = time.time()
        pids = libproc.list_pids()
        info = {pid: libproc.exe(pid) for pid in pids}
        bsds = {pid: libproc.bsdinfo(pid) for pid in pids}
        kids = {}
        for pid, bi in bsds.items():
            if bi:
                kids.setdefault(bi["ppid"], []).append(pid)
        args_cache = {}
        def pargs(pid):
            if pid not in args_cache:
                args_cache[pid] = libproc.args(pid)
            return args_cache[pid]
        roots = [pid for pid, exe in info.items() if _is_root(exe, " ".join(pargs(pid)))]
        tree, order = {}, []
        stack = [(r, None) for r in roots]
        while stack:
            pid, parent_role = stack.pop()
            if pid in tree:
                continue
            exe = info.get(pid, "")
            cmd = " ".join(pargs(pid)).strip()
            role, why = _role(pid, cmd, exe, parent_role)
            bi = bsds.get(pid) or {}
            tree[pid] = {"pid": pid, "ppid": bi.get("ppid", 0), "role": role, "why": why, "exe": exe,
                         "cmd": mask_cmd(cmd)[:220], "stale_binary": False, "state": _STATE.get(bi.get("state"), "?")}
            order.append(pid)
            for c in kids.get(pid, []):
                stack.append((c, role))
        dt = max(now - self.prev_t, 1e-6) if self.prev_t else None
        tot_cpu = tot_pss = 0.0
        prev = {}
        out = []
        for pid in order:
            t = tree[pid]
            bi = bsds.get(pid) or {}
            cpu_ns, fp = libproc.rusage(pid) or (0, 0)
            pss = fp / 1048576.0
            cpu = None
            start = bi.get("start") or 0
            if dt and pid in self.prev and self.prev[pid][1] == start:
                cpu = (cpu_ns - self.prev[pid][0]) / 1e9 / dt * 100.0
            cwd = libproc.cwd(pid) if t["role"] in ("claude code", "mcp server", "tool call", "bash") else None
            t.update(cpu=round(cpu, 1) if cpu is not None else None, pss_mb=round(pss, 1),
                     threads=libproc.threads(pid), cpu_time_s=round(cpu_ns / 1e9, 1),
                     age_s=round(now - start) if start else None, cwd=cwd,
                     seccomp="2" if t["role"] == "renderer" and _under_sandbox(pid) else "0", nonewprivs="?")
            if cpu is not None:
                tot_cpu += cpu
            tot_pss += pss
            prev[pid] = (cpu_ns, start)
            out.append(t)
        desk = {p for p in order if tree[p]["role"] == "desktop main"}
        for pid in order:
            a, origin = pid, "terminal / other"
            for _ in range(40):
                if a in desk:
                    origin = "Claude Desktop"; break
                a = (bsds.get(a) or libproc.bsdinfo(a) or {}).get("ppid", 0)
                if not a:
                    break
            tree[pid]["origin"] = origin
        self.prev = prev
        self.prev_t = now
        res = {"ts": now, "procs": out, "total_cpu": round(tot_cpu, 1), "total_pss_mb": round(tot_pss, 1), "count": len(out)}
        with self.lock:
            if dt:
                self.history.append((now, res["total_cpu"], res["total_pss_mb"], len(out)))
                self.history = self.history[-300:]
            self.last = res
        return res
