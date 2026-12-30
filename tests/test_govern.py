import json, os, shutil, subprocess, tempfile
from pathlib import Path
import pytest
from declaude import manage as M, govern as G


@pytest.fixture
def env(tmp_path, monkeypatch):
    ch, dh = tmp_path / "claude", tmp_path / "desktop"
    (ch / "projects").mkdir(parents=True); dh.mkdir()
    proj = tmp_path / "proj"; proj.mkdir()
    cj = tmp_path / "claude.json"; cj.write_text(json.dumps({"projects": {str(proj): {}}}))
    monkeypatch.setenv("DECLAUDE_CLAUDE_HOME", str(ch)); monkeypatch.setenv("DECLAUDE_DESKTOP_HOME", str(dh)); monkeypatch.setenv("DECLAUDE_CLAUDE_JSON", str(cj))
    monkeypatch.setattr(M, "BACKUPS", tmp_path / "backups")
    trashed = []
    def fake_trash(p):
        trashed.append(str(p)); (tmp_path / "bin").mkdir(exist_ok=True); os.replace(p, tmp_path / "bin" / f"{len(trashed)}-{Path(p).name}")
    monkeypatch.setattr(M, "trash", fake_trash); monkeypatch.setattr(G, "trash", fake_trash)
    return type("E", (), {"tmp": tmp_path, "ch": ch, "proj": proj, "trashed": trashed, "cj": cj})


def git(repo, *a, **kw):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=Dev", "-c", "user.email=dev@example.com", *a], capture_output=True, text=True, **kw)


def mkrepo(path):
    path.mkdir(parents=True, exist_ok=True); git(path, "init", "-q"); return path


# ---------------------------------------------------------------- instructions
def test_blocks_are_idempotent_and_preserve_user_text(env):
    gp = env.ch / "CLAUDE.md"; gp.write_text("# My rules\nBe terse.\n")
    G.set_block(str(gp), "authorship", True); G.set_block(str(gp), "authorship", True)
    t = gp.read_text()
    assert t.startswith("# My rules\nBe terse.") and t.count("declaude:authorship:begin") == 1 and "Never add Co-Authored-By" in t
    G.set_block(str(gp), "custom", True, "Reply in British English.")
    assert G.custom_block_text(gp.read_text()) == "Reply in British English."
    assert G.block_status(gp.read_text()) == {"authorship": True, "codebase": False, "custom": True}
    G.set_block(str(gp), "authorship", False); G.set_block(str(gp), "custom", False)
    assert gp.read_text() == "# My rules\nBe terse.\n"                     # exactly what the user wrote, nothing else


def test_instruction_paths_are_restricted(env):
    for bad in ("/etc/passwd", str(env.tmp / "elsewhere" / "CLAUDE.md"), str(env.ch / ".." / "x" / "CLAUDE.md")):
        with pytest.raises(ValueError):
            G.read_instructions(bad)
        with pytest.raises(ValueError):
            G.write_instructions(bad, "x")
    G.write_instructions(str(env.proj / "CLAUDE.md"), "project rules")             # a known project is allowed
    assert (env.proj / "CLAUDE.md").read_text() == "project rules"
    with pytest.raises(ValueError):
        G.write_instructions(str(env.ch / "CLAUDE.md"), "x" * 200_001)
    with pytest.raises(ValueError):
        G.set_block(str(env.ch / "CLAUDE.md"), "custom", True, "   ")


def test_write_instructions_backs_up_and_can_be_undone(env):
    gp = env.ch / "CLAUDE.md"; gp.write_text("v1")
    G.write_instructions(str(gp), "v2"); assert gp.read_text() == "v2"
    M.restore_latest(gp); assert gp.read_text() == "v1"


# ---------------------------------------------------------------- output styles
def test_output_style_lifecycle(env):
    G.write_style("Owner's voice", "Treat the user as the author", "Never credit an AI.\nBe brief.", keep_coding=True)
    st = G.list_styles(); assert st[0]["name"] == "Owner's voice" and st[0]["keep_coding"] and "Never credit an AI." in st[0]["body"]
    G.set_active_style("Owner's voice"); assert json.loads((env.ch / "settings.json").read_text())["outputStyle"] == "Owner's voice"
    with pytest.raises(ValueError):
        G.set_active_style("does-not-exist")
    G.set_active_style("default"); assert "outputStyle" not in json.loads((env.ch / "settings.json").read_text())
    G.delete_style(st[0]["file"]); assert len(env.trashed) == 1 and G.list_styles() == []
    with pytest.raises(ValueError):
        G.delete_style("../../etc/passwd")
    with pytest.raises(ValueError):
        G.write_style("x", "d", "   ")


