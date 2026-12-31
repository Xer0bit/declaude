"""Management layer: what Claude itself gives you no way to manage.

Sessions, the "brain" (transcripts, memory files, history), caches, Claude Code permission rules, Claude Desktop's
internal preferences, and process/cgroup control. Rules that every action here follows:

  * Only paths from a fixed registry or from validated roots are ever touched. No client-supplied path is trusted.
  * Irreplaceable data (transcripts, memory, history) goes to the system Trash, never straight to rm.
  * Every settings edit makes a timestamped backup first and can be undone.
  * Claude Desktop rewrites its own config while running, so edits to it are queued and applied when it is closed.
  * Signals and cgroup writes only go to processes that are in Claude's own process tree right now.
"""
import json, os, re, shutil, signal, subprocess, threading, time
from pathlib import Path
from .policy import CONF_DIR
from .macos import IS_MAC

HOME = Path.home()
BACKUPS = CONF_DIR / "backups"
PENDING = CONF_DIR / "pending.json"


def claude_home():
    return Path(os.environ.get("DECLAUDE_CLAUDE_HOME", HOME / ".claude"))


def desktop_home():
    if os.environ.get("DECLAUDE_DESKTOP_HOME"):
        return Path(os.environ["DECLAUDE_DESKTOP_HOME"])
    if IS_MAC:
        return HOME / "Library" / "Application Support" / "Claude"
    return HOME / ".config" / "Claude"


def claude_json():
    return Path(os.environ.get("DECLAUDE_CLAUDE_JSON", HOME / ".claude.json"))


def _json(p):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return {}


def _inside(path, root):
    try:
        p, r = os.path.realpath(path), os.path.realpath(root)
        return p == r or p.startswith(r + os.sep)
    except Exception:
        return False


def dir_size(path, budget=20.0):
    """Bytes under path without following symlinks. Iterative so deep trees cannot hit recursion limits."""
    total, t0, stack = 0, time.time(), [str(path)]
    while stack:
        if time.time() - t0 > budget:
            break
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


# ============================================================ backups + atomic writes
def _tag(path):
    import hashlib
    return hashlib.sha1(os.path.realpath(path).encode()).hexdigest()[:8]


def backup(path):
    """Timestamped copy. The name carries a hash of the FULL path, so two projects' settings.local.json (or CLAUDE.md)
    never share a backup history, and a nanosecond suffix keeps the order chronological."""
    path = Path(path)
    if not path.exists():
        return None
    BACKUPS.mkdir(parents=True, exist_ok=True)
    ns = time.time_ns()
    dest = BACKUPS / f"{time.strftime('%Y%m%d-%H%M%S', time.localtime(ns / 1e9))}-{ns % 10**9:09d}-{_tag(path)}-{path.name}"
    shutil.copy2(path, dest)
    return str(dest)


def atomic_write_json(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + ".declaude-tmp")
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def atomic_write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".declaude-tmp")
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    tmp.write_text(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def edit_settings(fn, cwd=None, name="settings.local.json"):
    """Load Claude Code settings (global, or a known project's), let fn(dict) change them, back up, write atomically."""
    path = _project_settings_path(cwd, name) if cwd else global_settings_path()
    s = _load_settings(path)
    fn(s)
    b = backup(path) if Path(path).exists() else None
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, s)
    return {"ok": True, "backup": b, "path": str(path)}


def known_projects():
    return sorted((_json(claude_json()).get("projects") or {}).keys())


def list_backups(path):
    """Backups of exactly this file, newest first."""
    path = Path(path)
    return sorted((str(p) for p in BACKUPS.glob(f"*-{_tag(path)}-{path.name}")), reverse=True) if BACKUPS.exists() else []


def restore_latest(path):
    path = Path(path)
    b = list_backups(path)
    if not b:
        raise ValueError("no backup to restore")
    backup(path)                       # undo of the undo
    shutil.copy2(b[0], path)
    return b[0]


