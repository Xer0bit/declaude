"""Read-only inspector: what is Claude running, what can it touch, what does it cost.
Everything here comes from /proc and Claude's own config files. No root, no guessing.
Secret values are never returned: env vars and headers are reported by NAME only."""
import json, os, re, time, glob, threading, subprocess
from pathlib import Path

HOME = Path.home()
TICK = os.sysconf("SC_CLK_TCK")
SECRET_NAME = re.compile(r"(token|secret|passw|passwd|api[_-]?key|private|credential|bearer|cookie|auth|_key$|^key$)", re.I)
SECRET_ARG = re.compile(r"((?:token|secret|passw\w*|api[_-]?key|key|auth\w*)=)\S+", re.I)
SENSITIVE_PATHS = [".ssh", ".gnupg", ".aws", ".config/gcloud", ".azure", ".kube", ".docker/config.json", ".netrc",
                   ".mozilla", ".config/BraveSoftware", ".config/google-chrome", ".config/chromium", ".local/share/keyrings",
                   ".config/Bitwarden", ".password-store", ".git-credentials", ".npmrc", ".pypirc"]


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
def _stat(pid):
    s = _read(f"/proc/{pid}/stat")
    if not s:
        return None
    head, _, rest = s.rpartition(")")
    f = rest.split()
    return {"ppid": int(f[1]), "ticks": int(f[11]) + int(f[12]), "threads": int(f[17]), "start": int(f[19]), "state": rest.split()[0]}


def _all_procs():
    out = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            st = _stat(int(d))
            if st:
                out[int(d)] = st
    return out


def _is_claude_root(pid, cmd, exe):
    if exe.startswith("/usr/lib/claude-desktop/claude-desktop") and "--type=" not in cmd:
        return True
    if "/claude-code/" in exe or exe.endswith("/.local/bin/claude") or os.path.basename(exe) == "claude":
        return True
    return False


def _role(pid, cmd, exe, parent_role):
    base = os.path.basename(exe)
    if exe.startswith("/usr/lib/claude-desktop/"):
        m = re.search(r"--type=([\w-]+)", cmd)
        sub = re.search(r"--utility-sub-type=[\w.]*\.(\w+)", cmd)
        if base == "chrome_crashpad_handler": return "crash reporter", "Sends crash dumps to claude.ai/api/landfill"
        if base == "cowork-linux-helper": return "cowork helper", "Launches/controls the Cowork VM (QEMU) over a unix socket"
        if base == "chrome-native-host": return "browser native host", "Bridge for the Claude browser extension"
        if base == "disclaimer": return "wrapper", "Process-group wrapper around a Claude Code session"
        if m is None: return "desktop main", "Electron main process: windows, auth, IPC, updates, MCP launcher"
        t = m.group(1)
        return {"renderer": ("renderer", "Web UI (chat, artifacts, in-app browser)"),
                "gpu-process": ("gpu", "Graphics for the app windows"),
                "zygote": ("zygote", "Chromium process spawner"),
                "utility": (f"utility:{sub.group(1) if sub else '?'}", "Chromium/Node utility service")}.get(t, (t, ""))
    if "/claude-code/" in exe or base == "claude" or exe.endswith("/.local/bin/claude"):
        return "claude code", "Agent session: reads/edits files and runs shell commands in its working directory"
    if parent_role in ("claude code", "mcp server", "tool call", "mcp?"):
        # An MCP server is started directly by an agent session (or is plainly an MCP program). Anything deeper,
        # such as the workers a test runner forks, is a tool call, not a server.
        interp = base in ("node", "python3", "python", "uv", "npx", "bun", "deno")
        if "mcp" in cmd.lower() or (interp and parent_role == "claude code"):
            return "mcp server", "Tool server started by a session; runs with your user's permissions"
        return "tool call", "Subprocess started by the agent (shell, grep, git, test runner, docker, ...)"
    return base, ""


def _pss_kb(pid):
    for l in _read(f"/proc/{pid}/smaps_rollup").splitlines():
        if l.startswith("Pss:"):
            return int(l.split()[1])
    return 0