# ---------------------------------------------------------------- attribution
def test_attribution_modes_and_project_overrides(env):
    assert G.attribution_state()["mode"] == "default"
    G.set_attribution("removed")
    s = json.loads((env.ch / "settings.json").read_text())
    assert s["attribution"] == {"commit": "", "pr": "", "sessionUrl": False} and G.attribution_state()["mode"] == "removed"
    (env.proj / ".claude").mkdir(); (env.proj / ".claude" / "settings.json").write_text(json.dumps({"attribution": {"commit": "Co-Authored-By: Claude <noreply@anthropic.com>"}}))
    assert G.attribution_state()["project_overrides"][0]["cwd"] == str(env.proj)       # a project can silently re-enable it
    G.set_attribution("custom", commit="Reviewed-by: me", pr="")
    assert G.attribution_state()["mode"] == "custom"
    G.set_attribution("default"); assert "attribution" not in json.loads((env.ch / "settings.json").read_text())
    with pytest.raises(ValueError):
        G.set_attribution("nonsense")


# ---------------------------------------------------------------- audit + commit hook, on real git repos
TRAIL = "\n\nCo-Authored-By: Claude <noreply@anthropic.com>"


def test_audit_counts_credit_lines_and_reads_only(env):
    r = mkrepo(env.proj)
    for i, msg in enumerate(["plain", "feat: a" + TRAIL, "fix: b\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)" + TRAIL, "chore"]):
        (r / f"f{i}").write_text(str(i)); git(r, "add", "-A"); git(r, "commit", "-q", "-m", msg)
    head = git(r, "rev-parse", "HEAD").stdout
    a = G.audit_repos()[0]
    assert (a["commits"], a["coauthor"], a["generated"]) == (4, 2, 1) and a["hook"] is False
    assert git(r, "rev-parse", "HEAD").stdout == head                                     # nothing was changed


def test_hook_strips_credit_chains_original_and_removes_cleanly(env):
    r = mkrepo(env.proj)
    orig = r / ".git" / "hooks" / "commit-msg"; orig.write_text("#!/bin/sh\necho ran >> \"$(dirname \"$0\")/../orig-ran\"\nexit 0\n"); orig.chmod(0o755)
    st = G.install_hook(str(r)); assert st["installed"] and st["chained"]
    (r / "a").write_text("1"); git(r, "add", "-A")
    p = git(r, "commit", "-q", "-m", "feat: add thing\n\nBody text here." + TRAIL + "\n🤖 Generated with [Claude Code](https://claude.com/claude-code)")
    assert p.returncode == 0, p.stderr
    msg = git(r, "log", "-1", "--format=%B").stdout
    assert "Co-Authored-By" not in msg and "Generated with" not in msg and "Body text here." in msg and msg.startswith("feat: add thing")
    assert (r / ".git" / "orig-ran").exists()                                              # the repo's own hook still ran
    G.install_hook(str(r)); assert G.hook_status(str(r))["installed"]                       # idempotent
    st = G.remove_hook(str(r)); assert not st["installed"] and orig.read_text().startswith("#!/bin/sh\necho ran")
    (r / "b").write_text("2"); git(r, "add", "-A"); git(r, "commit", "-q", "-m", "x" + TRAIL)
    assert "Co-Authored-By" in git(r, "log", "-1", "--format=%B").stdout                    # without the hook the credit stays


def test_hook_only_for_your_claude_repos(env):
    other = mkrepo(env.tmp / "other")
    with pytest.raises(ValueError):
        G.install_hook(str(other))


def test_rewrite_command_is_text_only():
    assert "filter-repo" in G.rewrite_command(None) and "FRESH CLONE" in G.rewrite_command(None)


