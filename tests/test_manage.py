import json, os, signal, subprocess, sys, time
from pathlib import Path
import pytest
from declaude import manage as M


@pytest.fixture
def env(tmp_path, monkeypatch):
    ch, dh = tmp_path / "claude", tmp_path / "desktop"
    (ch / "projects").mkdir(parents=True); dh.mkdir()
    cj = tmp_path / "claude.json"; cj.write_text(json.dumps({"projects": {str(tmp_path / "proj"): {}}}))
    (tmp_path / "proj" / ".claude").mkdir(parents=True)
    monkeypatch.setenv("DECLAUDE_CLAUDE_HOME", str(ch)); monkeypatch.setenv("DECLAUDE_DESKTOP_HOME", str(dh))
    monkeypatch.setenv("DECLAUDE_CLAUDE_JSON", str(cj))
    monkeypatch.setattr(M, "BACKUPS", tmp_path / "backups"); monkeypatch.setattr(M, "PENDING", tmp_path / "pending.json")
    monkeypatch.setattr(M, "CONF_DIR", tmp_path)
    trashed = []
    def fake_trash(p):
        trashed.append(str(p)); (tmp_path / "trashbin").mkdir(exist_ok=True)
        os.replace(p, tmp_path / "trashbin" / f"{len(trashed)}-{os.path.basename(p)}")
    monkeypatch.setattr(M, "trash", fake_trash)
    return type("E", (), {"tmp": tmp_path, "ch": ch, "dh": dh, "trashed": trashed, "proj": tmp_path / "proj"})


