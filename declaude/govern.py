"""Governing Claude Code: instructions, output styles, authorship, skills, plugins, MCP servers, privacy switches.

Every setting and key here was checked against both the installed Claude Code binary and Anthropic's settings reference.
Writes go through manage.edit_settings (backup first, atomic, undoable). MCP servers are changed only through the
official `claude mcp` CLI, because running sessions rewrite ~/.claude.json constantly and a hand edit would race them."""
import json, os, re, shutil, stat, subprocess
from pathlib import Path
from . import manage as M
from .manage import claude_home, claude_json, _json, backup, atomic_write_text, edit_settings, known_projects, trash, _inside

# ============================================================ small parsers
def parse_frontmatter(text):
    """{'name':..., 'description':...} from a leading ---/--- block. Handles `key: >` folded multi-line values."""
    out = {}
    if not text.startswith("---"):
        return out
    end = text.find("\n---", 3)
    if end < 0:
        return out
    key, buf = None, []
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if m and not line.startswith(" "):
            if key:
                out[key] = " ".join(buf).strip()
            key, buf = m.group(1), [m.group(2).strip().lstrip(">|").strip()]
        elif key:
            buf.append(line.strip())
    if key:
        out[key] = " ".join(buf).strip()
    return out


# ============================================================ instructions (CLAUDE.md)
BLOCKS = {
    "authorship": ("Authorship and ownership",
        "The user is the sole author and owner of everything produced in this repository and in this conversation.\n"
        "- Never add Co-Authored-By trailers, \"Generated with\" lines, AI-attribution comments, or credits to Claude or Anthropic in commits, pull requests, code comments, documentation, changelogs or release notes.\n"
        "- Never set the git author or committer identity to Claude or Anthropic. Commit as the repository's configured user.\n"
        "- Do not describe work as AI-generated in any file or message that will leave this machine unless the user asks."),
    "codebase": ("Protect the codebase",
        "Treat all code and data in this repository as confidential.\n"
        "- Do not send code, file contents or secrets to any third-party service, URL, paste site or package registry unless the user explicitly asks.\n"
        "- Ask before any command that uploads files or adds a git remote (curl -T, scp, rsync to a remote host, git push to a new remote).\n"
        "- Do not read files outside the project directory unless asked. Never print secrets; refer to them by name."),
}


def _mark(name, kind):
    return f"<!-- declaude:{name}:{kind} -->"


def block_status(text):
    return {n: (_mark(n, "begin") in text) for n in list(BLOCKS) + ["custom"]}


def instruction_paths():
    """Global file plus the CLAUDE.md of every project Claude Code knows. Nothing else is ever read or written."""
    out = [claude_home() / "CLAUDE.md"]
    for proj in known_projects():
        out.append(Path(proj) / "CLAUDE.md")
    return out


def _check_instruction_path(path):
    p = Path(path)
    if str(p) not in {str(x) for x in instruction_paths()}:
        raise ValueError("not a known instructions file")
    return p


def read_instructions(path):
    p = _check_instruction_path(path)
    return p.read_text(errors="replace") if p.exists() else ""


def write_instructions(path, text):
    p = _check_instruction_path(path)
    if not isinstance(text, str) or len(text) > 200_000:
        raise ValueError("instructions must be text under 200 KB")
    b = backup(p) if p.exists() else None
    atomic_write_text(p, text)
    return {"ok": True, "backup": b}


def undo_instructions(path):
    p = _check_instruction_path(path)
    return {"ok": True, "restored": M.restore_latest(p)}


def set_block(path, name, enabled, text=None):
    """Turn a managed block on or off inside a CLAUDE.md without touching anything the user wrote around it."""
    cur = read_instructions(path)
    if name not in BLOCKS and name != "custom":
        raise ValueError("unknown block")
    begin, end = _mark(name, "begin"), _mark(name, "end")
    pat = re.compile(re.escape(begin) + r".*?" + re.escape(end) + r"\n?", re.S)
    base = pat.sub("", cur).rstrip("\n")
    if enabled:
        body = (text if name == "custom" else BLOCKS[name][1])
        if name == "custom" and not (isinstance(body, str) and body.strip()):
            raise ValueError("custom instructions cannot be empty")
        if len(body) > 20_000:
            raise ValueError("block too long")
        title = "Custom instructions" if name == "custom" else BLOCKS[name][0]
        base = (base + "\n\n" if base else "") + f"{begin}\n## {title}\n\n{body.strip()}\n{end}\n"
    else:
        base = base + "\n" if base else ""
    return write_instructions(path, base)


