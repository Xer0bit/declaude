"""Demo data: a believable, entirely fictional Claude setup, so the app can be shown (screenshots, trying it out)
without exposing a real machine. `declaude serve --demo` serves this instead of reading /proc."""
import math, random, time
from . import inspector as I

HOME = "/home/dev"
EXE_MAIN = "/usr/lib/claude-desktop/claude-desktop"
CODE = "/home/dev/.config/Claude/claude-code/2.1/claude"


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
    return {"ts": time.time(), "procs": P, "total_cpu": tc, "total_pss_mb": tp, "count": len(P)}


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
         "persistence": [{"kind": "URL handler", "path": "/usr/share/applications/com.anthropic.Claude.desktop"}],
         "disk": [{"label": "Claude Desktop data", "path": "~/.config/Claude", "mb": 3900, "top": [{"mb": 1700, "path": "~/.config/Claude/Partitions"}, {"mb": 1400, "path": "~/.config/Claude/Cache"}]},
                  {"label": "Claude Code data (~/.claude)", "path": "~/.claude", "mb": 5200, "top": [{"mb": 4300, "path": "~/.claude/projects"}, {"mb": 610, "path": "~/.claude/plugins"}]}]}
    a["findings"] = I.findings(snap, a)
    return a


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
    rules = ('table inet declaude {\n\tchain out {\n\t\ttype filter hook output priority filter - 10; policy accept;\n'
             '\t\tsocket cgroupv2 level 5 "user.slice/user-1000.slice/user@1000.service/app.slice/app-com.anthropic.Claude-4100.scope" jump claude\n\t}\n\n'
             '\tchain claude {\n\t\toif "lo" accept\n\t\ttcp dport 22 accept\n\t\tth dport 53 meta l4proto { tcp, udp } accept\n'
             '\t\tcounter packets 37 bytes 2664 log prefix "declaude-drop " drop\n\t}\n}\n')
    now = time.time()
    return {"active": True, "drops_packets": 37, "drops_bytes": 2664, "covered_ids": [1], "rules": rules,
            "drops": [{"ts": now - 60 * k, "dst": d, "proto": "TCP", "port": 443} for k, d in enumerate(["203.0.113.24", "198.51.100.7", "203.0.113.24", "192.0.2.88"])]}


def inspect():
    snap = snapshot()
    return {"snap": snap, "access": access(snap), "history": history(snap), "firewall": firewall(),
            "guard": {"running": True, "pid": 4100, "in_scope": True, "proxied": True, "sandboxed": True, "fake_machine_id": True},
            "now": time.time(), "disk_busy": False}
