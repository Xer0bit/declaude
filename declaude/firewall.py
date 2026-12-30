"""Egress firewall for the Claude process tree.

Claude is launched inside a dedicated systemd user scope (declaude-claude.scope). An nftables rule matches
sockets by that cgroup and drops everything except loopback, so the only way out is the guard proxy.
Anything that ignores proxy settings (raw sockets, VM helpers, Node fetch without proxy env) fails closed
and shows up in the drop counters instead of silently leaking.

Needs root for nft; uses `sudo -n` (passwordless sudo) and refuses to run otherwise."""
import json, os, re, subprocess, time

TABLE = "declaude"
UNIT = "declaude-claude"
UID = os.getuid()


def _sudo(args, stdin=None, timeout=15):
    return subprocess.run(["sudo", "-n"] + args, input=stdin, capture_output=True, text=True, timeout=timeout)


def have_sudo():
    return subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0


APP_SLICE = f"user.slice/user-{UID}.slice/user@{UID}.service/app.slice"
CG_ROOT = "/sys/fs/cgroup/"
# Claude Desktop (Electron) re-parents itself into app-com.anthropic.Claude-<pid>.scope shortly after start,
# so a rule pinned to the launch scope stops covering it. We therefore cover every Claude-owned scope we can see.
CLAUDE_SCOPE = re.compile(r"^(declaude-claude|app-(gnome-)?com\.anthropic\.Claude-\d+)\.scope$")


def scope_cgroup(unit=UNIT):
    """Relative cgroup path (no leading slash) and nft level for a user scope."""
    rel = f"{APP_SLICE}/{unit}.scope"
    return rel, rel.count("/") + 1


def scope_exists(unit=UNIT):
    return os.path.isdir(CG_ROOT + scope_cgroup(unit)[0])


def _has_claude_desktop(rel):
    try:
        with open(CG_ROOT + rel + "/cgroup.procs") as f:
            pids = f.read().split()
    except OSError:
        return False
    for pid in pids[:200]:
        try:
            if os.readlink(f"/proc/{pid}/exe").removesuffix(" (deleted)").startswith("/usr/lib/claude-desktop/"):
                return True
        except OSError:
            continue
    return False


def claude_cgroups():
    """Cgroup paths to cover: Claude-named scopes that currently hold a live Claude Desktop process.
    A stale scope that only holds leftovers (for example dev servers an agent detached long ago) is NOT covered,
    otherwise the firewall would cut off unrelated work."""
    try:
        names = os.listdir(CG_ROOT + APP_SLICE)
    except OSError:
        return []
    out = []
    for n in names:
        if CLAUDE_SCOPE.match(n):
            rel = f"{APP_SLICE}/{n}"
            if n.startswith("declaude-claude") or _has_claude_desktop(rel):
                out.append(rel)
    return sorted(out)


def ruleset(paths, proxy_port=8899, allow_ports=()):
    jumps = "\n".join(f'    socket cgroupv2 level {p.count("/") + 1} "{p}" jump claude' for p in paths)
    # `table`/`delete table` first makes the whole file an atomic replace, even when the table already exists
    # raw ports (ssh, databases) are useless without name resolution, so allowing any of them also allows DNS lookups.
    # Proxied web traffic never needs this: the proxy resolves names itself.
    ports = (f'    tcp dport {{ {", ".join(str(int(x)) for x in sorted(set(allow_ports)))} }} accept\n'
             f'    th dport 53 meta l4proto {{ tcp, udp }} accept\n') if allow_ports else ""
    return f"""table inet {TABLE}
delete table inet {TABLE}
table inet {TABLE} {{
  chain out {{
    type filter hook output priority -10; policy accept;
{jumps}
  }}
  chain claude {{
    oif "lo" accept
{ports}    counter log prefix "declaude-drop " level warn drop
  }}
}}
"""


def install(paths=None, proxy_port=8899, allow_ports=()):
    if not have_sudo():
        raise RuntimeError("passwordless sudo is required to load the firewall")
    paths = paths if paths is not None else claude_cgroups()
    if not paths:
        raise RuntimeError("no Claude scope is running; nft cannot resolve a cgroup to cover")
    r = _sudo(["nft", "-f", "-"], stdin=ruleset(paths, proxy_port, allow_ports))
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or "nft failed")
    return paths


def cgroup_id(rel):
    try:
        return os.stat(CG_ROOT + rel).st_ino
    except OSError:
        return None


def remove():
    r = _sudo(["nft", "delete", "table", "inet", TABLE])
    return r.returncode == 0


def status():
    """{active, drops_packets, drops_bytes, rule_text} read back from the kernel, not from our own state."""
    try:
        r = _sudo(["nft", "-j", "list", "table", "inet", TABLE])
    except Exception as e:
        return {"active": False, "error": str(e)}
    if r.returncode:
        return {"active": False}
    try:
        items = json.loads(r.stdout)["nftables"]
    except Exception:
        return {"active": False, "error": "unparsable nft output"}
    pk = by = 0
    scope = None
    covered = set()
    for it in items:
        rule = it.get("rule")
        if not rule:
            continue
        for ex in rule.get("expr", []):
            if "counter" in ex:
                pk += ex["counter"]["packets"]; by += ex["counter"]["bytes"]
            m = ex.get("match")
            if m and isinstance(m.get("left"), dict) and m["left"].get("socket", {}).get("key") == "cgroupv2":
                right = m.get("right")
                if isinstance(right, int):
                    covered.add(right)
                elif isinstance(right, str):
                    cid = cgroup_id(right.lstrip("/"))
                    if cid:
                        covered.add(cid)
    txt = _sudo(["nft", "list", "table", "inet", TABLE]).stdout
    return {"active": True, "drops_packets": pk, "drops_bytes": by, "covered_ids": sorted(covered), "rules": txt}


_drop_re = re.compile(r"declaude-drop .*?SRC=(\S+) DST=(\S+).*?PROTO=(\S+)(?:.*?DPT=(\d+))?")


def recent_drops(minutes=10, limit=40):
    """Destinations the firewall refused. Kernel log needs root on this box."""
    r = _sudo(["journalctl", "-k", "--since", f"-{minutes}min", "--no-pager", "-o", "short-unix", "-g", "declaude-drop"], timeout=20)
    out = []
    for line in r.stdout.splitlines():
        m = _drop_re.search(line)
        if m:
            ts = float(line.split()[0])
            out.append({"ts": ts, "dst": m.group(2), "proto": m.group(3), "port": int(m.group(4)) if m.group(4) else None})
    return out[-limit:]
