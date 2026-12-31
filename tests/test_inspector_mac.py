import sys
import pytest

if sys.platform != "darwin":
    pytest.skip("macOS-only", allow_module_level=True)

from declaude import inspector_mac as IM, libproc

APP = "/Applications/Claude.app"
MAIN = f"{APP}/Contents/MacOS/Claude"
HELPER = f"{APP}/Contents/Frameworks/Claude Helper (Renderer).app/Contents/MacOS/Claude Helper"


def fake_procs(monkeypatch, procs):
    by = {p["pid"]: p for p in procs}
    monkeypatch.setattr(libproc, "list_pids", lambda: list(by))
    monkeypatch.setattr(libproc, "bsdinfo", lambda pid: None if pid not in by else
                        {"ppid": by[pid]["ppid"], "state": 2, "comm": "", "start": by[pid].get("start", 0)})
    monkeypatch.setattr(libproc, "exe", lambda pid: by.get(pid, {}).get("exe", ""))
    monkeypatch.setattr(libproc, "args", lambda pid: list(by.get(pid, {}).get("args", [])))
    monkeypatch.setattr(libproc, "cwd", lambda pid: by.get(pid, {}).get("cwd"))
    monkeypatch.setattr(libproc, "rusage", lambda pid: (by.get(pid, {}).get("cpu", 0), by.get(pid, {}).get("mem", 0)))
    monkeypatch.setattr(libproc, "threads", lambda pid: by.get(pid, {}).get("threads", 1))
    return by


def tree(monkeypatch):
    # freeze start counts to a fixed epoch offset so age is deterministic-ish
    return fake_procs(monkeypatch, [
        {"pid": 100, "ppid": 1, "exe": MAIN, "args": ["Claude", "--proxy-server=http://127.0.0.1:8899"], "cpu": 1_000, "mem": 100_000_000, "threads": 5},
        {"pid": 101, "ppid": 100, "exe": HELPER, "args": ["Claude Helper", "--type=renderer"], "cpu": 2_000, "mem": 50_000_000, "threads": 3},
        {"pid": 102, "ppid": 100, "exe": "/Users/u/.local/bin/claude", "args": ["claude"], "cpu": 3_000, "mem": 20_000_000, "cwd": "/Users/u/proj"},
        {"pid": 103, "ppid": 102, "exe": "/opt/homebrew/bin/node", "args": ["node", "mcp-server.js"], "cpu": 4_000, "mem": 10_000_000, "cwd": "/Users/u/proj"},
    ])


def test_tree_roles_and_totals(monkeypatch):
    tree(monkeypatch)
    s = IM.Sampler()
    snap = s.sample()
    roles = {p["pid"]: p["role"] for p in snap["procs"]}
    assert roles == {100: "desktop main", 101: "renderer", 102: "claude code", 103: "mcp server"}
    by = {p["pid"]: p for p in snap["procs"]}
    assert by[101]["origin"] == "Claude Desktop" and by[103]["origin"] == "Claude Desktop"
    assert by[102]["cwd"] == "/Users/u/proj" and by[100]["cwd"] is None
    assert snap["count"] == 4
    assert abs(snap["total_pss_mb"] - (100_000_000 + 50_000_000 + 20_000_000 + 10_000_000) / 1048576) < 0.2
    assert by[100]["cpu"] is None                 # first sample has no delta
    for p in snap["procs"]:
        for k in ("pid", "ppid", "role", "why", "exe", "cmd", "stale_binary", "state", "cpu", "pss_mb",
                  "threads", "cpu_time_s", "age_s", "cwd", "seccomp", "nonewprivs", "origin"):
            assert k in p


def test_cpu_delta_on_second_sample(monkeypatch):
    by = tree(monkeypatch)
    s = IM.Sampler()
    s.sample()
    by[100]["cpu"] += 2_000_000_000
    snap = s.sample()
    assert next(p for p in snap["procs"] if p["pid"] == 100)["cpu"] > 0
    assert len(s.history) == 1