# ============================================================ trash / delete
def trash(path):
    """Recoverable removal (freedesktop Trash / macOS Trash). Raises if it cannot, so callers never silently fall back to rm."""
    if IS_MAC:
        from . import macos
        macos.trash(Path(path)); return
    r = subprocess.run(["gio", "trash", "--", str(path)], capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise RuntimeError((r.stderr or "gio trash failed").strip())


def _empty_dir(path):
    """Delete a directory's contents, keep the directory, never follow symlinks."""
    freed = 0
    with os.scandir(path) as it:
        for e in list(it):
            try:
                if e.is_symlink() or not e.is_dir(follow_symlinks=False):
                    freed += e.stat(follow_symlinks=False).st_size if not e.is_symlink() else 0
                    os.unlink(e.path)
                else:
                    freed += dir_size(e.path)
                    shutil.rmtree(e.path)
            except OSError:
                continue
    return freed


# ============================================================ transcripts / sessions
def mangle(cwd):
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


_sum_cache = {}


def transcript_summary(path):
    """First prompt, cwd, branch and rough size of a transcript. Reads at most 96 KB; cached by mtime."""
    path = str(path)
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (path, st.st_mtime_ns)
    if key in _sum_cache:
        return _sum_cache[key]
    out = {"first_prompt": "", "cwd": None, "branch": None}
    try:
        with open(path, "rb") as f:
            blob = f.read(98304)
        for line in blob.splitlines():
            try:
                d = json.loads(line)
            except Exception:
                continue
            out["cwd"] = out["cwd"] or d.get("cwd")
            out["branch"] = out["branch"] or d.get("gitBranch")
            if not out["first_prompt"] and d.get("type") == "user":
                c = (d.get("message") or {}).get("content")
                if isinstance(c, list):
                    c = " ".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text")
                if isinstance(c, str) and c.strip() and not c.lstrip().startswith("<"):
                    out["first_prompt"] = re.sub(r"\s+", " ", c).strip()[:140]
            if out["first_prompt"] and out["cwd"]:
                break
    except OSError:
        pass
    if len(_sum_cache) > 4000:
        _sum_cache.clear()
    _sum_cache[key] = out
    return out


def _projects():
    root = claude_home() / "projects"
    try:
        return [Path(e.path) for e in os.scandir(root) if e.is_dir(follow_symlinks=False)]
    except OSError:
        return []


def sessions(snap):
    procs = (snap or {}).get("procs", [])
    kids = {}
    for p in procs:
        kids.setdefault(p["ppid"], []).append(p)

    def descendants(pid):
        n, stack = 0, list(kids.get(pid, []))
        while stack:
            c = stack.pop(); n += 1; stack += kids.get(c["pid"], [])
        return n

    active = []
    for p in procs:
        if p["role"] != "claude code" or not p.get("cwd"):
            continue
        pd = claude_home() / "projects" / mangle(p["cwd"])
        files = []
        try:
            files = sorted((e for e in os.scandir(pd) if e.name.endswith(".jsonl")), key=lambda e: e.stat().st_mtime, reverse=True)
        except OSError:
            pass
        newest = files[0] if files else None
        sm = transcript_summary(newest.path) if newest else {}
        active.append({"pid": p["pid"], "cwd": p["cwd"], "age_s": p.get("age_s"), "cpu": p.get("cpu"), "pss_mb": p.get("pss_mb"),
                       "children": descendants(p["pid"]), "session_id": Path(newest.path).stem if newest else None,
                       "transcript": newest.path if newest else None,
                       "transcript_kb": round(newest.stat().st_size / 1024) if newest else 0,
                       "last_active": newest.stat().st_mtime if newest else None, "first_prompt": sm.get("first_prompt", ""),
                       "branch": sm.get("branch"), "origin": p.get("origin")})
    # history across all projects
    allf = []
    per_proj = []
    for pd in _projects():
        n = size = 0; newest = 0.0
        try:
            for e in os.scandir(pd):
                if e.name.endswith(".jsonl"):
                    st = e.stat(); n += 1; size += st.st_size; newest = max(newest, st.st_mtime)
                    allf.append((st.st_mtime, st.st_size, e.path))
        except OSError:
            continue
        per_proj.append({"dir": pd.name, "path": str(pd), "sessions": n, "bytes": size, "newest": newest})
    allf.sort(reverse=True)
    recent = []
    for mt, sz, p in allf[:40]:
        sm = transcript_summary(p)
        recent.append({"path": p, "session_id": Path(p).stem, "mtime": mt, "kb": round(sz / 1024), "cwd": sm.get("cwd"),
                       "first_prompt": sm.get("first_prompt", ""), "branch": sm.get("branch")})
    per_proj.sort(key=lambda x: -x["bytes"])
    for pp in per_proj[:30]:
        any_t = next((p for _, _, p in allf if p.startswith(pp["path"] + os.sep)), None)
        pp["cwd"] = transcript_summary(any_t).get("cwd") if any_t else None
    return {"active": active, "recent": recent, "projects": per_proj[:30], "totals": {
        "sessions": len(allf), "bytes": sum(x[1] for x in allf), "projects": len(per_proj)}}


def trash_transcript(path):
    root = claude_home() / "projects"
    if not (str(path).endswith(".jsonl") and _inside(path, root) and os.path.isfile(path)):
        raise ValueError("not a transcript under the Claude projects folder")
    trash(path)
    return {"ok": True}


def trash_old_transcripts(older_than_days, protected_cwds=(), dry_run=True):
    """Trash transcripts not touched for N days. Never touches a project that has a live session, nor anything newer."""
    if older_than_days < 1:
        raise ValueError("older_than_days must be at least 1")
    cutoff = time.time() - older_than_days * 86400
    prot = {mangle(c) for c in protected_cwds}
    hits, size = [], 0
    for pd in _projects():
        if pd.name in prot:
            continue
        try:
            for e in os.scandir(pd):
                if e.name.endswith(".jsonl") and e.stat().st_mtime < cutoff:
                    hits.append(e.path); size += e.stat().st_size
        except OSError:
            continue
    if not dry_run:
        for p in hits:
            trash(p)
    return {"files": len(hits), "bytes": size, "dry_run": dry_run}


# ============================================================ memory files
def memory_inventory():
    out = []

    def add(kind, path, project=None):
        try:
            st = os.stat(path)
        except OSError:
            return
        try:
            with open(path, "r", errors="replace") as f:
                prev = re.sub(r"\s+", " ", f.read(400)).strip()[:170]
        except OSError:
            prev = ""
        out.append({"kind": kind, "path": str(path), "project": project, "bytes": st.st_size, "mtime": st.st_mtime, "preview": prev})

    add("global instructions", claude_home() / "CLAUDE.md")
    for pd in _projects():
        md = pd / "memory"
        if md.is_dir():
            try:
                for e in sorted(os.scandir(md), key=lambda e: e.name):
                    if e.name.endswith(".md"):
                        add("auto memory", e.path, pd.name)
            except OSError:
                pass
    for proj in (_json(claude_json()).get("projects") or {}):
        for rel in ("CLAUDE.md", ".claude/CLAUDE.md"):
            add("project instructions", Path(proj) / rel, proj)
    return out[:400]


def _memory_allowed(path):
    return any(m["path"] == str(path) for m in memory_inventory())


def read_memory(path):
    if not _memory_allowed(path):
        raise ValueError("not a known memory file")
    return Path(path).read_text(errors="replace")[:60000]


def trash_memory(path):
    if not _memory_allowed(path):
        raise ValueError("not a known memory file")
    trash(path)
    return {"ok": True}


# ============================================================ caches
def registry():
    d, c = desktop_home(), claude_home()
    logs_paths = [d / "logs"]
    if IS_MAC:
        from . import macos
        logs_paths = [macos.logs_dir()]
    R = [
        # id, label, paths, tier, needs_claude_closed, why
        ("d_web", "Web cache", [d / "Cache", d / "Code Cache", d / "Shared Dictionary"], "cache", True, "Pages, scripts and assets the app downloaded. Rebuilt on demand."),
        ("d_gpu", "GPU shader caches", [d / "GPUCache", d / "GPUPersistentCache", d / "DawnGraphiteCache", d / "DawnWebGPUCache"], "cache", True, "Compiled graphics shaders. Rebuilt on demand."),
        ("d_crash", "Crash dumps", [d / "Crashpad" / "completed", d / "Crashpad" / "pending", d / "Crashpad" / "attachments"], "logs", True, "Memory dumps and reports queued for upload to the vendor."),
        ("d_logs", "App logs", logs_paths, "logs", True, "Claude Desktop's own logs, including connection and device-registry chatter."),
        ("c_shell", "Shell snapshots", [c / "shell-snapshots"], "cache", False, "Saved shell environments for agent sessions."),
        ("c_env", "Session environments", [c / "session-env"], "privacy", False, "Per-session environment captures. Can contain variable values."),
        ("c_paste", "Paste cache", [c / "paste-cache"], "privacy", False, "Large text you pasted into sessions."),
        ("c_cache", "Claude Code cache", [c / "cache"], "cache", False, "General cache. Rebuilt on demand."),
        ("c_filehist", "Edit history", [c / "file-history"], "history", False, "Backups of files agents edited. Needed to rewind a session; recoverable from Trash."),
        ("c_prompts", "Prompt history", [c / "history.jsonl"], "history", False, "Every prompt you typed. Recoverable from Trash."),
    ]
    return R


def cache_inventory(running):
    out = []
    for cid, label, paths, tier, needs_closed, why in registry():
        ex = [p for p in paths if p.exists()]
        size = sum(dir_size(p) if p.is_dir() else (p.stat().st_size if p.exists() else 0) for p in ex)
        out.append({"id": cid, "label": label, "paths": [str(p).replace(str(HOME), "~") for p in ex], "bytes": size, "tier": tier,
                    "needs_closed": needs_closed, "blocked_now": bool(needs_closed and running), "why": why,
                    "recoverable": tier == "history"})
    return out


def clear_cache(cid, running, dry_run=False, queue=True):
    spec = next((r for r in registry() if r[0] == cid), None)
    if not spec:
        raise ValueError("unknown cache item")
    _, label, paths, tier, needs_closed, _ = spec
    if needs_closed and running:
        if dry_run:
            return {"ok": True, "dry_run": True, "blocked": "Claude Desktop is running"}
        if queue:
            q = _load_pending(); q.setdefault("clear", [])
            if cid not in q["clear"]:
                q["clear"].append(cid)
            _save_pending(q)
            return {"ok": True, "queued": True, "note": "Will be cleared the next time Claude is restarted from DeClaude."}
        raise RuntimeError("Claude Desktop is running")
    freed = 0
    for p in paths:
        if not p.exists():
            continue
        roots = [desktop_home(), claude_home()]
        if IS_MAC:
            from . import macos
            roots.append(macos.logs_dir())
        if not any(_inside(p, r) for r in roots):
            raise RuntimeError("refusing: path escaped its root")
        size = dir_size(p) if p.is_dir() else p.stat().st_size
        if dry_run:
            freed += size; continue
        if tier == "history":
            trash(p)                       # recoverable
        elif p.is_dir():
            _empty_dir(p)
        else:
            p.unlink()
        freed += size
    return {"ok": True, "freed": freed, "dry_run": dry_run, "recoverable": tier == "history"}


# ============================================================ pending changes (applied while Claude is closed)
def _load_pending():
    return _json(PENDING) or {}


def _save_pending(q):
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write_json(PENDING, q)


def pending():
    q = _load_pending()
    return {"clear": q.get("clear", []), "prefs": q.get("prefs", [])}


def clear_pending():
    if PENDING.exists():
        PENDING.unlink()


def apply_pending():
    """Run queued cache clears and Desktop preference edits. Caller guarantees Claude Desktop is not running."""
    q = _load_pending(); done = {"cleared": [], "prefs": []}
    for cid in q.get("clear", []):
        try:
            clear_cache(cid, running=False, queue=False); done["cleared"].append(cid)
        except Exception as e:
            done.setdefault("errors", []).append(f"{cid}: {e}")
    for op in q.get("prefs", []):
        try:
            apply_pref(op); done["prefs"].append(op)
        except Exception as e:
            done.setdefault("errors", []).append(f"pref {op}: {e}")
    clear_pending()
    return done


# ============================================================ Claude Desktop internal preferences
PREF_BOOLS = {
    "coworkBrowserToolsEnabled": "Lets Claude drive a browser from Cowork.",
    "coworkWebSearchEnabled": "Lets Cowork search the web.",
    "coworkScheduledTasksEnabled": "Cowork can run tasks on a schedule without you present.",
    "ccdScheduledTasksEnabled": "Claude Code can run scheduled tasks without you present.",
}
PREF_LISTS = ("launchPreviewAllowedOrigins", "launchPreviewLocalNetworkAccessOrigins", "remoteControlExcludedFolders", "remoteControlPinnedFolders")


def desktop_config_path():
    return desktop_home() / "claude_desktop_config.json"


def desktop_prefs():
    pf = _json(desktop_config_path()).get("preferences") or {}
    bypass = pf.get("bypassPermissionsOptInByAccount") or {}
    return {"bools": {k: {"value": pf.get(k), "why": why} for k, why in PREF_BOOLS.items() if k in pf},
            "bypass_opted_in": any(bypass.values()), "bypass_accounts": len(bypass),
            "browser_paired": (pf.get("chromeExtension") or {}).get("pairedDeviceName"),
            "lists": {k: pf.get(k) or [] for k in PREF_LISTS if k in pf},
            "remote_device": pf.get("remoteToolsDeviceName"), "path": str(desktop_config_path())}


def apply_pref(op):
    """op: {"set": key, "value": bool} | {"revoke_bypass": true} | {"unpair_browser": true} | {"list_remove": key, "item": str}"""
    p = desktop_config_path()
    cfg = _load_settings(p)
    pf = cfg.setdefault("preferences", {})
    if "set" in op:
        if op["set"] not in PREF_BOOLS or not isinstance(op.get("value"), bool):
            raise ValueError("not an editable boolean preference")
        pf[op["set"]] = op["value"]
    elif op.get("revoke_bypass"):
        for acct in list((pf.get("bypassPermissionsOptInByAccount") or {})):
            pf["bypassPermissionsOptInByAccount"][acct] = False
    elif op.get("unpair_browser"):
        pf.pop("chromeExtension", None)
    elif "list_remove" in op:
        k = op["list_remove"]
        if k not in PREF_LISTS or k not in pf:
            raise ValueError("not an editable list")
        pf[k] = [x for x in pf[k] if x != op.get("item")]
    else:
        raise ValueError("unknown preference operation")
    backup(p)
    atomic_write_json(p, cfg)


def queue_or_apply_pref(op, running):
    if not running:
        apply_pref(op)
        return {"ok": True, "applied": True}
    q = _load_pending(); q.setdefault("prefs", []).append(op); _save_pending(q)
    return {"ok": True, "queued": True, "note": "Claude Desktop rewrites this file while it runs, so the change is applied at the next restart from DeClaude."}


# ============================================================ Claude Code permission rules
PRESETS = {
    "secrets": ("Protect secrets", "Deny reading keys, cloud credentials and .env files.",
                ["Read(~/.ssh/**)", "Read(~/.aws/**)", "Read(~/.gnupg/**)", "Read(~/.config/gcloud/**)", "Read(~/.kube/**)", "Read(~/.netrc)",
                 "Read(**/.env)", "Read(**/.env.*)", "Read(**/*.pem)", "Read(**/id_rsa*)", "Edit(~/.ssh/**)", "Write(~/.ssh/**)"]),
    "network": ("No ad-hoc network from the shell", "Deny curl, wget, nc and scp so data cannot be sent out by a shell command.",
                ["Bash(curl:*)", "Bash(wget:*)", "Bash(nc:*)", "Bash(ncat:*)", "Bash(scp:*)"]),
    "destructive": ("No destructive commands", "Deny rm -rf, sudo, force pushes and raw disk writes.",
                    ["Bash(rm -rf:*)", "Bash(sudo:*)", "Bash(git push --force:*)", "Bash(git push -f:*)", "Bash(mkfs:*)", "Bash(dd:*)"]),
}
MODES = ("default", "acceptEdits", "plan")


def global_settings_path():
    return claude_home() / "settings.json"


def _project_settings_path(cwd, name="settings.local.json"):
    known = set((_json(claude_json()).get("projects") or {}).keys())
    if cwd not in known:
        raise ValueError("unknown project")
    p = Path(cwd) / ".claude" / name
    if not _inside(p, cwd):
        raise ValueError("bad path")
    return p


def settings_view():
    p = global_settings_path(); s = _json(p); perm = s.get("permissions") or {}
    denied = s.get("deniedMcpServers") or []
    return {"path": str(p), "defaultMode": perm.get("defaultMode", "default"), "allow": perm.get("allow", []), "deny": perm.get("deny", []),
            "ask": perm.get("ask", []), "bypass_disabled": perm.get("disableBypassPermissionsMode") == "disable",
            "hooks_disabled": bool(s.get("disableAllHooks")),
            "denied_mcp": [x.get("serverName") if isinstance(x, dict) else x for x in denied],
            "presets": {k: {"title": v[0], "desc": v[1], "rules": v[2], "applied": all(r in perm.get("deny", []) for r in v[2])} for k, v in PRESETS.items()},
            "backups": list_backups(p)[:5]}


def _load_settings(path):
    """Raises on a file that does not parse: treating it as empty would overwrite everything in it."""
    path = Path(path)
    try:
        s = json.loads(path.read_text().strip() or "{}") if path.exists() else {}
    except ValueError as e:
        raise ValueError(f"{path.name} is not valid JSON, so it was left unchanged: {e}")
    if not isinstance(s, dict):
        raise ValueError("settings file is not an object")
    return s


def settings_apply(op, cwd=None):
    """Edit Claude Code settings (global, or a known project's settings.local.json). Always backs up first."""
    path = _project_settings_path(cwd) if cwd else global_settings_path()
    s = _load_settings(path)
    perm = s.setdefault("permissions", {})
    kind = op.get("op")
    if kind == "preset":
        if op["name"] not in PRESETS:
            raise ValueError("unknown preset")
        deny = perm.setdefault("deny", [])
        for r in PRESETS[op["name"]][2]:
            if r not in deny:
                deny.append(r)
    elif kind == "unpreset":
        if op["name"] not in PRESETS:
            raise ValueError("unknown preset")
        perm["deny"] = [r for r in perm.get("deny", []) if r not in PRESETS[op["name"]][2]]
    elif kind in ("add_rule", "remove_rule"):
        lst, rule = op.get("list"), op.get("rule")
        if lst not in ("allow", "deny", "ask") or not isinstance(rule, str) or not re.fullmatch(r"[A-Za-z_*][\w*]*(\(.{0,300}\))?", rule):
            raise ValueError("bad rule")
        cur = perm.setdefault(lst, [])
        if kind == "add_rule" and rule not in cur:
            cur.append(rule)
        if kind == "remove_rule":
            perm[lst] = [r for r in cur if r != rule]
    elif kind == "default_mode":
        if op["mode"] not in MODES:
            raise ValueError("mode not allowed here")       # bypassPermissions is deliberately not offered
        perm["defaultMode"] = op["mode"]
    elif kind == "bypass_disabled":
        if op["value"]:
            perm["disableBypassPermissionsMode"] = "disable"
        else:
            perm.pop("disableBypassPermissionsMode", None)
    elif kind == "hooks_disabled":
        if op["value"]:
            s["disableAllHooks"] = True
        else:
            s.pop("disableAllHooks", None)
    elif kind == "deny_mcp":
        name = op["name"]
        if not isinstance(name, str) or not re.fullmatch(r"[\w.\-]{1,80}", name):
            raise ValueError("bad server name")
        cur = [x for x in (s.get("deniedMcpServers") or []) if (x.get("serverName") if isinstance(x, dict) else x) != name]
        if op["value"]:
            cur.append({"serverName": name})
        s["deniedMcpServers"] = cur
    else:
        raise ValueError("unknown operation")
    if not perm:
        s.pop("permissions", None)
    b = backup(path) if Path(path).exists() else None
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, s)
    return {"ok": True, "backup": b, "path": str(path)}