class Sampler:
    """Keeps the previous CPU tick snapshot so cpu% is a real delta, plus a rolling history."""

    def __init__(self):
        self.prev, self.prev_t = {}, 0.0
        self.history = []  # (ts, cpu_pct_total, pss_mb_total, nproc)
        self.lock = threading.Lock()
        self.last = None

    def sample(self):
        now = time.time()
        procs = _all_procs()
        info = {}
        for pid in procs:
            exe = ""
            try:
                exe = os.readlink(f"/proc/{pid}/exe")
            except OSError:
                pass
            info[pid] = exe
        deleted = {pid for pid, e in info.items() if e.endswith(" (deleted)")}
        info = {pid: e.removesuffix(" (deleted)") for pid, e in info.items()}
        cmds = {}
        roots = []
        for pid, exe in info.items():
            if exe.startswith("/usr/lib/claude-desktop/") or "/claude-code/" in exe or os.path.basename(exe) == "claude":
                cmd = _read(f"/proc/{pid}/cmdline").replace("\0", " ").strip()
                cmds[pid] = cmd
                if _is_claude_root(pid, cmd, exe):
                    roots.append(pid)
        kids = {}
        for pid, st in procs.items():
            kids.setdefault(st["ppid"], []).append(pid)
        tree, order = {}, []
        # include helper children of desktop main (electron children not matching exe prefix are covered by ppid walk)
        stack = [(r, None) for r in roots]
        while stack:
            pid, parent_role = stack.pop()
            if pid in tree:
                continue
            exe = info.get(pid, "")
            cmd = cmds.get(pid) or _read(f"/proc/{pid}/cmdline").replace("\0", " ").strip()
            role, why = _role(pid, cmd, exe, parent_role)
            if "/claude-code/" in exe or os.path.basename(exe) == "claude":
                pass
            tree[pid] = {"pid": pid, "ppid": procs[pid]["ppid"], "role": role, "why": why, "exe": exe, "cmd": mask_cmd(cmd)[:220],
                         "stale_binary": pid in deleted, "state": procs[pid]["state"]}
            order.append(pid)
            for c in kids.get(pid, []):
                stack.append((c, role))
        dt = max(now - self.prev_t, 1e-6) if self.prev_t else None
        tot_cpu = tot_pss = 0.0
        out = []
        for pid in order:
            t = tree[pid]
            st = procs[pid]
            pss = _pss_kb(pid) / 1024.0
            cpu = None
            if dt and pid in self.prev and self.prev[pid][1] == st["start"]:
                cpu = (st["ticks"] - self.prev[pid][0]) / TICK / dt * 100.0
            status = _read(f"/proc/{pid}/status")
            def sf(k):
                m = re.search(rf"^{k}:\s*(\S+)", status, re.M)
                return m.group(1) if m else "?"
            bt = None
            try:
                bt = float(_read("/proc/uptime").split()[0]) - st["start"] / TICK
            except Exception:
                pass
            cwd = None
            if t["role"] in ("claude code", "mcp server", "tool call", "bash"):
                try:
                    cwd = os.readlink(f"/proc/{pid}/cwd")
                except OSError:
                    pass
            t.update(cpu=round(cpu, 1) if cpu is not None else None, pss_mb=round(pss, 1), threads=st["threads"],
                     cpu_time_s=round(st["ticks"] / TICK, 1), age_s=round(bt) if bt else None, cwd=cwd,
                     seccomp=sf("Seccomp"), nonewprivs=sf("NoNewPrivs"))
            if cpu is not None:
                tot_cpu += cpu
            tot_pss += pss
            out.append(t)
        desk = {p for p in order if tree[p]["role"] == "desktop main"}
        for pid in order:
            a, origin = pid, "terminal / other"
            for _ in range(40):
                if a in desk:
                    origin = "Claude Desktop"; break
                a = procs.get(a, {}).get("ppid", 0)
                if not a: break
            tree[pid]["origin"] = origin
        self.prev = {pid: (procs[pid]["ticks"], procs[pid]["start"]) for pid in order}
        self.prev_t = now
        res = {"ts": now, "procs": out, "total_cpu": round(tot_cpu, 1), "total_pss_mb": round(tot_pss, 1), "count": len(out)}
        with self.lock:
            if dt:
                self.history.append((now, res["total_cpu"], res["total_pss_mb"], len(out)))
                self.history = self.history[-300:]
            self.last = res
        return res


