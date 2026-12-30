import os, socket, sys
from pathlib import Path
import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS-only")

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
