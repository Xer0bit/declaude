"""Demo data: a believable, entirely fictional Claude setup, so the app can be shown (screenshots, trying it out)
without exposing a real machine. `declaude serve --demo` serves this instead of reading /proc."""
import math, random, sys, time
from . import inspector as I
if sys.platform == "darwin":
    from . import inspector_mac as I

MAC = sys.platform == "darwin"
HOME = "/Users/dev" if MAC else "/home/dev"
EXE_MAIN = "/Applications/Claude.app/Contents/MacOS/Claude" if MAC else "/usr/lib/claude-desktop/claude-desktop"
CODE = f"{HOME}/.local/bin/claude" if MAC else f"{HOME}/.config/Claude/claude-code/2.1/claude"
_MAC_SUBS = [("/home/dev", HOME),
             ("~/.config/Claude", "~/Library/Application Support/Claude"),
             ("/usr/lib/claude-desktop/resources/chrome-native-host", "/Applications/Claude.app/Contents/Resources/chrome-native-host"),
             ("/usr/share/applications/com.anthropic.Claude.desktop", "~/Library/LaunchAgents/dev.anthropic.claude.plist"),
             ("/run/user/1000/claude-cowork-vm.sock", "/tmp/claude-cowork-vm.sock")]


def _m(obj):
    if not MAC:
        return obj
    if isinstance(obj, str):
        for a, b in _MAC_SUBS:
            obj = obj.replace(a, b)
        return obj
    if isinstance(obj, list):
        return [_m(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _m(v) for k, v in obj.items()}
    return obj


def _proc(pid, ppid, exe, cmd, parent_role, cpu, pss, thr, cpu_t, age, cwd=None, seccomp="0"):
    role, why = I._role(pid, cmd, exe, parent_role)
    return {"pid": pid, "ppid": ppid, "role": role, "why": why, "exe": exe, "cmd": cmd, "stale_binary": False, "cpu": cpu,
            "pss_mb": pss, "threads": thr, "cpu_time_s": cpu_t, "age_s": age, "cwd": cwd, "seccomp": seccomp,
            "nonewprivs": "0", "origin": "Claude Desktop"}


def snapshot():
    P = [_proc(4100, 1, EXE_MAIN, f"{EXE_MAIN}", None, 3.1, 342.0, 44, 612.4, 5400),
         _proc(4132, 4100, EXE_MAIN, f"{EXE_MAIN} --type=renderer", "desktop main", 7.9, 508.3, 27, 1340.2, 5390, None, "2"),
         _proc(4129, 4100, EXE_MAIN, f"{EXE_MAIN} --type=gpu-process", "desktop main", 1.4, 186.0, 14, 210.8, 5395),
         _proc(4140, 4100, EXE_MAIN, f"{EXE_MAIN} --type=utility --utility-sub-type=network.mojom.NetworkService", "desktop main", 0.6, 88.1, 12, 40.2, 5394)]
    n = 4200
    for cwd, extra in (("~/code/webapp", 3), ("~/code/billing-api", 5), ("~/code/infra", 2)):
        full = cwd.replace("~", HOME)
        sess = n; n += 1
        P.append(_proc(sess, 4100, CODE, f"{CODE} --args-from-env", "desktop main", round(random.Random(sess).uniform(.2, 2.4), 1), 138.0 + extra * 9, 21, 88.0, 3100, full))
        for name, cmd in (("github", "node /home/dev/.claude/mcp/github/server.mjs"), ("postgres", "node /home/dev/.claude/mcp/postgres/server.mjs"),
                          ("filesystem", "node /home/dev/.claude/mcp/files/server.mjs")):
            P.append(_proc(n, sess, "/usr/bin/node", cmd, "claude code", 0.1, 36.0, 11, 4.0, 3090, full)); n += 1
        for _ in range(extra - 2):
            P.append(_proc(n, sess, "/usr/bin/rg", "rg --hidden -n TODO", "claude code", 0.0, 0.2, 1, 0.1, 40, full)); n += 1
    tc = round(sum(p["cpu"] or 0 for p in P), 1); tp = round(sum(p["pss_mb"] for p in P), 1)
    return _m({"ts": time.time(), "procs": P, "total_cpu": tc, "total_pss_mb": tp, "count": len(P)})


def history(snap):
    now, rnd = time.time(), random.Random(7)
    out = []
    for i in range(150):
        t = now - (150 - i) * 2
        cpu = 6 + 5 * math.sin(i / 9) + rnd.random() * 5 + (28 if 90 < i < 102 else 0)
        ram = snap["total_pss_mb"] * (0.93 + 0.07 * i / 150) + rnd.random() * 12
        out.append((t, round(cpu, 1), round(ram, 1), snap["count"]))
    return out


def access(snap):
    sess = [p for p in snap["procs"] if p["role"] == "claude code"]
    cwds = [p["cwd"] for p in sess]
    perm = {"global": {"defaultMode": "default (ask)", "allow": [], "deny": [], "ask": [], "model": "claude-sonnet",
                       "autoMode": {"environment": ["trusted repos"], "soft_deny": ["rm -rf", "git push --force"]}},
            "hooks": [{"event": "PreToolUse", "matcher": "Bash", "type": "command", "command": "~/.claude/hooks/audit-bash.sh"},
                      {"event": "PostToolUse", "matcher": "Edit|Write", "type": "command", "command": "prettier --write \"$CLAUDE_FILE\""},
                      {"event": "Stop", "matcher": "*", "type": "command", "command": "~/.claude/hooks/notify.sh"}],
            "plugins": [{"name": "typescript-lsp", "enabled": True}], "marketplaces": [],
            "projects": [{"cwd": cwds[0], "trusted": True, "allowedTools": [], "mcp": ["github"], "exists": True,
                          "local": {".claude/settings.local.json": {"allow": ["Bash(npm run test:*)", "Bash(git diff:*)", "Bash(git status)", "Read(./src/**)", "Edit(./src/**)", "WebFetch(domain:docs.example.com)"], "deny": [], "mode": None, "hooks": []}}},
                         {"cwd": cwds[1], "trusted": True, "allowedTools": [], "mcp": ["postgres"], "exists": True, "local": {}},
                         {"cwd": cwds[2], "trusted": False, "allowedTools": [], "mcp": [], "exists": True, "local": {}}]}
    mcp = [{"scope": "all projects", "name": "github", "kind": "http", "target": "https://api.githubcopilot.com/mcp/", "env_names": [], "secret_env": [], "header_names": ["Authorization"], "running": None, "denied": False},
           {"scope": "all projects", "name": "postgres", "kind": "stdio", "target": "node /home/dev/.claude/mcp/postgres/server.mjs", "env_names": ["DATABASE_URL"], "secret_env": ["DATABASE_URL"], "header_names": [], "running": True, "denied": False},
           {"scope": "all projects", "name": "filesystem", "kind": "stdio", "target": "node /home/dev/.claude/mcp/files/server.mjs", "env_names": [], "secret_env": [], "header_names": [], "running": True, "denied": False},
           {"scope": "~/code/webapp", "name": "browser-tools", "kind": "stdio", "target": "npx -y browser-tools-mcp", "env_names": [], "secret_env": [], "header_names": [], "running": False, "denied": False}]
    desktop = {"prefs": {"chromeExtension": {"pairedDeviceId": "demo", "pairedDeviceName": "Work browser"}, "coworkBrowserToolsEnabled": True,
                         "coworkPreferredBrowser": "built_in", "launchPreviewAllowedOrigins": ["https://app.example.com", "https://checkout.example.com"]},
               "files_path": f"{HOME}/Documents/Claude", "machine_id_in_claude_json": True, "user_id_in_claude_json": True,
               "native_hosts": [{"browser": "google-chrome", "name": "com.anthropic.claude_browser_extension", "binary": "/usr/lib/claude-desktop/resources/chrome-native-host",
                                 "extensions": ["chrome-extension://aaaabbbbccccddddeeeeffffgggghhhh/", "chrome-extension://iiiijjjjkkkkllllmmmmnnnnoooopppp/"]}]}
    listening = [{"pid": p["pid"], "port": 40000 + i * 311, "scope": "loopback"} for i, p in enumerate(sess)] + \
                [{"pid": 4100, "port": None, "scope": "unix", "path": "/run/user/1000/claude-cowork-vm.sock"}]
    a = {"perm": perm, "mcp": mcp, "desktop": desktop, "listening": listening, "sensitive_open": [],
         "env_exposure": {4100: [], sess[0]["pid"]: ["CLAUDE_CODE_OAUTH_TOKEN", "SSH_AUTH_SOCK"], sess[1]["pid"]: ["CLAUDE_CODE_OAUTH_TOKEN", "SSH_AUTH_SOCK", "DATABASE_URL"]},
         "persistence": ([{"kind": "launchd agent", "path": f"{HOME}/Library/LaunchAgents/dev.anthropic.claude.plist"}] if MAC else
                         [{"kind": "URL handler", "path": "/usr/share/applications/com.anthropic.Claude.desktop"}]),
         "disk": [{"label": "Claude Desktop data", "path": "~/.config/Claude", "mb": 3900, "top": [{"mb": 1700, "path": "~/.config/Claude/Partitions"}, {"mb": 1400, "path": "~/.config/Claude/Cache"}]},
                  {"label": "Claude Code data (~/.claude)", "path": "~/.claude", "mb": 5200, "top": [{"mb": 4300, "path": "~/.claude/projects"}, {"mb": 610, "path": "~/.claude/plugins"}]}]}
    a["findings"] = I.findings(snap, a)
    return _m(a)


def events():
    rnd = random.Random(3); now = time.time()
    spec = [("api.anthropic.com", "allow", "claude", 9), ("claude.ai", "allow", "claude-desktop", 5), ("assets-proxy.anthropic.com", "allow", "claude-desktop", 4),
            ("bridge.claudeusercontent.com", "block", "claude-desktop", 7), ("o1137.ingest.sentry.io", "block", "claude-desktop", 2),
            ("http-intake.logs.us5.datadoghq.com", "block", "claude", 3), ("api.github.com", "allow", "claude", 5), ("registry.npmjs.org", "allow", "node", 3),
            ("mcp-proxy.anthropic.com", "allow", "claude", 2), ("downloads.claude.ai", "allow", "claude-desktop", 1), ("stitch.example-mcp.dev", "allow", "claude", 2)]
    ev, i = [], 0
    for host, act, proc, n in spec:
        for _ in range(n):
            i += 1
            ev.append({"id": i, "ts": now - rnd.uniform(5, 1500), "host": host, "port": 443, "kind": "tls", "action": act, "rule": "demo", "pid": 1,
                       "proc": proc, "up": 0 if act == "block" else rnd.randint(900, 40000), "down": 0 if act == "block" else rnd.randint(2000, 900000), "state": "closed"})
    ev.sort(key=lambda e: e["ts"])
    for k, e in enumerate(ev, 1): e["id"] = k
    return ev


def firewall():
    if MAC:
        return {"active": False, "available": False, "reason": "not available on macOS", "drops_packets": 0, "drops_bytes": 0,
                "covered_ids": [], "rules": "", "drops": []}
    rules = ('table inet declaude {\n\tchain out {\n\t\ttype filter hook output priority filter - 10; policy accept;\n'
             '\t\tsocket cgroupv2 level 5 "user.slice/user-1000.slice/user@1000.service/app.slice/app-com.anthropic.Claude-4100.scope" jump claude\n\t}\n\n'
             '\tchain claude {\n\t\toif "lo" accept\n\t\ttcp dport 22 accept\n\t\tth dport 53 meta l4proto { tcp, udp } accept\n'
             '\t\tcounter packets 37 bytes 2664 log prefix "declaude-drop " drop\n\t}\n}\n')
    now = time.time()
    return {"active": True, "drops_packets": 37, "drops_bytes": 2664, "covered_ids": [1], "rules": rules,
            "drops": [{"ts": now - 60 * k, "dst": d, "proto": "TCP", "port": 443} for k, d in enumerate(["203.0.113.24", "198.51.100.7", "203.0.113.24", "192.0.2.88"])]}


def inspect():
    snap = snapshot()
    guard = ({"running": True, "pid": 4100, "in_scope": False, "proxied": True, "sandboxed": True, "fake_machine_id": False, "firewall_available": False}
             if MAC else
             {"running": True, "pid": 4100, "in_scope": True, "proxied": True, "sandboxed": True, "fake_machine_id": True})
    return _m({"snap": snap, "access": access(snap), "history": history(snap), "firewall": firewall(),
               "guard": guard, "now": time.time(), "disk_busy": False})


def manage_state():
    now = time.time(); snap = snapshot()
    sess = [p for p in snap["procs"] if p["role"] == "claude code"]
    prompts = ["add rate limiting to the billing endpoints", "why is the checkout test flaky on CI", "migrate the terraform state to the new backend"]
    active = [{"pid": p["pid"], "cwd": p["cwd"], "age_s": p["age_s"], "cpu": p["cpu"], "pss_mb": p["pss_mb"], "children": 4 + i,
               "session_id": f"a1b2c3d{i}-0000-4000-8000-00000000000{i}", "transcript": None, "transcript_kb": [4200, 18800, 960][i],
               "last_active": now - [40, 310, 2700][i], "first_prompt": prompts[i], "branch": ["feature/limits", "main", "infra/state"][i], "origin": "Claude Desktop"}
              for i, p in enumerate(sess)]
    recent = [{"path": f"/home/dev/.claude/projects/x/{i}.jsonl", "session_id": f"f0e9d8c{i}-1111-4000-8000-0000000000{i:02d}", "mtime": now - 3600 * (i * 5 + 1),
               "kb": 300 + i * 410, "cwd": ["/home/dev/code/webapp", "/home/dev/code/billing-api", "/home/dev/code/infra"][i % 3],
               "first_prompt": ["refactor the auth middleware", "write a migration for invoice states", "explain this stack trace", "bump dependencies and fix types",
                                "add pagination to the orders list", "why does the build take 9 minutes"][i % 6], "branch": "main"} for i in range(8)]
    projects = [{"dir": "-home-dev-code-billing-api", "path": "x", "sessions": 142, "bytes": 2_480_000_000, "newest": now - 600, "cwd": "/home/dev/code/billing-api"},
                {"dir": "-home-dev-code-webapp", "path": "x", "sessions": 96, "bytes": 1_310_000_000, "newest": now - 90, "cwd": "/home/dev/code/webapp"},
                {"dir": "-home-dev-code-infra", "path": "x", "sessions": 41, "bytes": 640_000_000, "newest": now - 86400 * 3, "cwd": "/home/dev/code/infra"}]
    memory = ([{"kind": "global instructions", "path": "/home/dev/.claude/CLAUDE.md", "project": None, "bytes": 1840, "mtime": now - 86400 * 9, "preview": "Prefer small diffs. Run the test suite before claiming a fix. Never touch the production config."}] +
              [{"kind": "auto memory", "path": f"/home/dev/.claude/projects/p/memory/m{i}.md", "project": "billing-api", "bytes": 600 + i * 90, "mtime": now - 86400 * (i + 1),
                "preview": ["Team uses pnpm, not npm.", "Invoices move draft -> open -> paid; never skip a state.", "CI needs the STRIPE_TEST key from the vault."][i % 3]} for i in range(3)] +
              [{"kind": "project instructions", "path": "/home/dev/code/webapp/CLAUDE.md", "project": "/home/dev/code/webapp", "bytes": 2600, "mtime": now - 86400 * 20, "preview": "React 19 app. Components in src/ui. Run pnpm test before committing."}])
    caches = [{"id": "d_web", "label": "Web cache", "paths": ["~/.config/Claude/Cache"], "bytes": 1_560_000_000, "tier": "cache", "needs_closed": True, "blocked_now": True, "why": "Pages, scripts and assets the app downloaded. Rebuilt on demand.", "recoverable": False},
              {"id": "d_gpu", "label": "GPU shader caches", "paths": ["~/.config/Claude/GPUCache"], "bytes": 22_000_000, "tier": "cache", "needs_closed": True, "blocked_now": True, "why": "Compiled graphics shaders. Rebuilt on demand.", "recoverable": False},
              {"id": "d_crash", "label": "Crash dumps", "paths": ["~/.config/Claude/Crashpad/completed"], "bytes": 38_000_000, "tier": "logs", "needs_closed": True, "blocked_now": True, "why": "Memory dumps and reports queued for upload to the vendor.", "recoverable": False},
              {"id": "d_logs", "label": "App logs", "paths": ["~/.config/Claude/logs"], "bytes": 61_000_000, "tier": "logs", "needs_closed": True, "blocked_now": True, "why": "Claude Desktop's own logs, including connection and device-registry chatter.", "recoverable": False},
              {"id": "c_env", "label": "Session environments", "paths": ["~/.claude/session-env"], "bytes": 1_900_000, "tier": "privacy", "needs_closed": False, "blocked_now": False, "why": "Per-session environment captures. Can contain variable values.", "recoverable": False},
              {"id": "c_paste", "label": "Paste cache", "paths": ["~/.claude/paste-cache"], "bytes": 140_000, "tier": "privacy", "needs_closed": False, "blocked_now": False, "why": "Large text you pasted into sessions.", "recoverable": False},
              {"id": "c_filehist", "label": "Edit history", "paths": ["~/.claude/file-history"], "bytes": 101_000_000, "tier": "history", "needs_closed": False, "blocked_now": False, "why": "Backups of files agents edited. Needed to rewind a session; recoverable from Trash.", "recoverable": True},
              {"id": "c_prompts", "label": "Prompt history", "paths": ["~/.claude/history.jsonl"], "bytes": 1_200_000, "tier": "history", "needs_closed": False, "blocked_now": False, "why": "Every prompt you typed. Recoverable from Trash.", "recoverable": True}]
    pf = {"bools": {"coworkBrowserToolsEnabled": {"value": True, "why": "Lets Claude drive a browser from Cowork."}, "coworkWebSearchEnabled": {"value": True, "why": "Lets Cowork search the web."},
                    "coworkScheduledTasksEnabled": {"value": True, "why": "Cowork can run tasks on a schedule without you present."}, "ccdScheduledTasksEnabled": {"value": False, "why": "Claude Code can run scheduled tasks without you present."}},
          "bypass_opted_in": True, "bypass_accounts": 1, "browser_paired": "Work browser",
          "lists": {"launchPreviewAllowedOrigins": ["https://app.example.com", "https://checkout.example.com"], "launchPreviewLocalNetworkAccessOrigins": ["https://staging.example.com"],
                    "remoteControlExcludedFolders": ["/home/dev/.ssh", "/home/dev/Documents"], "remoteControlPinnedFolders": ["/home/dev/code/webapp"]},
          "remote_device": "dev-laptop", "path": "~/.config/Claude/claude_desktop_config.json"}
    presets = {k: {"title": v[0], "desc": v[1], "rules": v[2], "applied": k == "secrets"} for k, v in __import__("declaude.manage", fromlist=["PRESETS"]).PRESETS.items()}
    settings = {"path": "~/.claude/settings.json", "defaultMode": "default", "allow": [], "deny": list(presets["secrets"]["rules"]), "ask": [], "bypass_disabled": False,
                "hooks_disabled": False, "denied_mcp": ["browser-tools"], "presets": presets, "backups": ["~/.config/declaude/backups/x"]}
    scope = None if MAC else {"scopes": 2, "frozen": False, "memory_current": 1_900_000_000, "memory_high": None, "pids": 61, "controllers": ["cpu", "memory", "pids"]}
    out = _m({"running": True, "sessions": {"active": active, "recent": recent, "projects": projects, "totals": {"sessions": 279, "bytes": 4_430_000_000, "projects": 12}},
            "memory": memory, "caches": caches, "desktop": pf, "settings": settings,
            "project_rules": [{"cwd": "/home/dev/code/webapp", "file": "settings.local.json", "allow": ["Bash(npm run test:*)", "Bash(git diff:*)", "Read(./src/**)", "Edit(./src/**)"]}],
            "scope": scope,
            "orphans": [{"pid": 4417, "cmd": "node /home/dev/.claude/mcp/files/server.mjs", "pss_mb": 38.0, "age_s": 21000}],
            "pending": {"clear": [], "prefs": []}, "now": now, "gov": gov_state(), "usage": usage_state()})
    return out


def manage_do(b):
    """Acknowledge management actions without touching anything; return realistic payloads for the ones the UI reads back."""
    a = b.get("a")
    if a == "memory_read":
        return {"text": "# Demo memory file\n\nThis is fictional content shown by demo mode.\n\n- Prefer small diffs\n- Run the tests before claiming a fix\n"}
    if a == "gov" and b.get("op") == "instructions_read":
        return {"text": "# Billing API\n\nRun pnpm test before committing.\nNever touch the production config.\n"}
    if a == "trash_old":
        return {"files": 12, "bytes": 520_000_000, "dry_run": bool(b.get("dry_run", True))}
    return {"ok": True, "demo": True, "note": "Demo mode: nothing was changed"}


def gov_state():
    from . import govern as G
    now = time.time()
    gtext = "# My rules\nPrefer small diffs. Run the tests before claiming a fix.\n"
    blocks = {"authorship": True, "codebase": False, "custom": True}
    audit = [{"repo": "/home/dev/code/billing-api", "commits": 500, "coauthor": 28, "generated": 0, "authored": 0, "samples": ["a1b2c3d4e", "9f8e7d6c5"], "identity_is_claude": False, "hook": False, "hook_chained": False},
             {"repo": "/home/dev/code/webapp", "commits": 412, "coauthor": 7, "generated": 3, "authored": 2, "samples": ["77aa88bb9"], "identity_is_claude": False, "hook": True, "hook_chained": False},
             {"repo": "/home/dev/code/infra", "commits": 96, "coauthor": 0, "generated": 0, "authored": 0, "samples": [], "identity_is_claude": False, "hook": True, "hook_chained": True},
             {"repo": "/home/dev/code/docs-site", "commits": 210, "coauthor": 2, "generated": 0, "authored": 0, "samples": ["5c4d3e2f1"], "identity_is_claude": False, "hook": False, "hook_chained": False,
              "hook_blocked": "uses a shared hooks folder (.husky), which belongs to the project"}]
    skills = [{"name": n, "dir": n, "description": d, "state": st, "kb": kb} for n, d, st, kb in
              [("deploy", "Deploy the current branch to staging and run smoke tests.", "on", 6), ("review", "Review a diff for bugs, style and missing tests.", "on", 4),
               ("migrate-db", "Plan and write a database migration with a rollback.", "name-only", 9), ("release-notes", "Draft release notes from merged pull requests.", "off", 3)]]
    plugins = [{"id": "typescript-lsp@official", "version": "1.0.0", "scope": "user", "enabled": True, "present": True, "skills": 0, "commands": 0, "agents": 0, "hooks": 0, "mcp": 1},
               {"id": "superpowers@official", "version": "7.0.2", "scope": "user", "enabled": True, "present": True, "skills": 14, "commands": 3, "agents": 2, "hooks": 1, "mcp": 0},
               {"id": "design-kit@community", "version": "0.9.1", "scope": "user", "enabled": False, "present": True, "skills": 5, "commands": 0, "agents": 1, "hooks": 0, "mcp": 0}]
    sw = [{"id": i, "title": t, "desc": d, "on": on, "kind": k, "key": key} for i, t, d, k, key, on in
          [("nonessential", "Block all nonessential traffic", "Turns off telemetry, error reporting, update checks and the feedback command in one switch.", "env", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", True),
           ("telemetry", "Opt out of telemetry", "Claude Code sends no usage telemetry.", "env", "DISABLE_TELEMETRY", True),
           ("feedback", "Disable /feedback, /bug and /share", "These report your session to the vendor.", "env", "DISABLE_FEEDBACK_COMMAND", False),
           ("webfetch", "Disable the WebFetch tool", "Agents cannot fetch URLs, which closes a path for sending data out. Web search stays available.", "env", "CLAUDE_CODE_DISABLE_WEB_FETCH", False),
           ("autoupdate", "Stop automatic updates", "You stay on this version until you update by hand. Security fixes will not arrive on their own.", "env", "DISABLE_AUTOUPDATER", False),
           ("gitinstr", "Do not teach Claude how to write commits and PRs", "Removes the built-in commit and PR instructions and the git status snapshot from Claude's context.", "setting", "includeGitInstructions", True),
           ("automemory", "Turn off auto memory", "Claude stops writing notes about you and your projects into memory files.", "setting", "autoMemoryEnabled", False),
           ("skillshell", "Block shell commands inside skills", "Skills and custom commands cannot run inline shell.", "setting", "disableSkillShellExecution", True)]]
    return _m({"instructions": {"global_path": "/home/dev/.claude/CLAUDE.md", "global_text": gtext + "\n<!-- declaude:authorship:begin -->\n...\n", "blocks": blocks,
                             "custom": "Reply in British English. Keep answers short.", "blocks_info": {k: {"title": v[0], "text": v[1]} for k, v in G.BLOCKS.items()},
                             "projects": [{"path": "/home/dev/code/webapp/CLAUDE.md", "project": "/home/dev/code/webapp", "exists": True},
                                          {"path": "/home/dev/code/billing-api/CLAUDE.md", "project": "/home/dev/code/billing-api", "exists": False}]},
            "styles": {"list": [{"name": "Owner's voice", "file": "owners-voice.md", "description": "Treat the user as the author and never credit an AI", "keep_coding": True, "body": "Never credit an AI."}],
                       "active": "Owner's voice", "builtin": list(G.BUILTIN_STYLES)},
            "attribution": {"mode": "removed", "raw": {"commit": "", "pr": "", "sessionUrl": False}, "commit": "", "pr": "", "include_git_instructions": False, "legacy_include_coauthored": None,
                            "project_overrides": [{"cwd": "/home/dev/code/infra", "file": "settings.json", "attribution": {"commit": "Co-Authored-By: Claude <noreply@anthropic.com>"}, "includeCoAuthoredBy": None}]},
            "audit": audit, "rewrite_cmd": G.rewrite_command(None), "skills": {"skills": skills, "parked": ["old-a", "old-b", "old-c"], "shell_exec_disabled": True},
            "plugins": plugins, "switches": {"switches": sw, "cleanup_days": 30, "path": "~/.claude/settings.json"}})


def usage_state():
    now = time.time(); rnd = random.Random(11)
    daily = []
    for i in range(30):
        t = now - (29 - i) * 86400
        fresh = int((3 + 14 * abs(math.sin(i / 3.1)) + rnd.random() * 5) * 1_000_000)
        daily.append({"day": time.strftime("%Y-%m-%d", time.localtime(t)), "fresh": fresh, "output": fresh // 9, "messages": fresh // 14000, "limit_hits": 1 if i in (21, 26) else 0})
    def w(m, f): return {"messages": m, "input": f // 50, "output": f // 9, "cache_write": f // 3, "cache_read": f * 28, "thinking": f // 40, "fresh": f}
    return _m({"windows": {"5h": w(310, 4_200_000), "24h": w(1190, 15_800_000), "7d": w(5200, 71_000_000), "30d": w(21800, 232_000_000)},
            "models": [{"model": "claude-opus-5", "messages": 8300, "output": 9_100_000, "fresh": 102_000_000}, {"model": "claude-sonnet-5", "messages": 11200, "output": 9_900_000, "fresh": 96_000_000},
                       {"model": "claude-haiku-5", "messages": 2300, "output": 1_100_000, "fresh": 14_000_000}],
            "projects": [{"proj": "a", "cwd": "/home/dev/code/billing-api", "messages": 2600, "output": 3_100_000, "fresh": 38_000_000}, {"proj": "b", "cwd": "/home/dev/code/webapp", "messages": 1800, "output": 2_000_000, "fresh": 21_000_000},
                         {"proj": "c", "cwd": "/home/dev/code/infra", "messages": 700, "output": 800_000, "fresh": 9_000_000}],
            "daily": daily, "limit_events": [{"type": "five_hour", "resets": now - 3600 * 30, "first": now - 3600 * 33, "last": now - 3600 * 32, "attempts": 4, "overage": "rejected", "status": "rejected"},
                                              {"type": "five_hour", "resets": now - 86400 * 5, "first": now - 86400 * 5 - 3600, "last": now - 86400 * 5 - 3500, "attempts": 1, "overage": "rejected", "status": "rejected"}],
            "limit_hits": {"five_hour": {"7d": 2, "30d": 2}}, "limit_active": None, "busiest_hour": 11, "progress": {"indexing": False, "done": 0, "total": 0, "last": now}, "now": now,
            "plan": {"tier": "Claude Max 5x", "raw_tier": "default_claude_max_5x", "extra_usage": True, "since": "2026-04-15"},
            "scope_note": "Claude Code and the Code tab of Claude Desktop on this machine. Not claude.ai chat, other devices or other accounts."})