# ---------------------------------------------------------------- listening / sockets / open files
def _inode_map(pids):
    m = {}
    for pid in pids:
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                try:
                    l = os.readlink(f"/proc/{pid}/fd/{fd}")
                except OSError:
                    continue
                if l.startswith("socket:["):
                    m[l[8:-1]] = pid
        except OSError:
            continue
    return m


def listening(pids):
    inodes = _inode_map(pids)
    out = []
    for fn, fam in (("/proc/net/tcp", 4), ("/proc/net/tcp6", 6)):
        for line in _read(fn).splitlines()[1:]:
            f = line.split()
            if len(f) > 9 and f[3] == "0A" and f[9] in inodes:
                addr, port = f[1].rsplit(":", 1)
                loop = addr in ("0100007F", "00000000000000000000000001000000")
                anyaddr = set(addr) == {"0"}
                out.append({"pid": inodes[f[9]], "port": int(port, 16), "scope": "loopback" if loop else ("ALL INTERFACES" if anyaddr else "lan")})
    for line in _read("/proc/net/unix").splitlines()[1:]:
        f = line.split()
        if len(f) >= 8 and f[6] in inodes and f[7].startswith(("/", "@")) and f[5] == "01":
            out.append({"pid": inodes[f[6]], "port": None, "scope": "unix", "path": f[7]})
    return out


def open_sensitive(pids):
    hits = []
    sens = [str(HOME / p) for p in SENSITIVE_PATHS]
    for pid in pids:
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                try:
                    l = os.readlink(f"/proc/{pid}/fd/{fd}")
                except OSError:
                    continue
                if l.startswith("/") and any(l == s or l.startswith(s + "/") for s in sens):
                    hits.append({"pid": pid, "path": l})
        except OSError:
            continue
    return hits


def env_exposure(pid):
    names = []
    for kv in _read(f"/proc/{pid}/environ").split("\0"):
        k = kv.split("=", 1)[0]
        if k and SECRET_NAME.search(k):
            names.append(k)
    return sorted(set(names))


# ---------------------------------------------------------------- config / access inventory
def mcp_inventory(running_cmds):
    cj = _json(HOME / ".claude.json")
    st = _json(HOME / ".claude" / "settings.json")
    rows = []

    def add(scope, name, d, cwd=None):
        if not isinstance(d, dict):
            return
        kind = d.get("type") or ("http" if d.get("url") else "stdio")
        target = d.get("url") or " ".join([str(d.get("command", ""))] + [str(a) for a in d.get("args", [])])
        env = list((d.get("env") or {}).keys())
        hdr = list((d.get("headers") or {}).keys())
        key = os.path.basename(str(d.get("command", ""))) if kind == "stdio" else None
        running = any(target.split(" ", 1)[-1] in c for c in running_cmds) if kind == "stdio" and len(target) > 6 else None
        rows.append({"scope": scope, "cwd": cwd, "name": name, "kind": kind, "target": mask_cmd(target)[:160], "env_names": env,
                     "secret_env": [e for e in env if SECRET_NAME.search(e)], "header_names": hdr,
                     "running": running, "denied": name in (st.get("deniedMcpServers") or [])
                     or any(isinstance(x, dict) and x.get("serverName") == name for x in (st.get("deniedMcpServers") or []))})

    for n, d in (cj.get("mcpServers") or {}).items():
        add("all projects", n, d)
    for proj, v in (cj.get("projects") or {}).items():
        for n, d in (v.get("mcpServers") or {}).items():
            add(proj.replace(str(HOME), "~"), n, d, proj)
    return rows