def test_empty_when_no_claude(monkeypatch):
    fake_procs(monkeypatch, [{"pid": 200, "ppid": 1, "exe": "/usr/bin/other", "args": ["other"], "cpu": 0, "mem": 1_000_000}])
    snap = IM.Sampler().sample()
    assert snap["procs"] == [] and snap["count"] == 0
    assert snap["total_cpu"] == 0.0 and snap["total_pss_mb"] == 0.0


def test_mask_cmd():
    assert "abc123" not in IM.mask_cmd("node x --token=abc123")


import json as _json_mod, time

def _write(p, s):
    p.parent.mkdir(parents=True, exist_ok=True); p.write_text(s)


def test_desktop_inventory_reads_library_path(tmp_path, monkeypatch):
    home = tmp_path / "home"; monkeypatch.setattr(IM, "HOME", home)
    _write(home / "Library/Application Support/Claude/claude_desktop_config.json",
           _json_mod.dumps({"coworkUserFilesPath": "/Users/u/Documents/Claude",
                            "preferences": {"chromeExtension": {"pairedDeviceName": "Work browser", "pairedDeviceId": "x"}}}))
    _write(home / "Library/Application Support/Claude/NativeMessagingHosts/com.anthropic.claude.json",
           _json_mod.dumps({"name": "com.anthropic.claude", "path": "/Applications/Claude.app/Contents/Resources/chrome-native-host",
                            "allowed_origins": ["chrome-extension://abc/"]}))
    _write(home / "Library/Application Support/Google/Chrome/NativeMessagingHosts/other.json",
           _json_mod.dumps({"name": "other", "path": "/bin/x"}))
    d = IM.desktop_inventory()
    assert d["prefs"]["chromeExtension"]["pairedDeviceName"] == "Work browser"
    assert d["files_path"] == "/Users/u/Documents/Claude"
    assert any(h["name"] == "com.anthropic.claude" and h["binary"].endswith("chrome-native-host") for h in d["native_hosts"])
    assert all(h["name"] != "other" for h in d["native_hosts"])


def test_permission_and_mcp(tmp_path, monkeypatch):
    home = tmp_path / "home"; monkeypatch.setattr(IM, "HOME", home)
    proj = home / "proj"; proj.mkdir(parents=True)
    _write(home / ".claude/settings.json", _json_mod.dumps({"permissions": {"allow": ["Bash(git status)"], "deny": ["Read(~/.ssh/**)"]},
                                                            "deniedMcpServers": ["files"]}))
    _write(home / ".claude.json", _json_mod.dumps({
        "mcpServers": {"github": {"type": "http", "url": "https://api.githubcopilot.com/mcp/"},
                       "files": {"command": "npx", "args": ["-y", "files-mcp"], "env": {"API_TOKEN": "x"}}},
        "projects": {str(proj): {"hasTrustDialogAccepted": True, "allowedTools": [],
                                 "mcpServers": {"pg": {"command": "node", "args": ["pg.js"]}}}}}))
    _write(proj / ".claude/settings.local.json", _json_mod.dumps({"permissions": {"allow": ["Bash(npm test)"], "deny": []}}))
    p = IM.permission_inventory([str(proj)])
    assert p["global"]["allow"] == ["Bash(git status)"] and p["global"]["deny"] == ["Read(~/.ssh/**)"]
    assert p["projects"][0]["trusted"] is True
    assert p["projects"][0]["local"][".claude/settings.local.json"]["allow"] == ["Bash(npm test)"]
    m = {r["name"]: r for r in IM.mcp_inventory([])}
    assert m["github"]["kind"] == "http"
    assert "API_TOKEN" in m["files"]["secret_env"] and m["files"]["denied"] is True
    assert m["pg"]["scope"] == "~/proj"