def custom_block_text(text):
    m = re.search(re.escape(_mark("custom", "begin")) + r"\n## Custom instructions\n\n(.*?)\n" + re.escape(_mark("custom", "end")), text, re.S)
    return m.group(1) if m else ""


# ============================================================ output styles (a saved system-prompt layer)
BUILTIN_STYLES = ("default", "Explanatory", "Learning")


def styles_dir():
    return claude_home() / "output-styles"


def _slug(name):
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", name.strip()).strip("-.").lower()
    if not s or len(s) > 60:
        raise ValueError("style name must be 1-60 characters")
    return s


def list_styles():
    out = []
    try:
        for e in sorted(os.scandir(styles_dir()), key=lambda e: e.name):
            if e.name.endswith(".md"):
                t = Path(e.path).read_text(errors="replace"); fm = parse_frontmatter(t)
                body = t.split("\n---", 1)[-1].lstrip("-\n") if t.startswith("---") else t
                out.append({"name": fm.get("name") or e.name[:-3], "file": e.name, "description": fm.get("description", ""),
                            "keep_coding": fm.get("keep-coding-instructions", "").lower() == "true", "body": body.strip()[:20000]})
    except OSError:
        pass
    return out


def write_style(name, description, body, keep_coding=True):
    if not isinstance(body, str) or not body.strip() or len(body) > 50_000:
        raise ValueError("style instructions must be 1-50000 characters")
    description = re.sub(r"\s+", " ", description or "").strip()[:200]
    slug = _slug(name)
    nm = re.sub(r"[\r\n:]+", " ", name).strip()
    p = styles_dir() / f"{slug}.md"
    if p.exists():
        backup(p)
    atomic_write_text(p, f"---\nname: {nm}\ndescription: {description}\nkeep-coding-instructions: {'true' if keep_coding else 'false'}\n---\n\n{body.strip()}\n")
    return {"ok": True, "file": p.name}


def delete_style(file):
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,70}\.md", file or ""):
        raise ValueError("bad style file")
    p = styles_dir() / file
    if not (p.is_file() and _inside(p, styles_dir())):
        raise ValueError("no such style")
    trash(p)
    return {"ok": True}


def set_active_style(name):
    valid = set(BUILTIN_STYLES) | {s["name"] for s in list_styles()}
    if name is not None and name not in valid:
        raise ValueError("unknown output style")
    def fn(s):
        if name in (None, "default"):
            s.pop("outputStyle", None)
        else:
            s["outputStyle"] = name
    return edit_settings(fn)


# ============================================================ authorship / attribution
GIT_BOT = re.compile(r"claude|anthropic", re.I)
TRAILER = re.compile(r"^\s*co-authored-by:.*(claude|anthropic)", re.I | re.M)
GENERATED = re.compile(r"generated with.*claude", re.I)


def _adds_credit(ps):
    """Would these project settings make Claude Code add its credit line?"""
    if "attribution" in ps:
        a = ps["attribution"]
        if a is False:
            return False
        if isinstance(a, dict):
            return a.get("commit", None) != "" or a.get("pr", None) != ""      # a missing key means the default credit text
        return True
    return ps.get("includeCoAuthoredBy") is True


def attribution_state(cwds=None):
    s = _json(M.global_settings_path())
    a = s.get("attribution")
    if a is None:
        mode = "default"
    elif a is False or (isinstance(a, dict) and a.get("commit") == "" and a.get("pr") == "" and a.get("sessionUrl") is False):
        mode = "removed"
    else:
        mode = "custom"
    overrides = []
    gpath = os.path.realpath(M.global_settings_path())
    for cwd in (cwds if cwds is not None else known_projects()):
        # Claude Code reads the private local file first, then the shared one. The effective setting is the first that says anything.
        # A project rooted at the home folder has .claude/settings.json == your global file: that is not an override of itself.
        for name in ("settings.local.json", "settings.json"):
            p = Path(cwd) / ".claude" / name
            if not p.exists() or os.path.realpath(p) == gpath:
                continue
            ps = _json(p)
            if "attribution" in ps or ps.get("includeCoAuthoredBy") is not None:
                if _adds_credit(ps):
                    overrides.append({"cwd": cwd, "file": name, "attribution": ps.get("attribution"), "includeCoAuthoredBy": ps.get("includeCoAuthoredBy")})
                break
    return {"mode": mode, "raw": a, "commit": (a or {}).get("commit") if isinstance(a, dict) else "",
            "pr": (a or {}).get("pr") if isinstance(a, dict) else "", "include_git_instructions": s.get("includeGitInstructions", True),
            "legacy_include_coauthored": s.get("includeCoAuthoredBy"), "project_overrides": overrides}