def permission_inventory(session_cwds):
    st = _json(HOME / ".claude" / "settings.json")
    cj = _json(HOME / ".claude.json")
    out = {"global": {}, "projects": []}
    p = st.get("permissions") or {}
    out["global"] = {"defaultMode": p.get("defaultMode", "default (ask)"), "allow": p.get("allow", []), "deny": p.get("deny", []),
                     "ask": p.get("ask", []), "autoMode": st.get("autoMode"), "model": st.get("model")}
    hooks = []
    for ev, groups in (st.get("hooks") or {}).items():
        for g in groups if isinstance(groups, list) else []:
            for h in g.get("hooks", []):
                hooks.append({"event": ev, "matcher": g.get("matcher", "*"), "type": h.get("type"), "command": mask_cmd(str(h.get("command", h.get("url", ""))))[:200]})
    out["hooks"] = hooks
    out["plugins"] = [{"name": k, "enabled": bool(v)} for k, v in (st.get("enabledPlugins") or {}).items()]
    out["marketplaces"] = list((st.get("extraKnownMarketplaces") or {}).keys())
    pj = cj.get("projects") or {}
    seen = set()
    for cwd in session_cwds:
        if not cwd or cwd in seen:
            continue
        seen.add(cwd)
        proj = pj.get(cwd, {})
        local = {}
        for f in (".claude/settings.json", ".claude/settings.local.json"):
            d = _json(Path(cwd) / f)
            if d:
                local[f] = {"allow": (d.get("permissions") or {}).get("allow", []), "deny": (d.get("permissions") or {}).get("deny", []),
                            "mode": (d.get("permissions") or {}).get("defaultMode"), "hooks": list((d.get("hooks") or {}).keys())}
        out["projects"].append({"cwd": cwd, "trusted": proj.get("hasTrustDialogAccepted"),
                                "allowedTools": proj.get("allowedTools", []), "mcp": list((proj.get("mcpServers") or {}).keys()),
                                "local": local, "exists": os.path.isdir(cwd)})
    return out


def desktop_inventory():
    d = _json(HOME / ".config" / "Claude" / "claude_desktop_config.json")
    pref = d.get("preferences") or {}
    cj = _json(HOME / ".claude.json")
    hosts = []
    for f in glob.glob(str(HOME / ".config" / "*" / "NativeMessagingHosts" / "*.json")) + glob.glob(str(HOME / ".mozilla" / "native-messaging-hosts" / "*.json")):
        m = _json(f)
        if "claude" in json.dumps(m).lower():
            hosts.append({"browser": Path(f).parts[-3], "name": m.get("name"), "binary": m.get("path"),
                          "extensions": m.get("allowed_origins") or m.get("allowed_extensions") or []})
    return {"prefs": {k: v for k, v in pref.items()}, "files_path": d.get("coworkUserFilesPath"),
            "native_hosts": hosts, "machine_id_in_claude_json": bool(cj.get("machineID")), "user_id_in_claude_json": bool(cj.get("userID"))}


def persistence():
    out = []
    for p in glob.glob(str(HOME / ".config/autostart/*")):
        if re.search(r"claude|anthropic", _read(p), re.I) or "claude" in p.lower():
            out.append({"kind": "autostart", "path": p.replace(str(HOME), "~")})
    for p in glob.glob(str(HOME / ".config/systemd/user/*claude*")):
        out.append({"kind": "systemd user unit", "path": p.replace(str(HOME), "~")})
    for p in glob.glob("/usr/share/applications/*laude*.desktop"):
        t = _read(p)
        if "x-scheme-handler" in t.lower():
            out.append({"kind": "URL handler", "path": p, "detail": re.findall(r"x-scheme-handler/[\w-]+", t)})
    return out


_disk = {"t": 0, "v": None, "busy": False}


def disk_usage(force=False):
    def work():
        res = []
        for label, path in (("Claude Desktop data", HOME / ".config/Claude"), ("Claude Code data (~/.claude)", HOME / ".claude")):
            try:
                r = subprocess.run(["du", "-sx", "--block-size=1M", "--max-depth=1", str(path)], capture_output=True, text=True, timeout=40)
                rows = []
                for l in r.stdout.splitlines():
                    sz, _, p = l.partition("\t")
                    rows.append((int(sz), p))
                rows.sort(reverse=True)
                tot = next((s for s, p in rows if p == str(path)), 0)
                res.append({"label": label, "path": str(path).replace(str(HOME), "~"), "mb": tot,
                            "top": [{"mb": s, "path": p.replace(str(HOME), "~")} for s, p in rows if p != str(path)][:6]})
            except Exception:
                pass
        _disk.update(t=time.time(), v=res, busy=False)
    if (force or time.time() - _disk["t"] > 600) and not _disk["busy"]:
        _disk["busy"] = True
        threading.Thread(target=work, daemon=True).start()
    return _disk["v"]