# ---------------------------------------------------------------- skills / plugins
def mkskill(root, name, desc):
    d = root / "skills" / name; d.mkdir(parents=True); (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: >\n  {desc}\n  continued line\n---\nbody")


def test_skills_use_overrides_not_file_moves(env):
    mkskill(env.ch, "deploy", "Deploys the app"); mkskill(env.ch, "lint", "Lints")
    v = G.skills_view()["skills"]; assert {s["name"] for s in v} == {"deploy", "lint"} and "continued line" in v[0]["description"]
    G.set_skill("deploy", "off"); assert json.loads((env.ch / "settings.json").read_text())["skillOverrides"] == {"deploy": "off"}
    assert (env.ch / "skills" / "deploy" / "SKILL.md").exists()                              # the skill itself is untouched
    assert next(s for s in G.skills_view()["skills"] if s["name"] == "deploy")["state"] == "off"
    G.set_skill("deploy", "on"); assert "skillOverrides" not in json.loads((env.ch / "settings.json").read_text())
    for bad in (("nope", "off"), ("deploy", "maybe"), ("../x", "off")):
        with pytest.raises(ValueError):
            G.set_skill(*bad)


def test_plugins_toggle_only_installed(env):
    root = env.ch / "plugins" / "p" / "1.0"; (root / "skills" / "s1").mkdir(parents=True); (root / "skills" / "s1" / "SKILL.md").write_text("x")
    (root / "agents").mkdir(); (root / "agents" / "a.md").write_text("x"); (root / ".mcp.json").write_text(json.dumps({"mcpServers": {"m": {}}}))
    (env.ch / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"p@mk": [{"scope": "user", "version": "1.0", "installPath": str(root)}]}}))
    p = G.plugins_view()[0]; assert (p["skills"], p["agents"], p["mcp"], p["enabled"]) == (1, 1, 1, None)
    G.set_plugin("p@mk", False); assert json.loads((env.ch / "settings.json").read_text())["enabledPlugins"] == {"p@mk": False}
    with pytest.raises(ValueError):
        G.set_plugin("evil@mk", True)


# ---------------------------------------------------------------- MCP through the real CLI, in a throwaway HOME
needs_cli = pytest.mark.skipif(not G.claude_bin(), reason="claude CLI not installed")


@needs_cli
def test_mcp_add_and_remove_via_official_cli(env, tmp_path):
    home = tmp_path / "fakehome"; home.mkdir()
    G.mcp_add({"name": "files", "transport": "stdio", "command": "echo", "args": ["hi"], "env": {"K": "v"}}, home=home)
    G.mcp_add({"name": "docs", "transport": "http", "url": "https://example.com/mcp", "headers": {"Authorization": "Bearer x"}}, home=home)
    cfg = json.loads((home / ".claude.json").read_text())["mcpServers"]
    assert cfg["files"]["command"] == "echo" and cfg["docs"]["url"] == "https://example.com/mcp"
    G.mcp_remove("files", home=home); assert list(json.loads((home / ".claude.json").read_text())["mcpServers"]) == ["docs"]


def test_mcp_validation_rejects_before_running_anything(env, tmp_path):
    base = {"name": "ok", "transport": "stdio", "command": "echo"}
    for bad in ({**base, "name": "bad name; rm -rf"}, {**base, "command": ""}, {**base, "command": "a\nb"}, {**base, "env": {"1BAD": "x"}},
                {**base, "args": ["x"] * 51}, {"name": "u", "transport": "http", "url": "file:///etc/passwd"}, {"name": "u", "transport": "ftp"},
                {**base, "scope": "local", "cwd": "/etc"}, {**base, "scope": "galaxy"}):
        with pytest.raises(ValueError):
            G.mcp_add(bad, home=tmp_path)


# ---------------------------------------------------------------- privacy switches
def test_switches_write_env_and_settings_and_clean_up(env):
    G.set_switch("telemetry", True); G.set_switch("gitinstr", True); G.set_switch("skillshell", True)
    s = json.loads((env.ch / "settings.json").read_text())
    assert s["env"] == {"DISABLE_TELEMETRY": "1"} and s["includeGitInstructions"] is False and s["disableSkillShellExecution"] is True
    on = {x["id"]: x["on"] for x in G.switches_state()["switches"]}; assert on["telemetry"] and on["gitinstr"] and not on["webfetch"]
    for sid in ("telemetry", "gitinstr", "skillshell"): G.set_switch(sid, False)
    assert json.loads((env.ch / "settings.json").read_text()) == {}                           # leaves no residue
    G.set_cleanup_days(14); assert G.switches_state()["cleanup_days"] == 14
    for bad in (0, -3, 99999, "7", 1.5):
        with pytest.raises(ValueError):
            G.set_cleanup_days(bad)
    with pytest.raises(ValueError):
        G.set_switch("rm-rf", True)