def set_attribution(mode, commit="", pr="", cwd=None):
    if mode not in ("removed", "custom", "default"):
        raise ValueError("bad mode")
    for t in (commit, pr):
        if not isinstance(t, str) or len(t) > 500:
            raise ValueError("attribution text too long")
    def fn(s):
        if mode == "removed":
            # the form every Claude Code version accepts: empty strings and no session link
            s["attribution"] = {"commit": "", "pr": "", "sessionUrl": False}
            if s.get("includeCoAuthoredBy") is not None:
                s["includeCoAuthoredBy"] = False
        elif mode == "custom":
            s["attribution"] = {"commit": commit, "pr": pr, "sessionUrl": False}
        else:
            s.pop("attribution", None)
    return edit_settings(fn, cwd, "settings.local.json") if cwd else edit_settings(fn)


def _git(repo, *args, timeout=30):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=timeout)


def repos():
    seen, out = set(), []
    for proj in known_projects():
        if not (Path(proj) / ".git").exists():
            continue
        top = _git(proj, "rev-parse", "--show-toplevel").stdout.strip()
        if top and top not in seen:
            seen.add(top); out.append(top)
    return out


HOOK_MARK = "declaude:strip-attribution"
HOOK = f"""#!/bin/sh
# {HOOK_MARK}  (installed by DeClaude; safe to delete, or use DeClaude to remove it)
# Removes Claude/Anthropic co-author trailers and "Generated with" lines from every commit message,
# then runs the repository's original commit-msg hook if there was one.
f="$1"
if [ -f "$f" ]; then
  tmp=$(mktemp) || exit 0
  grep -v -i -E '^[[:space:]]*co-authored-by:.*(claude|anthropic)|generated with.*claude' "$f" > "$tmp"
  awk '{{a[NR]=$0}} END{{n=NR; while (n>0 && a[n] ~ /^[[:space:]]*$/) n--; for (i=1;i<=n;i++) print a[i]}}' "$tmp" > "$f"
  rm -f "$tmp"
fi
orig="$(dirname "$0")/commit-msg.declaude-orig"
[ -x "$orig" ] && exec "$orig" "$@"
exit 0
"""


def _hook_path(repo):
    r = _git(repo, "rev-parse", "--path-format=absolute", "--git-path", "hooks/commit-msg")
    if r.returncode:
        raise ValueError("not a git repository")
    return Path(r.stdout.strip())


def hook_blocked(repo):
    """Why DeClaude will not touch this repository's hooks, or None. A hooks folder inside the working tree (husky and
    similar via core.hooksPath) belongs to the project and is often tracked, so DeClaude never writes there."""
    p = _hook_path(repo)
    gitdir = _git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    if not gitdir or not os.path.realpath(p).startswith(os.path.realpath(gitdir) + os.sep):
        hp = _git(repo, "config", "--get", "core.hooksPath").stdout.strip()
        return f"uses a shared hooks folder ({hp or 'outside .git'}), which belongs to the project"
    return None


def hook_status(repo):
    p = _hook_path(repo)
    ours = p.exists() and HOOK_MARK in p.read_text(errors="ignore")
    return {"installed": ours, "chained": ours and p.with_name("commit-msg.declaude-orig").exists(), "path": str(p)}


def _check_repo(repo):
    if str(Path(repo)) not in set(repos()):
        raise ValueError("not one of your Claude projects' repositories")


def install_hook(repo):
    _check_repo(repo)
    why = hook_blocked(repo)
    if why:
        raise ValueError(f"not changed: this repository {why}")
    p = _hook_path(repo)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists() and HOOK_MARK not in p.read_text(errors="ignore"):
        orig = p.with_name("commit-msg.declaude-orig")
        if orig.exists():
            raise ValueError("an original hook is already parked; refusing to overwrite it")
        os.replace(p, orig)
    p.write_text(HOOK)
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return hook_status(repo)