def settings_undo(cwd=None):
    path = _project_settings_path(cwd) if cwd else global_settings_path()
    return {"ok": True, "restored": restore_latest(path)}


def project_rules(cwds):
    out = []
    for cwd in cwds:
        for name in ("settings.local.json", "settings.json"):
            try:
                p = _project_settings_path(cwd, name)
            except ValueError:
                continue
            perm = (_json(p).get("permissions") or {}) if p.exists() else {}
            if perm.get("allow"):
                out.append({"cwd": cwd, "file": name, "allow": perm["allow"]})
    return out


# ============================================================ process + cgroup control
def _tree_pids(snap):
    return {p["pid"]: p for p in (snap or {}).get("procs", [])}


def proc_action(pid, action, snap, nice=10):
    """Signal a process, but only if it is in Claude's tree right now and still the same program."""
    procs = _tree_pids(snap)
    p = procs.get(pid)
    if not p:
        raise ValueError("that process is not part of Claude's process tree")
    if IS_MAC:
        from . import libproc
        exe = libproc.exe(pid)
        if not exe:
            raise ValueError("process already exited")
    else:
        try:
            exe = os.readlink(f"/proc/{pid}/exe").removesuffix(" (deleted)")
        except OSError:
            raise ValueError("process already exited")
    if exe != p["exe"]:
        raise ValueError("pid was reused by another program; refusing")
    if pid == os.getpid():
        raise ValueError("refusing to act on DeClaude itself")
    if action == "term":
        os.kill(pid, signal.SIGTERM)
    elif action == "kill":
        os.kill(pid, signal.SIGKILL)
    elif action == "stop":
        os.kill(pid, signal.SIGSTOP)
    elif action == "cont":
        os.kill(pid, signal.SIGCONT)
    elif action == "nice":
        if not 1 <= int(nice) <= 19:
            raise ValueError("nice must be 1..19")
        try:
            os.setpriority(os.PRIO_PROCESS, pid, int(nice))
        except PermissionError:
            raise ValueError(f"a normal user can only lower a process's priority (raise its nice value above {os.getpriority(os.PRIO_PROCESS, pid)})")
    else:
        raise ValueError("unknown action")
    return {"ok": True, "pid": pid, "action": action, "role": p["role"]}