# ---------------------------------------------------------------- findings
def findings(snap, access):
    F = []
    P = snap["procs"]
    sess = [p for p in P if p["role"] == "claude code"]
    mains = [p for p in P if p["role"] == "desktop main"]
    mcp = [p for p in P if p["role"] == "mcp server"]
    F.append({"sev": "info", "title": f"{snap['count']} processes, {snap['total_cpu']:.0f}% CPU, {snap['total_pss_mb']:.0f} MB RAM",
              "detail": f"{len(sess)} agent sessions, {len(mcp)} MCP servers, {len(mains)} desktop main, "
                        f"{len([p for p in P if p['role']=='renderer'])} renderers. RAM is PSS (shared pages counted once).",
              "src": "/proc/<pid>/stat, smaps_rollup", "cat": "cost"})
    stale = [p for p in P if p.get("stale_binary") and p["role"] in ("desktop main", "claude code")]
    if stale:
        F.append({"sev": "warn", "title": f"{len(stale)} running processes use binaries that were replaced on disk",
                  "detail": "An update installed new Claude files while the old ones kept running, so what you run is the previous version. Restart to load the new one.",
                  "src": "/proc/<pid>/exe -> (deleted)", "cat": "isolation"})
    cwds = sorted({p["cwd"] for p in sess if p["cwd"]})
    if cwds:
        F.append({"sev": "warn", "title": f"Agents have read/write reach into {len(cwds)} directories",
                  "detail": "; ".join(c.replace(str(HOME), "~") for c in cwds) + ". A session can read any file your user can, not only its cwd.",
                  "src": "/proc/<pid>/cwd", "cat": "files"})
    home_sess = [c for c in cwds if c == str(HOME)]
    if home_sess:
        F.append({"sev": "high", "title": "An agent session is rooted at your entire home directory", "detail": "cwd = ~", "src": "/proc/<pid>/cwd", "cat": "files"})
    hk = access["perm"]["hooks"]
    if hk:
        ev = sorted({h["event"] for h in hk})
        F.append({"sev": "warn", "title": f"{len(hk)} hooks run shell commands automatically ({', '.join(ev)})",
                  "detail": "Hooks execute on every matching tool call with your permissions, before you can review it.", "src": "~/.claude/settings.json", "cat": "exec"})
    g = access["perm"]["global"]
    if g.get("allow"):
        broad = [a for a in g["allow"] if re.fullmatch(r"(Bash|Edit|Write|Read)(\(\*\))?|Bash\(.*:\*\)", a) or a in ("*", "Bash")]
        F.append({"sev": "high" if broad else "info", "title": f"{len(g['allow'])} pre-approved tool rules", "detail": ", ".join(g["allow"][:6]) + (" ..." if len(g["allow"]) > 6 else ""), "src": "settings.json permissions.allow", "cat": "exec"})
    else:
        F.append({"sev": "ok", "title": "No global pre-approved tool rules", "detail": "Tool calls follow the default ask-first mode unless a session overrides it.", "src": "~/.claude/settings.json", "cat": "exec"})
    if g.get("autoMode"):
        F.append({"sev": "warn", "title": "Auto mode is configured", "detail": "Auto mode lets a classifier approve actions instead of asking you. Keys: " + ", ".join((g["autoMode"] or {}).keys()), "src": "~/.claude/settings.json autoMode", "cat": "exec"})
    for pr in access["perm"]["projects"]:
        if pr["trusted"] is False:
            F.append({"sev": "info", "title": f"Active session in a folder you did not mark trusted", "detail": pr["cwd"].replace(str(HOME), "~"), "src": "~/.claude.json", "cat": "files"})
        for f, v in pr["local"].items():
            if v["allow"]:
                F.append({"sev": "warn", "title": f"Project rule file pre-approves {len(v['allow'])} tools", "detail": pr["cwd"].replace(str(HOME), "~") + "/" + f + ": " + ", ".join(v["allow"][:5]), "src": f, "cat": "exec"})
    srv = access["mcp"]
    http = [m for m in srv if m["kind"] in ("http", "sse")]
    secret_env = [(m["name"], m["secret_env"]) for m in srv if m["secret_env"]]
    F.append({"sev": "warn" if srv else "ok", "title": f"{len(srv)} MCP server definitions ({len([m for m in srv if m['kind']=='stdio'])} local programs, {len(http)} remote)",
              "detail": "Local MCP servers are programs started with your full user permissions. Remote ones receive whatever the agent sends them: " + ", ".join(m["name"] for m in http), "src": "~/.claude.json", "cat": "exec"})
    if secret_env:
        F.append({"sev": "info", "title": "MCP servers are handed secret-looking environment variables", "detail": "; ".join(f"{n}: {', '.join(e)}" for n, e in secret_env), "src": "~/.claude.json (names only, values never read)", "cat": "secrets"})
    d = access["desktop"]
    if d["prefs"].get("chromeExtension"):
        F.append({"sev": "high", "title": "Your browser is paired with Claude", "detail": f"Paired device: {d['prefs']['chromeExtension'].get('pairedDeviceName')}. The bridge host is bridge.claudeusercontent.com. This can let Claude act in your browser sessions.", "src": "claude_desktop_config.json + NativeMessagingHosts", "cat": "browser"})
    if d["prefs"].get("coworkBrowserToolsEnabled"):
        F.append({"sev": "warn", "title": "Cowork browser tools are enabled", "detail": "Claude may drive a browser (preferred: " + str(d["prefs"].get("coworkPreferredBrowser")) + ").", "src": "claude_desktop_config.json", "cat": "browser"})
    for h in d["native_hosts"]:
        F.append({"sev": "warn", "title": f"Native messaging host registered in {h['browser']}", "detail": f"{h['binary']} can be started by {len(h['extensions'])} browser extension(s)", "src": "NativeMessagingHosts", "cat": "browser"})
    ln = access["listening"]
    lan = [l for l in ln if l["scope"] in ("ALL INTERFACES", "lan")]
    F.append({"sev": "high" if lan else "info", "title": f"{len([l for l in ln if l['port']])} TCP ports listening" + (f", {len(lan)} reachable beyond loopback" if lan else ", all loopback-only"),
              "detail": ", ".join(str(l["port"]) for l in ln if l["port"])[:200], "src": "/proc/net/tcp + socket inodes of the Claude tree", "cat": "network"})
    if access["sensitive_open"]:
        F.append({"sev": "high", "title": f"{len(access['sensitive_open'])} sensitive files open right now", "detail": "; ".join(s["path"] for s in access["sensitive_open"][:5]), "src": "/proc/<pid>/fd", "cat": "files"})
    if any("SSH_AUTH_SOCK" in v for v in access["env_exposure"].values()):
        F.append({"sev": "high", "title": "Agents inherit your SSH agent socket",
                  "detail": "SSH_AUTH_SOCK lets any process in the session sign with the keys loaded in your ssh-agent (git push, ssh to servers) without ever reading the key files.",
                  "src": "/proc/<pid>/environ (name only)", "cat": "secrets"})
    envs = {k: {n for n in v if n != "SSH_AUTH_SOCK"} for k, v in access["env_exposure"].items() if v}
    envs = {k: v for k, v in envs.items() if v}
    if envs:
        names = sorted({n for v in envs.values() for n in v})
        F.append({"sev": "warn", "title": f"{len(names)} secret-looking environment variables are visible to Claude processes", "detail": ", ".join(names[:12]) + " (names only)", "src": "/proc/<pid>/environ", "cat": "secrets"})
    nosec = [p for p in P if p["role"] in ("desktop main", "claude code") and p["seccomp"] == "0"]
    F.append({"sev": "info", "title": f"{len(nosec)} core processes run with no seccomp filter", "detail": "Normal for the main process and agent sessions: they need broad syscalls. Renderers are filtered (Seccomp 2).", "src": "/proc/<pid>/status", "cat": "isolation"})
    for p in access["persistence"]:
        F.append({"sev": "info", "title": f"Persistence: {p['kind']}", "detail": p["path"], "src": p["path"], "cat": "persistence"})
    order = {"high": 0, "warn": 1, "info": 2, "ok": 3}
    F.sort(key=lambda f: order[f["sev"]])
    return F


def access_snapshot(snap):
    pids = [p["pid"] for p in snap["procs"]]
    cmds = [p["cmd"] for p in snap["procs"]]
    cwds = [p["cwd"] for p in snap["procs"] if p["role"] == "claude code"]
    env = {}
    for p in snap["procs"]:
        if p["role"] in ("desktop main", "claude code"):
            env[p["pid"]] = env_exposure(p["pid"])
    a = {"perm": permission_inventory(cwds), "mcp": mcp_inventory(cmds), "desktop": desktop_inventory(),
         "listening": listening(pids), "sensitive_open": open_sensitive(pids), "env_exposure": env,
         "persistence": persistence(), "disk": disk_usage()}
    a["findings"] = findings(snap, a)
    return a