def remove_hook(repo):
    _check_repo(repo)
    why = hook_blocked(repo)
    if why:
        raise ValueError(f"not changed: this repository {why}")
    p = _hook_path(repo)
    if p.exists() and HOOK_MARK in p.read_text(errors="ignore"):
        p.unlink()
        orig = p.with_name("commit-msg.declaude-orig")
        if orig.exists():
            os.replace(orig, p)
    return hook_status(repo)


def audit_repos(limit=500):
    """Count commits that carry Claude credit, per repo. Read-only: nothing in any repository is changed."""
    out = []
    for top in repos():
        r = _git(top, "log", "-n", str(limit), "--format=%H%x1f%an%x1f%ae%x1f%B%x1e", timeout=45)
        n = co = gen = authored = 0; samples = []
        for c in r.stdout.split("\x1e"):
            if not c.strip():
                continue
            n += 1
            f = c.split("\x1f")
            body = f[3] if len(f) > 3 else ""
            hit = False
            if TRAILER.search(body): co += 1; hit = True
            if GENERATED.search(body): gen += 1; hit = True
            if len(f) > 2 and (GIT_BOT.search(f[2]) or f[1].strip().lower() == "claude"): authored += 1; hit = True
            if hit and len(samples) < 4:
                samples.append(f[0].strip()[:9])
        ident = " ".join(_git(top, "config", k).stdout.strip() for k in ("user.name", "user.email"))
        h = hook_status(top)
        out.append({"repo": top, "commits": n, "coauthor": co, "generated": gen, "authored": authored, "samples": samples,
                    "identity_is_claude": bool(GIT_BOT.search(ident)), "hook": h["installed"], "hook_chained": h["chained"], "hook_blocked": hook_blocked(top)})
    out.sort(key=lambda r: -(r["coauthor"] + r["generated"] + r["authored"]))
    return out


def hook_all(enable=True):
    """Guard (or unguard) every repository, one by one. A repository that cannot be changed is skipped and reported, never forced."""
    done, skipped = 0, []
    for r in repos():
        try:
            (install_hook if enable else remove_hook)(r); done += 1
        except ValueError as e:
            skipped.append({"repo": r, "reason": str(e).replace("not changed: ", "")})
    return {"ok": True, "repos": done, "skipped": skipped,
            "note": f"{done} repositor{'y' if done == 1 else 'ies'} {'guarded' if enable else 'unguarded'}" + (f", {len(skipped)} skipped (they use a hooks folder inside the project)" if skipped else "")}


def rewrite_command(repo):
    """The command that removes the credit lines from history. Shown to the user, never run by DeClaude."""
    return ("# Run on a FRESH CLONE. This rewrites history: every collaborator must re-clone, and you must force-push.\n"
            "git filter-repo --force --message-callback '\n"
            "import re\n"
            "m = re.sub(rb\"(?im)^[ \\t]*co-authored-by:.*(claude|anthropic).*\\n?\", b\"\", message)\n"
            "m = re.sub(rb\"(?im)^.*generated with.*claude.*\\n?\", b\"\", m)\n"
            "return m.rstrip() + b\"\\n\"\n'")


# ============================================================ skills
def skills_dir():
    return claude_home() / "skills"


def skills_view():
    s = _json(M.global_settings_path()); ov = s.get("skillOverrides") or {}
    out = []
    try:
        for e in sorted(os.scandir(skills_dir()), key=lambda e: e.name):
            f = Path(e.path) / "SKILL.md"
            if e.is_dir() and f.exists():
                fm = parse_frontmatter(f.read_text(errors="replace")[:6000])
                nm = fm.get("name") or e.name
                out.append({"name": nm, "dir": e.name, "description": (fm.get("description") or "")[:240], "state": ov.get(nm, "on"),
                            "kb": round(M.dir_size(e.path) / 1024)})
    except OSError:
        pass
    parked = []
    try:
        parked = sorted(d.name for d in os.scandir(claude_home() / "skills-unused-backup") if d.is_dir())
    except OSError:
        pass
    return {"skills": out, "parked": parked, "shell_exec_disabled": bool(s.get("disableSkillShellExecution"))}


def set_skill(name, state):
    if state not in ("on", "name-only", "user-invocable-only", "off"):
        raise ValueError("bad skill state")
    if not re.fullmatch(r"[\w.\- ]{1,100}", name or ""):
        raise ValueError("bad skill name")
    if name not in {x["name"] for x in skills_view()["skills"]}:
        raise ValueError("no such skill")
    def fn(s):
        ov = s.setdefault("skillOverrides", {})
        if state == "on":
            ov.pop(name, None)
        else:
            ov[name] = state
        if not ov:
            s.pop("skillOverrides", None)
    return edit_settings(fn)