def transcript(path, prompt="hello world", cwd="/x", age_days=0, size=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    recs = [{"type": "session-owner"}, {"type": "user", "cwd": cwd, "gitBranch": "main", "message": {"content": "<command-name>x</command-name>"}},
            {"type": "user", "cwd": cwd, "message": {"content": [{"type": "text", "text": prompt}]}}]
    path.write_text("\n".join(json.dumps(r) for r in recs) + "\n" + "x" * size)
    t = time.time() - age_days * 86400; os.utime(path, (t, t))


def test_mangle_matches_claude_dir_naming():
    assert M.mangle("/home/u/Desktop/ecg") == "-home-u-Desktop-ecg"
    assert M.mangle("/a/.config/b") == "-a--config-b"


def test_transcript_summary_skips_wrapper_messages(env):
    p = env.ch / "projects" / "-x" / "s1.jsonl"; transcript(p, prompt="fix the login bug", cwd="/work/app")
    s = M.transcript_summary(p)
    assert s["first_prompt"] == "fix the login bug" and s["cwd"] == "/work/app" and s["branch"] == "main"


def test_sessions_active_and_recent(env):
    cwd = "/work/app"; pd = env.ch / "projects" / M.mangle(cwd)
    transcript(pd / "old.jsonl", "old one", cwd, age_days=5); transcript(pd / "new.jsonl", "newest one", cwd)
    snap = {"procs": [{"pid": 10, "ppid": 1, "role": "claude code", "cwd": cwd, "age_s": 60, "cpu": 1.0, "pss_mb": 100, "origin": "Claude Desktop", "exe": "/x"},
                      {"pid": 11, "ppid": 10, "role": "mcp server", "cwd": cwd, "exe": "/y", "cmd": "node s.js", "pss_mb": 5}]}
    s = M.sessions(snap)
    assert s["active"][0]["session_id"] == "new" and s["active"][0]["children"] == 1 and s["active"][0]["first_prompt"] == "newest one"
    assert [r["session_id"] for r in s["recent"]][:2] == ["new", "old"] and s["totals"]["sessions"] == 2


def test_trash_old_transcripts_dry_run_protects_live_projects(env):
    live, dead = "/work/live", "/work/dead"
    transcript(env.ch / "projects" / M.mangle(live) / "a.jsonl", cwd=live, age_days=90)
    transcript(env.ch / "projects" / M.mangle(dead) / "b.jsonl", cwd=dead, age_days=90)
    transcript(env.ch / "projects" / M.mangle(dead) / "c.jsonl", cwd=dead, age_days=2)
    r = M.trash_old_transcripts(30, protected_cwds=[live], dry_run=True)
    assert r["files"] == 1 and env.trashed == []                       # dry run touches nothing
    M.trash_old_transcripts(30, protected_cwds=[live], dry_run=False)
    assert [os.path.basename(t) for t in env.trashed] == ["b.jsonl"]   # only the old one in the unprotected project
    assert (env.ch / "projects" / M.mangle(live) / "a.jsonl").exists() and (env.ch / "projects" / M.mangle(dead) / "c.jsonl").exists()
    with pytest.raises(ValueError):
        M.trash_old_transcripts(0)


def test_trash_transcript_rejects_outside_paths(env):
    outside = env.tmp / "secret.jsonl"; outside.write_text("{}")
    with pytest.raises(ValueError):
        M.trash_transcript(str(outside))
    with pytest.raises(ValueError):
        M.trash_transcript(str(env.ch / "projects" / ".." / ".." / "secret.jsonl"))
    notjsonl = env.ch / "projects" / "-p" / "notes.txt"; notjsonl.parent.mkdir(); notjsonl.write_text("x")
    with pytest.raises(ValueError):
        M.trash_transcript(str(notjsonl))


def test_memory_inventory_and_traversal_guard(env):
    (env.ch / "CLAUDE.md").write_text("global rules here")
    md = env.ch / "projects" / "-p" / "memory"; md.mkdir(parents=True); (md / "MEMORY.md").write_text("remembers a thing")
    (env.proj / "CLAUDE.md").write_text("project rules")
    kinds = {m["kind"] for m in M.memory_inventory()}
    assert kinds == {"global instructions", "auto memory", "project instructions"}
    assert M.read_memory(str(env.ch / "CLAUDE.md")) == "global rules here"
    with pytest.raises(ValueError):
        M.read_memory("/etc/passwd")
    with pytest.raises(ValueError):
        M.trash_memory(str(env.ch / "projects" / "-p" / "memory" / ".." / ".." / ".." / "claude.json"))
    M.trash_memory(str(md / "MEMORY.md")); assert len(env.trashed) == 1


def test_clear_cache_blocked_while_running_then_queued_and_applied(env):
    cache = env.dh / "Cache"; cache.mkdir(); (cache / "f").write_text("x" * 1000)
    r = M.clear_cache("d_web", running=True)
    assert r["queued"] and (cache / "f").exists()                       # nothing deleted while Claude is open
    assert M.pending()["clear"] == ["d_web"]
    done = M.apply_pending()
    assert done["cleared"] == ["d_web"] and cache.is_dir() and not (cache / "f").exists()   # dir kept, contents gone
    assert M.pending()["clear"] == []


def test_clear_cache_never_follows_symlinks(env):
    outside = env.tmp / "precious"; outside.mkdir(); (outside / "keep.txt").write_text("keep")
    cache = env.dh / "Cache"; cache.mkdir(); (cache / "link").symlink_to(outside)
    M.clear_cache("d_web", running=False)
    assert (outside / "keep.txt").read_text() == "keep"


def test_history_tier_goes_to_trash_not_rm(env):
    (env.ch / "history.jsonl").write_text("prompt\n")
    r = M.clear_cache("c_prompts", running=False)
    assert r["recoverable"] and len(env.trashed) == 1 and not (env.ch / "history.jsonl").exists()


def test_cache_dry_run_reports_size_without_deleting(env):
    (env.ch / "paste-cache").mkdir(); (env.ch / "paste-cache" / "a").write_text("y" * 500)
    assert M.clear_cache("c_paste", running=False, dry_run=True)["freed"] == 500
    assert (env.ch / "paste-cache" / "a").exists()
    with pytest.raises(ValueError):
        M.clear_cache("../../etc", running=False)


def test_desktop_prefs_edits_preserve_other_keys_and_back_up(env):
    cfg = {"keep": 1, "preferences": {"coworkBrowserToolsEnabled": True, "bypassPermissionsOptInByAccount": {"a": True, "b": True},
                                       "chromeExtension": {"pairedDeviceName": "x"}, "launchPreviewAllowedOrigins": ["https://a", "https://b"], "other": 5}}
    (env.dh / "claude_desktop_config.json").write_text(json.dumps(cfg))
    M.apply_pref({"set": "coworkBrowserToolsEnabled", "value": False})
    M.apply_pref({"revoke_bypass": True}); M.apply_pref({"unpair_browser": True})
    M.apply_pref({"list_remove": "launchPreviewAllowedOrigins", "item": "https://a"})
    out = json.loads((env.dh / "claude_desktop_config.json").read_text())
    pf = out["preferences"]
    assert out["keep"] == 1 and pf["other"] == 5
    assert pf["coworkBrowserToolsEnabled"] is False and pf["bypassPermissionsOptInByAccount"] == {"a": False, "b": False}
    assert "chromeExtension" not in pf and pf["launchPreviewAllowedOrigins"] == ["https://b"]
    assert len(list(M.BACKUPS.iterdir())) == 4
    for bad in ({"set": "remoteToolsDeviceName", "value": True}, {"set": "coworkBrowserToolsEnabled", "value": "yes"}, {"list_remove": "x", "item": "y"}, {"nope": 1}):
        with pytest.raises(ValueError):
            M.apply_pref(bad)


def test_pref_edit_is_queued_while_claude_runs(env):
    (env.dh / "claude_desktop_config.json").write_text(json.dumps({"preferences": {"coworkWebSearchEnabled": True}}))
    r = M.queue_or_apply_pref({"set": "coworkWebSearchEnabled", "value": False}, running=True)
    assert r["queued"] and json.loads((env.dh / "claude_desktop_config.json").read_text())["preferences"]["coworkWebSearchEnabled"] is True
    M.apply_pending()
    assert json.loads((env.dh / "claude_desktop_config.json").read_text())["preferences"]["coworkWebSearchEnabled"] is False


def test_settings_presets_idempotent_undoable_and_preserve_keys(env):
    sp = env.ch / "settings.json"; sp.write_text(json.dumps({"model": "m", "hooks": {"Stop": []}, "permissions": {"allow": ["Bash(ls)"]}})); os.chmod(sp, 0o600)
    M.settings_apply({"op": "preset", "name": "secrets"}); M.settings_apply({"op": "preset", "name": "secrets"})
    s = json.loads(sp.read_text())
    assert s["model"] == "m" and s["hooks"] == {"Stop": []} and s["permissions"]["allow"] == ["Bash(ls)"]
    assert s["permissions"]["deny"].count("Read(~/.ssh/**)") == 1
    assert oct(sp.stat().st_mode & 0o777) == "0o600"
    assert M.settings_view()["presets"]["secrets"]["applied"] is True
    M.settings_apply({"op": "unpreset", "name": "secrets"})
    assert not json.loads(sp.read_text())["permissions"].get("deny")
    M.settings_undo()                                                    # back to the state before unpreset
    assert "Read(~/.ssh/**)" in json.loads(sp.read_text())["permissions"]["deny"]


def test_settings_validation_and_flags(env):
    (env.ch / "settings.json").write_text("{}")
    for bad in ({"op": "default_mode", "mode": "bypassPermissions"}, {"op": "add_rule", "list": "allow", "rule": "Bash(rm -rf /)\nx"},
                {"op": "add_rule", "list": "weird", "rule": "Bash(ls)"}, {"op": "deny_mcp", "name": "../x", "value": True}, {"op": "nope"}):
        with pytest.raises((ValueError, KeyError)):
            M.settings_apply(bad)
    M.settings_apply({"op": "bypass_disabled", "value": True}); M.settings_apply({"op": "hooks_disabled", "value": True})
    M.settings_apply({"op": "deny_mcp", "name": "github", "value": True}); M.settings_apply({"op": "default_mode", "mode": "plan"})
    v = M.settings_view()
    assert v["bypass_disabled"] and v["hooks_disabled"] and v["denied_mcp"] == ["github"] and v["defaultMode"] == "plan"
    M.settings_apply({"op": "bypass_disabled", "value": False}); M.settings_apply({"op": "deny_mcp", "name": "github", "value": False})
    v = M.settings_view(); assert not v["bypass_disabled"] and v["denied_mcp"] == []


def test_project_settings_only_for_known_projects(env):
    M.settings_apply({"op": "add_rule", "list": "deny", "rule": "Bash(curl:*)"}, cwd=str(env.proj))
    assert "Bash(curl:*)" in json.loads((env.proj / ".claude" / "settings.local.json").read_text())["permissions"]["deny"]
    with pytest.raises(ValueError):
        M.settings_apply({"op": "add_rule", "list": "deny", "rule": "Bash(curl:*)"}, cwd="/etc")


@pytest.mark.skipif(sys.platform == "darwin", reason="Linux-only: /proc process state")
def test_proc_actions_only_inside_the_tree_and_really_work(env):
    p = subprocess.Popen(["sleep", "60"])
    try:
        exe = os.readlink(f"/proc/{p.pid}/exe")
        snap = {"procs": [{"pid": p.pid, "exe": exe, "role": "tool call", "ppid": 1, "cmd": "sleep"}]}
        state = lambda: open(f"/proc/{p.pid}/stat").read().rsplit(")", 1)[1].split()[0]
        M.proc_action(p.pid, "stop", snap); time.sleep(0.2); assert state() == "T"
        M.proc_action(p.pid, "cont", snap); time.sleep(0.2); assert state() in ("S", "R")
        cur = os.getpriority(os.PRIO_PROCESS, p.pid)
        M.proc_action(p.pid, "nice", snap, nice=cur + 5); assert os.getpriority(os.PRIO_PROCESS, p.pid) == cur + 5
        with pytest.raises(ValueError, match="only lower"):
            M.proc_action(p.pid, "nice", snap, nice=max(1, cur + 5 - 3))   # raising priority needs root: clear message, no crash
        with pytest.raises(ValueError):
            M.proc_action(os.getpid(), "term", snap)                      # not in the snapshot
        with pytest.raises(ValueError):
            M.proc_action(p.pid, "term", {"procs": [{"pid": p.pid, "exe": "/usr/bin/other", "role": "x", "ppid": 1}]})   # pid-reuse guard
        with pytest.raises(ValueError):
            M.proc_action(p.pid, "nice", snap, nice=0)
        M.proc_action(p.pid, "term", snap); p.wait(timeout=5); assert p.returncode == -signal.SIGTERM
    finally:
        if p.poll() is None: p.kill()


def test_orphan_mcp_servers_detected(env):
    snap = {"procs": [{"pid": 1, "ppid": 0, "role": "claude code", "cmd": "c", "pss_mb": 1},
                      {"pid": 2, "ppid": 1, "role": "mcp server", "cmd": "node ok.js", "pss_mb": 5},
                      {"pid": 3, "ppid": 999, "role": "mcp server", "cmd": "node orphan.js", "pss_mb": 9, "age_s": 7000}]}
    assert [o["pid"] for o in M.orphans(snap)] == [3]


@pytest.mark.skipif(sys.platform == "darwin", reason="Linux-only: freedesktop Trash")
def test_real_gio_trash_is_recoverable(tmp_path):
    scratch = Path(os.environ.get("TMPDIR", "/tmp")) / "declaude-trash-test.txt"
    scratch.write_text("recover me")
    M.trash.__wrapped__ if hasattr(M.trash, "__wrapped__") else None
    from declaude import manage as real
    import importlib; real = importlib.reload(real)
    try:
        real.trash(scratch)
    except (RuntimeError, FileNotFoundError) as e:                    # a headless CI box may have no working trash backend
        scratch.unlink(missing_ok=True); pytest.skip(f"gio trash is not usable here: {e}")
    assert not scratch.exists()
    trashed = Path.home() / ".local/share/Trash/files" / scratch.name
    assert trashed.exists() and trashed.read_text() == "recover me"
    trashed.unlink()
    info = Path.home() / ".local/share/Trash/info" / (scratch.name + ".trashinfo")
    info.unlink(missing_ok=True)


def test_backups_are_per_file_not_per_filename(env):
    """Two projects both have a settings.local.json. Undo in one must never restore the other's backup."""
    a, b = env.tmp / "pa", env.tmp / "pb"
    for p in (a, b): (p / ".claude").mkdir(parents=True)
    cj = env.tmp / "claude.json"; cj.write_text(json.dumps({"projects": {str(a): {}, str(b): {}}}))
    (a / ".claude" / "settings.local.json").write_text(json.dumps({"marker": "A0"})); (b / ".claude" / "settings.local.json").write_text(json.dumps({"marker": "B0"}))
    M.settings_apply({"op": "add_rule", "list": "deny", "rule": "Bash(a:*)"}, cwd=str(a))
    M.settings_apply({"op": "add_rule", "list": "deny", "rule": "Bash(b:*)"}, cwd=str(b))        # B's backup is the NEWEST overall
    M.settings_undo(cwd=str(a))
    assert json.loads((a / ".claude" / "settings.local.json").read_text()) == {"marker": "A0"}   # A got A's own backup
    assert "Bash(b:*)" in json.loads((b / ".claude" / "settings.local.json").read_text())["permissions"]["deny"]   # B untouched


def test_broken_config_is_never_overwritten(env):
    s, d = env.ch / "settings.json", env.dh / "claude_desktop_config.json"
    for p in (s, d):
        p.write_text('{"keep": 1, oops')
    with pytest.raises(ValueError):
        M.settings_apply({"op": "default_mode", "mode": "plan"})
    with pytest.raises(ValueError):
        M.edit_settings(lambda x: x.update(a=1))
    with pytest.raises(ValueError):
        M.apply_pref({"set": "coworkWebSearchEnabled", "value": False})
    assert s.read_text() == d.read_text() == '{"keep": 1, oops'
