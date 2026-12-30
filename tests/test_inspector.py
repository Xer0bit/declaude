from declaude import inspector as I


def role(exe, cmd, parent):
    return I._role(1, cmd, exe, parent)[0]


def test_mcp_server_is_a_direct_child_of_a_session():
    assert role("/usr/bin/node", "node /home/u/.claude/mcp/github/server.mjs", "claude code") == "mcp server"
    assert role("/usr/bin/python3", "python3 server.py", "claude code") == "mcp server"


def test_obvious_mcp_programs_stay_mcp_even_when_nested():
    assert role("/usr/bin/node", "npm exec context-retriever-mcp", "tool call") == "mcp server"


def test_test_runner_workers_are_tool_calls_not_mcp_servers():
    cmd = "node --test-coverage-functions=0 --test-concurrency=0 --inspect=0 worker.js"
    assert role("/usr/bin/node", cmd, "tool call") == "tool call"
    assert role("/usr/bin/node", cmd, "mcp server") == "tool call"      # no cascading of the mcp label down the tree


def test_electron_roles():
    assert role("/usr/lib/claude-desktop/claude-desktop", "/usr/lib/claude-desktop/claude-desktop --type=renderer", "desktop main") == "renderer"
    assert role("/usr/lib/claude-desktop/resources/disclaimer", "disclaimer --pgroup -- x", "desktop main") == "wrapper"