# ============================================================ plugins
def plugins_view():
    reg = _json(claude_home() / "plugins" / "installed_plugins.json").get("plugins") or {}
    en = _json(M.global_settings_path()).get("enabledPlugins") or {}
    out = []
    for pid, recs in reg.items():
        rec = recs[0] if recs else {}
        root = Path(rec.get("installPath") or "")
        def count(sub, pat="*"):
            try:
                return len([x for x in (root / sub).glob(pat)]) if (root / sub).is_dir() else 0
            except OSError:
                return 0
        mcp = 0
        mj = _json(root / ".mcp.json") if (root / ".mcp.json").exists() else {}
        mcp = len(mj.get("mcpServers") or mj) if isinstance(mj, dict) else 0
        out.append({"id": pid, "version": rec.get("version"), "scope": rec.get("scope"), "enabled": en.get(pid), "present": root.is_dir(),
                    "skills": count("skills", "*/SKILL.md"), "commands": count("commands", "*.md"), "agents": count("agents", "*.md"),
                    "hooks": 1 if (root / "hooks").is_dir() else 0, "mcp": mcp})
    out.sort(key=lambda p: (p["enabled"] is False, p["id"]))
    return out


def set_plugin(pid, enabled):
    if pid not in {p["id"] for p in plugins_view()}:
        raise ValueError("not an installed plugin")
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false")
    return edit_settings(lambda s: s.setdefault("enabledPlugins", {}).__setitem__(pid, enabled))


# ============================================================ MCP servers (through the official CLI only)
def claude_bin():
    if os.environ.get("DECLAUDE_CLAUDE_BIN"):
        return os.environ["DECLAUDE_CLAUDE_BIN"]
    cands = sorted(Path(M.desktop_home() / "claude-code").glob("*/*/claude"))
    if cands:
        return str(cands[-1])
    from .macos import IS_MAC
    if IS_MAC:
        for p in (M.HOME / ".local/bin/claude", Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")):
            if p.is_file() and os.access(p, os.X_OK):
                return str(p)
    return shutil.which("claude")


def _run_cli(args, cwd=None, home=None):
    b = claude_bin()
    if not b:
        raise RuntimeError("the claude command was not found")
    env = dict(os.environ)
    if home:
        env["HOME"] = str(home)
    r = subprocess.run([b, "mcp", *args], capture_output=True, text=True, timeout=60, cwd=cwd, env=env)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[:300] or "claude mcp failed")
    return r.stdout.strip()


def _scope_cwd(scope, cwd):
    if scope not in ("user", "local", "project"):
        raise ValueError("bad scope")
    if scope == "user":
        return None
    if cwd not in known_projects() or not os.path.isdir(cwd):
        raise ValueError("unknown project")
    return cwd


def mcp_add(spec, home=None):
    name = spec.get("name", "")
    if not re.fullmatch(r"[A-Za-z0-9][\w.\-]{0,63}", name):
        raise ValueError("server name: letters, digits, . _ - (max 64)")
    scope = spec.get("scope", "user"); cwd = _scope_cwd(scope, spec.get("cwd"))
    kind = spec.get("transport")
    if kind == "stdio":
        cmd = spec.get("command", "")
        if not isinstance(cmd, str) or not cmd.strip() or "\n" in cmd:
            raise ValueError("a command is required")
        args = spec.get("args") or []
        if not (isinstance(args, list) and len(args) <= 50 and all(isinstance(a, str) and len(a) <= 500 for a in args)):
            raise ValueError("bad arguments")
        env = spec.get("env") or {}
        if not all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) and isinstance(v, str) and len(v) <= 4000 for k, v in env.items()):
            raise ValueError("bad environment variable")
        body = {"type": "stdio", "command": cmd.strip(), "args": args, "env": env}
    elif kind in ("http", "sse"):
        url = spec.get("url", "")
        if not re.fullmatch(r"https?://[^\s]{3,500}", url or ""):
            raise ValueError("a http(s) URL is required")
        hdr = spec.get("headers") or {}
        if not all(re.fullmatch(r"[A-Za-z0-9-]{1,60}", k) and isinstance(v, str) and len(v) <= 4000 for k, v in hdr.items()):
            raise ValueError("bad header")
        body = {"type": kind, "url": url, "headers": hdr}
    else:
        raise ValueError("transport must be stdio, http or sse")
    _run_cli(["add-json", name, json.dumps(body), "-s", scope], cwd, home)
    return {"ok": True, "name": name, "scope": scope}