def orphans(snap):
    """MCP servers whose agent session is gone (re-parented to init/systemd)."""
    procs = _tree_pids(snap)
    out = []
    for p in procs.values():
        if p["role"] == "mcp server" and p["ppid"] not in procs:
            out.append({"pid": p["pid"], "cmd": p["cmd"][:90], "pss_mb": p["pss_mb"], "age_s": p.get("age_s")})
    return out


def _cg_dirs(paths):
    from . import firewall as fw
    return [fw.CG_ROOT + p for p in (paths if paths is not None else fw.claude_cgroups())]


def scope_state(paths=None):
    if IS_MAC:
        return None
    from . import firewall as fw
    dirs = _cg_dirs(paths)
    def rd(d, f):
        try:
            return open(f"{d}/{f}").read().strip()
        except OSError:
            return None
    st = {"scopes": len(dirs), "frozen": None, "memory_current": 0, "memory_high": None, "pids": 0, "controllers": set()}
    frozen = []
    for d in dirs:
        frozen.append(rd(d, "cgroup.freeze") == "1")
        st["memory_current"] += int(rd(d, "memory.current") or 0)
        st["pids"] += int(rd(d, "pids.current") or 0)
        cm = rd(d, "cpu.max")
        if cm and cm.split()[0] != "max":
            st["cpu_percent"] = round(int(cm.split()[0]) / int(cm.split()[1]) * 100)
        h = rd(d, "memory.high")
        if h not in (None, "max"):
            st["memory_high"] = int(h)
        st["controllers"] |= set((rd(d, "cgroup.controllers") or "").split())
    st["frozen"] = bool(frozen) and all(frozen)
    st["controllers"] = sorted(st["controllers"])
    return st