# ---------------------------------------------------------------- hooks must never write into a project's working tree
def test_hook_refuses_a_hooks_folder_inside_the_project(env):
    r = mkrepo(env.proj)
    (r / ".husky").mkdir(); (r / ".husky" / "pre-commit").write_text("#!/bin/sh\nexit 0\n")
    git(r, "config", "core.hooksPath", ".husky")
    assert "shared hooks folder" in G.hook_blocked(str(r))
    with pytest.raises(ValueError, match="not changed"):
        G.install_hook(str(r))
    assert sorted(p.name for p in (r / ".husky").iterdir()) == ["pre-commit"]           # nothing was written into the project
    with pytest.raises(ValueError):
        G.remove_hook(str(r))
    a = G.audit_repos()[0]; assert a["hook_blocked"] and a["hook"] is False


def test_hook_all_skips_blocked_repos_and_reports_instead_of_failing(env):
    good = mkrepo(env.proj)
    bad = mkrepo(env.tmp / "huskyrepo"); (bad / ".husky").mkdir(); git(bad, "config", "core.hooksPath", ".husky")
    env.cj.write_text(json.dumps({"projects": {str(env.proj): {}, str(bad): {}}}))
    res = G.hook_all(True)
    assert res["repos"] == 1 and len(res["skipped"]) == 1 and "hooks folder" in res["note"]
    assert G.hook_status(str(good))["installed"] and not (bad / ".husky" / "commit-msg").exists()


def test_attribution_override_for_one_project_uses_the_private_local_file(env):
    (env.proj / ".claude").mkdir()
    shared = env.proj / ".claude" / "settings.json"; shared.write_text(json.dumps({"attribution": {"commit": "Co-Authored-By: Claude <noreply@anthropic.com>"}}))
    before = shared.read_text()
    G.set_attribution("removed", cwd=str(env.proj))
    assert shared.read_text() == before                                                        # the committed file is untouched
    local = json.loads((env.proj / ".claude" / "settings.local.json").read_text())
    assert local["attribution"] == {"commit": "", "pr": "", "sessionUrl": False}
    with pytest.raises(ValueError):
        G.set_attribution("removed", cwd="/etc")


# ---------------------------------------------------------------- what counts as an override
def test_a_project_rooted_at_home_does_not_override_itself(env, monkeypatch):
    """~ is a Claude 'project', and ~/.claude/settings.json is both its project file and the global file."""
    home = env.tmp / "home"; (home / ".claude").mkdir(parents=True)
    monkeypatch.setenv("DECLAUDE_CLAUDE_HOME", str(home / ".claude"))
    (home / ".claude" / "settings.json").write_text(json.dumps({"attribution": {"commit": "Co-Authored-By: Claude <noreply@anthropic.com>"}}))
    env.cj.write_text(json.dumps({"projects": {str(home): {}}}))
    assert G.attribution_state()["project_overrides"] == []


def test_override_is_judged_by_the_effective_setting(env):
    (env.proj / ".claude").mkdir()
    shared, local = env.proj / ".claude" / "settings.json", env.proj / ".claude" / "settings.local.json"
    shared.write_text(json.dumps({"attribution": {"commit": "Co-Authored-By: Claude <noreply@anthropic.com>"}}))
    assert [o["file"] for o in G.attribution_state()["project_overrides"]] == ["settings.json"]          # credit would appear
    local.write_text(json.dumps({"attribution": {"commit": "", "pr": "", "sessionUrl": False}}))
    assert G.attribution_state()["project_overrides"] == []                                              # the private file wins: fixed
    local.write_text(json.dumps({"attribution": {"commit": "Reviewed-by: me"}}))
    assert [o["file"] for o in G.attribution_state()["project_overrides"]] == ["settings.local.json"]     # a pr key is missing: default pr credit
    local.write_text(json.dumps({"attribution": False})); shared.write_text(json.dumps({"includeCoAuthoredBy": True}))
    assert G.attribution_state()["project_overrides"] == []
    local.unlink(); assert [o["file"] for o in G.attribution_state()["project_overrides"]] == ["settings.json"]