def mcp_remove(name, scope="user", cwd=None, home=None):
    if not re.fullmatch(r"[A-Za-z0-9][\w.\-]{0,63}", name or ""):
        raise ValueError("bad server name")
    _run_cli(["remove", name, "-s", scope], _scope_cwd(scope, cwd), home)
    return {"ok": True}


# ============================================================ privacy and protection switches
SWITCHES = [
    # id, title, description, kind, key, protective_value
    ("nonessential", "Block all nonessential traffic", "Turns off telemetry, error reporting, update checks and the feedback command in one switch.", "env", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1"),
    ("telemetry", "Opt out of telemetry", "Claude Code sends no usage telemetry.", "env", "DISABLE_TELEMETRY", "1"),
    ("feedback", "Disable /feedback, /bug and /share", "These report your session to the vendor.", "env", "DISABLE_FEEDBACK_COMMAND", "1"),
    ("webfetch", "Disable the WebFetch tool", "Agents cannot fetch URLs, which closes a path for sending data out. Web search stays available.", "env", "CLAUDE_CODE_DISABLE_WEB_FETCH", "1"),
    ("autoupdate", "Stop automatic updates", "You stay on this version until you update by hand. Security fixes will not arrive on their own.", "env", "DISABLE_AUTOUPDATER", "1"),
    ("gitinstr", "Do not teach Claude how to write commits and PRs", "Removes the built-in commit and PR instructions and the git status snapshot from Claude's context.", "setting", "includeGitInstructions", False),
    ("automemory", "Turn off auto memory", "Claude stops writing notes about you and your projects into memory files.", "setting", "autoMemoryEnabled", False),
    ("skillshell", "Block shell commands inside skills", "Skills and custom commands cannot run inline shell.", "setting", "disableSkillShellExecution", True),
]


def switches_state():
    s = _json(M.global_settings_path()); env = s.get("env") or {}
    out = []
    for sid, title, desc, kind, key, prot in SWITCHES:
        cur = env.get(key) if kind == "env" else s.get(key)
        out.append({"id": sid, "title": title, "desc": desc, "on": cur == prot if cur is not None else False, "kind": kind, "key": key})
    return {"switches": out, "cleanup_days": s.get("cleanupPeriodDays"), "path": str(M.global_settings_path())}


def set_switch(sid, on):
    spec = next((x for x in SWITCHES if x[0] == sid), None)
    if not spec:
        raise ValueError("unknown switch")
    _, _, _, kind, key, prot = spec
    def fn(s):
        if kind == "env":
            env = s.setdefault("env", {})
            if on: env[key] = prot
            else: env.pop(key, None)
            if not env: s.pop("env", None)
        else:
            if on: s[key] = prot
            else: s.pop(key, None)
    return edit_settings(fn)


def set_cleanup_days(days):
    if days is not None and not (isinstance(days, int) and 1 <= days <= 3650):
        raise ValueError("retention must be between 1 and 3650 days")
    def fn(s):
        if days is None: s.pop("cleanupPeriodDays", None)
        else: s["cleanupPeriodDays"] = days
    return edit_settings(fn)


# ============================================================ one view for the UI
def state(include_audit=True):
    gp = claude_home() / "CLAUDE.md"
    gtext = gp.read_text(errors="replace") if gp.exists() else ""
    return {"instructions": {"global_path": str(gp), "global_text": gtext, "blocks": block_status(gtext), "custom": custom_block_text(gtext),
                             "blocks_info": {k: {"title": v[0], "text": v[1]} for k, v in BLOCKS.items()},
                             "projects": [{"path": str(Path(p) / "CLAUDE.md"), "project": p, "exists": (Path(p) / "CLAUDE.md").exists()} for p in known_projects() if os.path.isdir(p)]},
            "styles": {"list": list_styles(), "active": _json(M.global_settings_path()).get("outputStyle") or "default", "builtin": list(BUILTIN_STYLES)},
            "attribution": attribution_state(), "audit": audit_repos() if include_audit else [], "rewrite_cmd": rewrite_command(None),
            "skills": skills_view(), "plugins": plugins_view(), "switches": switches_state()}
