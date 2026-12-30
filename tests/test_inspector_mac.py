import sys
import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS-only")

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