def _cg_write(path, value):
    """Write a cgroup control file. Some (cpu.max) are root-owned because the cpu controller is not delegated to
    users: fall back to a narrow `sudo tee`, only for files directly inside a Claude scope directory."""
    try:
        with open(path, "w") as f:
            f.write(value)
        return
    except PermissionError:
        pass
    from . import firewall as fw
    parent, name = os.path.split(os.path.realpath(path))
    if name not in ("cpu.max", "cpu.weight", "memory.high", "memory.max", "pids.max", "cgroup.freeze") or \
            os.path.dirname(parent) + "/" != os.path.realpath(fw.CG_ROOT + fw.APP_SLICE) + "/":
        raise PermissionError(f"refusing privileged write to {path}")
    r = subprocess.run(["sudo", "-n", "tee", path], input=value, capture_output=True, text=True, timeout=10)
    if r.returncode:
        raise PermissionError(r.stderr.strip() or "sudo tee failed")


def scope_control(action, value=None, paths=None):
    if IS_MAC:
        raise ValueError("resource caps are not available on macOS")
    dirs = _cg_dirs(paths)
    if not dirs:
        raise ValueError("no Claude process group is running")
    for d in dirs:
        if action == "freeze":
            _cg_write(f"{d}/cgroup.freeze", "1")
        elif action == "thaw":
            _cg_write(f"{d}/cgroup.freeze", "0")
        elif action == "cpu_max":
            if not os.path.exists(f"{d}/cpu.max"):
                raise ValueError("the CPU controller is not enabled for Claude's group on this system right now")
            if value in (None, 0, "max"):
                _cg_write(f"{d}/cpu.max", "max 100000")
            else:
                pct = int(value)
                if not 10 <= pct <= 1600:
                    raise ValueError("CPU cap must be between 10% and 1600% (100% = one core)")
                _cg_write(f"{d}/cpu.max", f"{pct * 1000} 100000")
        elif action == "memory_high":
            v = "max" if value in (None, 0, "max") else str(int(value))
            if v != "max" and int(v) < 256 * 1024 * 1024:
                raise ValueError("memory cap must be at least 256 MB")
            _cg_write(f"{d}/memory.high", v)
        else:
            raise ValueError("unknown scope action")
    return {"ok": True, "state": scope_state(paths)}
