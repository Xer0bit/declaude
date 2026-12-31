import os, socket, sys
from pathlib import Path
import pytest

if sys.platform != "darwin":
    pytest.skip("macOS-only", allow_module_level=True)

from declaude import macos


def test_build_launch_proxied_no_sandbox():
    argv, env = macos.build_launch(8899, [".aws"], sandbox=False)
    assert argv[0] == str(macos.claude_binary())
    assert "--proxy-server=http://127.0.0.1:8899" in argv
    assert "sandbox-exec" not in " ".join(argv)
    assert env["HTTPS_PROXY"] == env["HTTP_PROXY"] == "http://127.0.0.1:8899"
    assert env["NODE_USE_ENV_PROXY"] == "1"
    assert env["NO_PROXY"] == "localhost,127.0.0.1,::1"


def test_build_launch_sandboxed(tmp_path, monkeypatch):
    monkeypatch.setattr(macos, "HOME", tmp_path)
    monkeypatch.setattr(macos, "CONF_DIR", tmp_path / "conf")
    (tmp_path / ".aws").mkdir()
    argv, _ = macos.build_launch(8899, [".aws", ".ssh", "../outside"], sandbox=True)
    prof = tmp_path / "conf" / "sandbox-claude.sb"
    assert prof.exists() and (prof.stat().st_mode & 0o777) == 0o600
    assert argv[:3] == ["/usr/bin/sandbox-exec", "-f", str(prof)]
    assert "--no-sandbox" in argv     # Chromium's own seatbelt sandbox cannot nest inside sandbox-exec
    text = prof.read_text()
    assert "(version 1)" in text and "(allow default)" in text
    assert f'(deny file-read* (subpath "{tmp_path.resolve() / ".aws"}"))' in text
    assert "outside" not in text


def test_sandbox_profile_skips_escaping_symlink(tmp_path, monkeypatch):
    home = tmp_path / "home"; home.mkdir()
    real = tmp_path / "real"; real.mkdir()
    monkeypatch.setattr(macos, "HOME", home)
    (home / ".aws").symlink_to(real)
    text = macos.sandbox_profile([".aws"])
    assert str(real) not in text
    assert str(home / ".aws") not in text


def test_trash_moves_and_does_not_overwrite(tmp_path, monkeypatch):
    trash_dir = tmp_path / "Trash"
    monkeypatch.setattr(macos, "TRASH_DIR", trash_dir)
    a = tmp_path / "one" / "same.txt"; a.parent.mkdir(); a.write_text("first")
    b = tmp_path / "two" / "same.txt"; b.parent.mkdir(); b.write_text("second")
    macos.trash(a); macos.trash(b)
    assert not a.exists() and not b.exists()
    saved = sorted(p.read_text() for p in trash_dir.iterdir())
    assert saved == ["first", "second"]


def test_daemon_up():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(1)
    port = s.getsockname()[1]
    try:
        assert macos.daemon_up(port) is True
    finally:
        s.close()
    assert macos.daemon_up(port) is False


from declaude import manage as M, libproc


def test_desktop_home_library(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "HOME", tmp_path); monkeypatch.delenv("DECLAUDE_DESKTOP_HOME", raising=False)
    assert M.desktop_home() == tmp_path / "Library/Application Support/Claude"


def test_trash_uses_macos_trash(tmp_path, monkeypatch):
    t = tmp_path / "Trash"; monkeypatch.setattr(macos, "TRASH_DIR", t)
    f = tmp_path / "x.txt"; f.write_text("hi")
    M.trash(f)
    assert not f.exists() and [p.read_text() for p in t.iterdir()] == ["hi"]


def test_registry_mac_logs(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "HOME", tmp_path); monkeypatch.setattr(macos, "HOME", tmp_path)
    monkeypatch.delenv("DECLAUDE_DESKTOP_HOME", raising=False); monkeypatch.delenv("DECLAUDE_CLAUDE_HOME", raising=False)
    reg = {r[0]: r for r in M.registry()}
    assert reg["d_logs"][2] == [macos.logs_dir()]
    assert reg["d_web"][2][0].parent == tmp_path / "Library/Application Support/Claude"


def test_scope_control_unavailable_on_mac():
    with pytest.raises(ValueError, match="not available on macOS"):
        M.scope_control("freeze")


def test_scope_state_none():
    assert M.scope_state() is None