def test_sensitive_open_and_keychains(tmp_path, monkeypatch):
    home = tmp_path / "home"; monkeypatch.setattr(IM, "HOME", home)
    kc = str(home / "Library/Keychains/login.keychain-db")
    key = str(home / ".ssh/id_rsa")
    monkeypatch.setattr(libproc, "fds", lambda pid: [
        {"fd": 3, "kind": "vnode", "path": kc, "family": None, "lport": None, "rport": None, "laddr": None},
        {"fd": 4, "kind": "vnode", "path": key, "family": None, "lport": None, "rport": None, "laddr": None},
        {"fd": 5, "kind": "vnode", "path": "/tmp/other", "family": None, "lport": None, "rport": None, "laddr": None}])
    assert {h["path"] for h in IM.open_sensitive([100])} == {kc, key}


def test_listening_from_libproc_fds(monkeypatch):
    monkeypatch.setattr(libproc, "fds", lambda pid: [
        {"fd": 3, "kind": "socket", "path": None, "family": 2, "lport": 4000, "rport": 0, "laddr": "127.0.0.1"},
        {"fd": 4, "kind": "socket", "path": None, "family": 2, "lport": 4001, "rport": 0, "laddr": "0.0.0.0"},
        {"fd": 5, "kind": "socket", "path": None, "family": 2, "lport": 51000, "rport": 443, "laddr": "127.0.0.1"}])
    ln = {l["port"]: l for l in IM.listening([100])}
    assert set(ln) == {4000, 4001}
    assert ln[4000]["pid"] == 100 and ln[4000]["scope"] == "loopback" and ln[4001]["scope"] == "ALL INTERFACES"


def test_env_exposure_names_only(monkeypatch):
    monkeypatch.setattr(libproc, "env_keys", lambda pid: ["PATH", "GITHUB_TOKEN", "HOME", "MY_API_KEY"])
    assert IM.env_exposure(123) == ["GITHUB_TOKEN", "MY_API_KEY"]


def test_persistence_launchagents(tmp_path, monkeypatch):
    home = tmp_path / "home"; monkeypatch.setattr(IM, "HOME", home)
    _write(home / "Library/LaunchAgents/dev.test.claude.plist", "<plist>claude</plist>")
    _write(home / "Library/LaunchAgents/other.plist", "<plist>other</plist>")
    _write(home / "Library/LaunchAgents/dev.declaude.daemon.plist", "<plist>declaude</plist>")
    paths = [p["path"] for p in IM.persistence()]
    assert any("dev.test.claude.plist" in p for p in paths)
    assert all("other.plist" not in p and "dev.declaude" not in p for p in paths)


def test_findings_macos_sources(tmp_path, monkeypatch):
    home = tmp_path / "home"; home.mkdir(); monkeypatch.setattr(IM, "HOME", home)
    snap = {"procs": [], "count": 0, "total_cpu": 0, "total_pss_mb": 0}
    acc = IM.access_snapshot(snap)
    assert "/proc/" not in _json_mod.dumps(acc["findings"])
    assert acc["findings"] and all("src" in f for f in acc["findings"])


def test_disk_usage(tmp_path, monkeypatch):
    home = tmp_path / "home"; monkeypatch.setattr(IM, "HOME", home)
    _write(home / "Library/Application Support/Claude/Cache/a.bin", "x" * 300_000)
    _write(home / ".claude/projects/p/t.jsonl", "y" * 500_000)
    monkeypatch.setattr(IM, "_disk", {"t": 0, "v": None, "busy": False})
    IM.disk_usage(force=True)
    for _ in range(100):
        v = IM._disk["v"]
        if v: break
        time.sleep(0.05)
    by = {d["label"]: d for d in v}
    assert by["Claude Desktop data"]["mb"] > 0.2 and by["Claude Code data (~/.claude)"]["mb"] > 0.4
    assert all(d["path"].startswith("~") for d in v)