def test_proc_action_refuses_reused_pid(monkeypatch):
    exe = "/Applications/Claude.app/Contents/MacOS/Claude"
    snap = {"procs": [{"pid": 4242, "exe": exe, "role": "desktop main", "ppid": 1, "cmd": "Claude"}]}
    monkeypatch.setattr(libproc, "exe", lambda pid: "/Applications/other")
    with pytest.raises(ValueError, match="reused"):
        M.proc_action(4242, "term", snap)
    killed = []
    monkeypatch.setattr(libproc, "exe", lambda pid: exe)
    monkeypatch.setattr(M.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    assert M.proc_action(4242, "term", snap)["ok"] is True and killed == [(4242, 15)]


import json, subprocess
from declaude import cli, daemon, libproc as _lp


def test_daemon_mac_selects_inspector():
    assert daemon.I.__name__ == "declaude.inspector_mac"


def test_guard_state_proxied_sandboxed(monkeypatch):
    d = daemon.Daemon.__new__(daemon.Daemon)
    d.proxy_port = 8899
    snap = {"procs": [{"pid": 500, "role": "desktop main"}]}
    monkeypatch.setattr(_lp, "args", lambda pid: ["Claude", "--proxy-server=http://127.0.0.1:8899"])
    monkeypatch.setattr(_lp, "bsdinfo", lambda pid: {"ppid": 490, "start": 1000})
    monkeypatch.setattr(_lp, "exe", lambda pid: "/Applications/Claude.app/Contents/MacOS/Claude")
    monkeypatch.setattr(macos, "last_launch", lambda: {"pid": 500, "start": 1000, "sandboxed": True})
    g = d.guard_state(snap)
    assert g["running"] is True and g["proxied"] is True and g["sandboxed"] is True
    assert g["fake_machine_id"] is False and g["in_scope"] is False
    monkeypatch.setattr(macos, "last_launch", lambda: {"pid": 500, "start": 999, "sandboxed": True})
    assert d.guard_state(snap)["sandboxed"] is False
    monkeypatch.setattr(macos, "last_launch", lambda: {"pid": 500, "start": 1000, "sandboxed": False, "fake_machine_id": True})
    assert d.guard_state(snap)["fake_machine_id"] is True
    monkeypatch.setattr(macos, "last_launch", lambda: {"pid": 500, "start": 999, "sandboxed": False, "fake_machine_id": True})
    assert d.guard_state(snap)["fake_machine_id"] is False
    monkeypatch.setattr(macos, "last_launch", lambda: {})
    assert d.guard_state(snap)["sandboxed"] is False
    assert d.guard_state({"procs": []}) == {"running": False}


def test_firewall_unavailable():
    d = daemon.Daemon.__new__(daemon.Daemon)
    assert d.firewall_status()["available"] is False
    with pytest.raises(ValueError, match="not available on macOS"):
        d.firewall_action("enable")
    with pytest.raises(ValueError, match="not available on macOS"):
        d.set_fw_port(22, True)


def test_cli_run_no_sandbox_flag_and_daemon_down(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DECLAUDE_HOME", str(tmp_path / "conf"))
    monkeypatch.setattr(cli, "ensure_daemon", lambda *a, **k: True)
    monkeypatch.setattr(macos, "daemon_up", lambda port: False)
    monkeypatch.setattr(sys, "argv", ["declaude", "--proxy-port", "18999", "run", "--no-sandbox"])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert "daemon is not running" in str(e.value.code)


def test_cli_run_mac_daemon_did_not_start(tmp_path, monkeypatch):
    monkeypatch.setenv("DECLAUDE_HOME", str(tmp_path / "conf"))
    monkeypatch.setattr(cli, "ensure_daemon", lambda *a, **k: False)
    monkeypatch.setattr(sys, "argv", ["declaude", "run"])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert "the daemon did not start" in str(e.value.code)


from declaude import demo


def test_demo_mac_coherent():
    d = demo.inspect()
    assert d["firewall"]["available"] is False
    assert d["guard"]["fake_machine_id"] is False and d["guard"]["proxied"] is True
    ms = demo.manage_state()
    assert ms["scope"] is None
    blob = json.dumps(d) + json.dumps(ms)
    assert "/home/dev" not in blob and "/run/user/" not in blob and "/usr/lib/claude-desktop" not in blob
    assert "/Users/dev" in blob and "Library/Application Support/Claude" in blob
    assert demo.events() and demo.snapshot()["count"] > 0


def test_install_sh_dispatches_linux_and_macos():
    script = Path(__file__).resolve().parent.parent / "install.sh"
    r = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    t = script.read_text()
    assert "uname -s" in t and "Linux)" in t and "Darwin)" in t
    assert "install_linux()" in t and "install_mac()" in t
    assert "launchctl bootstrap" in t and "systemctl --user enable --now declaude.service" in t
    assert "systemd/user" in t and "LaunchAgents" in t
    assert "EnvironmentVariables" in t


def test_clear_cache_app_logs_allowed(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "HOME", tmp_path); monkeypatch.setattr(macos, "HOME", tmp_path)
    monkeypatch.delenv("DECLAUDE_DESKTOP_HOME", raising=False); monkeypatch.delenv("DECLAUDE_CLAUDE_HOME", raising=False)
    logdir = tmp_path / "Library/Logs/Claude"; logdir.mkdir(parents=True)
    (logdir / "main.log").write_text("x" * 100)
    r = M.clear_cache("d_logs", running=False)
    assert r["ok"] is True and not (logdir / "main.log").exists()


def test_launch_record_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(macos, "CONF_DIR", tmp_path)
    macos.record_launch(1234, 999, True, fake_machine_id=True, fake_hostname=True)
    rec = macos.last_launch()
    assert rec["pid"] == 1234 and rec["start"] == 999 and rec["sandboxed"] is True
    assert rec["fake_machine_id"] is True and rec["fake_hostname"] is True
    macos.record_launch(1234, 999, False)
    rec = macos.last_launch()
    assert rec["sandboxed"] is False and rec["fake_machine_id"] is False and rec["fake_hostname"] is False


def test_under_sandbox_uses_recorded_launch(monkeypatch):
    from declaude import inspector_mac as IM
    monkeypatch.setattr(macos, "last_launch", lambda: {"pid": 100, "start": 1000, "sandboxed": True})
    monkeypatch.setattr(_lp, "bsdinfo", lambda pid: {100: {"ppid": 1, "start": 1000}, 101: {"ppid": 100, "start": 1001}}.get(pid))
    assert IM._under_sandbox(101) is True and IM._under_sandbox(200) is False
    monkeypatch.setattr(macos, "last_launch", lambda: {"pid": 100, "start": 1000, "sandboxed": False})
    assert IM._under_sandbox(101) is False


def test_claude_bin_finds_local_bin_under_launchd_path(tmp_path, monkeypatch):
    from declaude import govern as G
    monkeypatch.setattr(M, "HOME", tmp_path)
    monkeypatch.delenv("DECLAUDE_CLAUDE_BIN", raising=False); monkeypatch.delenv("DECLAUDE_DESKTOP_HOME", raising=False)
    c = tmp_path / ".local/bin/claude"; c.parent.mkdir(parents=True); c.write_text("#!/bin/sh\n"); c.chmod(0o755)
    monkeypatch.setattr(G.shutil, "which", lambda n: None)
    assert G.claude_bin() == str(c)


def test_cli_run_mac_sandbox_is_opt_in(tmp_path, monkeypatch):
    import types
    monkeypatch.setenv("DECLAUDE_HOME", str(tmp_path / "conf"))
    monkeypatch.setattr(cli, "ensure_daemon", lambda *a, **k: True)
    monkeypatch.setattr(macos, "daemon_up", lambda port: True)
    monkeypatch.setattr(M, "apply_pending", lambda: {"clear": [], "prefs": []})
    monkeypatch.setattr(M, "pending", lambda: {"clear": [], "prefs": []})
    seen = {}
    class FakeP:
        def wait(self): return 0
    def fake_launch(port, hide, sandbox=False, extra_args=(), env_extra=None, fake=None):
        seen["sandbox"] = sandbox; seen["hide"] = hide; seen["fake"] = fake
        return FakeP()
    monkeypatch.setattr(macos, "launch", fake_launch)
    ns = types.SimpleNamespace(proxy_port=8899, hide=None, no_sandbox=False, sandbox=False, args=[])
    with pytest.raises(SystemExit):
        cli.cmd_run(ns)
    assert seen["sandbox"] is False          # default: proxy only, Chromium sandbox stays on
    ns.sandbox = True
    with pytest.raises(SystemExit):
        cli.cmd_run(ns)
    assert seen["sandbox"] is True           # explicit opt-in still works
    ns.no_sandbox = True
    with pytest.raises(SystemExit):
        cli.cmd_run(ns)
    assert seen["sandbox"] is False


def test_fake_launch_uses_resigned_copy_and_hooks(tmp_path, monkeypatch):
    fake_app = tmp_path / "Claude-fake.app"
    (fake_app / "Contents/MacOS").mkdir(parents=True)
    (fake_app / "Contents/MacOS/Claude").write_text("x")
    monkeypatch.setattr(macos, "fake_app_path", lambda: fake_app)
    monkeypatch.setattr(macos, "ensure_hooks", lambda hostname=False: [tmp_path / "fakeid.dylib"] + ([tmp_path / "gethost.dylib"] if hostname else []))
    argv, env = macos.build_launch(8899, [], False, fake={"machine_id": "ab" * 16, "hostname": "guarded-host"})
    assert argv[0] == str(fake_app / "Contents/MacOS/Claude")
    assert env["DECLAUDE_FAKE_MACHINE_ID"] == "ab" * 16
    assert env["DECLAUDE_FAKE_HOSTNAME"] == "guarded-host"
    assert "fakeid.dylib" in env["DYLD_INSERT_LIBRARIES"] and "gethost.dylib" in env["DYLD_INSERT_LIBRARIES"]
    argv2, env2 = macos.build_launch(8899, [], False, fake={"machine_id": "cd" * 16})
    assert argv2[0] == str(fake_app / "Contents/MacOS/Claude")
    assert "DECLAUDE_FAKE_HOSTNAME" not in env2 and "gethost.dylib" not in env2["DYLD_INSERT_LIBRARIES"]
    argv3, env3 = macos.build_launch(8899, [], False)
    assert argv3[0] == str(macos.claude_binary()) and "DYLD_INSERT_LIBRARIES" not in env3


def test_fake_machine_id_persists(tmp_path, monkeypatch):
    monkeypatch.setattr(macos, "CONF_DIR", tmp_path / "conf")
    v1 = macos.fake_machine_id(); v2 = macos.fake_machine_id()
    assert v1 == v2 and len(v1) == 32 and all(c in "0123456789abcdef" for c in v1)
    assert ((tmp_path / "conf" / "fake-machine-id").stat().st_mode & 0o777) == 0o600


def test_prepare_fake_app_builds_once_and_rebuilds_on_change(tmp_path, monkeypatch):
    import plistlib, shutil, subprocess as sp
    conf = tmp_path / "conf"; monkeypatch.setattr(macos, "CONF_DIR", conf)
    src = tmp_path / "Claude.app"
    (src / "Contents/MacOS").mkdir(parents=True)
    exe = src / "Contents/MacOS/Claude"; exe.write_text("v1")
    (src / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": "1.0"}))
    monkeypatch.setattr(macos, "claude_app", lambda: src)
    calls = []
    def fake_run(cmd, **kw):
        calls.append(list(cmd))
        if cmd[0] == "ditto":
            shutil.copytree(cmd[1], cmd[2])
        return sp.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(macos.subprocess, "run", fake_run)
    dst = macos.prepare_fake_app()
    assert dst.exists() and dst == conf / "Claude-fake.app"
    assert calls[0][0] == "ditto" and calls[1][0] == "codesign"
    assert "--deep" in calls[1] and "--sign" in calls[1] and calls[1][-1].endswith(".tmp.app")
    calls.clear()
    assert macos.prepare_fake_app() == dst and calls == []
    os.utime(exe, (exe.stat().st_atime, exe.stat().st_mtime + 5))
    macos.prepare_fake_app()
    assert calls and calls[0][0] == "ditto"


def test_ensure_hooks_compiles(tmp_path, monkeypatch):
    import shutil as sh
    if not sh.which("clang"):
        pytest.skip("clang not available")
    monkeypatch.setattr(macos, "CONF_DIR", tmp_path / "conf")
    hooks = macos.ensure_hooks(hostname=True)
    assert [h.name for h in hooks] == ["fakeid.dylib", "gethost.dylib"]
    assert all(h.exists() for h in hooks)
    m = hooks[0].stat().st_mtime_ns
    assert macos.ensure_hooks(hostname=True) == hooks and hooks[0].stat().st_mtime_ns == m


def test_cli_run_fake_id_flag(tmp_path, monkeypatch):
    import types
    monkeypatch.setenv("DECLAUDE_HOME", str(tmp_path / "conf"))
    monkeypatch.setattr(cli, "ensure_daemon", lambda *a, **k: True)
    monkeypatch.setattr(macos, "daemon_up", lambda port: True)
    monkeypatch.setattr(M, "apply_pending", lambda: {"clear": [], "prefs": []})
    monkeypatch.setattr(M, "pending", lambda: {"clear": [], "prefs": []})
    monkeypatch.setattr(macos, "CONF_DIR", tmp_path / "conf")
    monkeypatch.setattr(macos, "fake_machine_id", lambda: "ef" * 16)
    pol = {"sandbox": {"hide": {".aws": True}, "machine_id": True, "hostname": True}}
    class FakePolicy:
        def snapshot(self): return pol
    monkeypatch.setattr(cli, "Policy", FakePolicy)
    seen = {}
    class FakeP:
        def wait(self): return 0
    def fake_launch(port, hide, sandbox=False, extra_args=(), env_extra=None, fake=None):
        seen.update(fake=fake, sandbox=sandbox); return FakeP()
    monkeypatch.setattr(macos, "launch", fake_launch)
    ns = types.SimpleNamespace(proxy_port=8899, hide=None, no_sandbox=False, sandbox=False, fake_id=True, fake_hostname="guarded-host", args=[])
    with pytest.raises(SystemExit):
        cli.cmd_run(ns)
    assert seen["fake"] == {"machine_id": "ef" * 16, "hostname": "guarded-host"} and seen["sandbox"] is False
    pol["sandbox"]["hostname"] = False
    with pytest.raises(SystemExit):
        cli.cmd_run(ns)
    assert seen["fake"] == {"machine_id": "ef" * 16}
    pol["sandbox"]["machine_id"] = False
    with pytest.raises(SystemExit):
        cli.cmd_run(ns)
    assert seen["fake"] is None
    ns.fake_id = False
    with pytest.raises(SystemExit):
        cli.cmd_run(ns)
    assert seen["fake"] is None


def test_sandbox_profile_hides_plain_files(tmp_path, monkeypatch):
    monkeypatch.setattr(macos, "HOME", tmp_path)
    monkeypatch.setattr(macos, "CONF_DIR", tmp_path / "conf")
    (tmp_path / ".netrc").write_text("secret"); (tmp_path / "other").write_text("fine")
    prof = str(macos.write_profile([".netrc", ".missing"]))
    cat = lambda f: subprocess.run(["/usr/bin/sandbox-exec", "-f", prof, "/bin/cat", str(tmp_path / f)], capture_output=True).returncode
    assert cat(".netrc") != 0 and cat("other") == 0


def test_demo_daemon_does_not_write_the_real_policy(tmp_path, monkeypatch):
    from declaude import policy
    real = tmp_path / "policy.json"
    monkeypatch.setattr(policy.Policy.__init__, "__defaults__", (real,))
    daemon.Daemon(demo=True).policy.set_group("core", "block")
    assert not real.exists()


def test_bundled_daemon_runs_from_a_copy_outside_the_app(tmp_path):
    root = Path(__file__).resolve().parent.parent
    res, home = tmp_path / "Resources", tmp_path / "home"
    (res / "declaude").mkdir(parents=True); (home / ".local/bin").mkdir(parents=True)
    (res / "declaude/cli.py").write_text("new")
    (res / "start-daemon.sh").write_text((root / "macapp/start-daemon.sh").read_text())
    conf = tmp_path / "conf"; (conf / "app/declaude").mkdir(parents=True)
    (conf / "app/declaude/stale.py").write_text("old"); (conf / "policy.json").write_text("mine")
    py = home / ".local/bin/python3"
    py.write_text('#!/bin/sh\n[ "$1" = -c ] && exit 0\necho "$PWD|$*|$__CFBundleIdentifier"\n'); py.chmod(0o755)
    r = subprocess.run(["/bin/sh", str(res / "start-daemon.sh")],
                       env={"HOME": str(home), "DECLAUDE_HOME": str(conf), "PATH": "/usr/bin:/bin", "__CFBundleIdentifier": "x"})
    assert r.returncode == 0
    assert (conf / "daemon.log").read_text().strip().endswith("conf/app|-m declaude.cli serve|")
    assert [p.name for p in (conf / "app/declaude").iterdir()] == ["cli.py"] and (conf / "policy.json").read_text() == "mine"
