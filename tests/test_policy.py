import tempfile, pathlib
from declaude.policy import Policy


def mk():
    return Policy(pathlib.Path(tempfile.mkdtemp()) / "p.json")


def test_groups_decide():
    p = mk()
    assert p.decide("bridge.claudeusercontent.com") == ("block", "bridge")
    assert p.decide("o9.ingest.sentry.io") == ("block", "telemetry")
    assert p.decide("api.anthropic.com") == ("allow", "core")
    assert p.decide("random.example") == ("allow", "default")


def test_group_toggle_persists():
    p = mk()
    p.set_group("bridge", "allow")
    assert Policy(p.path).decide("x.claudeusercontent.com")[0] == "allow"


def test_custom_overrides_group_and_clears():
    p = mk()
    p.set_custom("api.anthropic.com", "block")
    assert p.decide("API.anthropic.com.") == ("block", "custom")
    p.set_custom("api.anthropic.com", "clear")
    assert p.decide("api.anthropic.com") == ("allow", "core")


def test_strict_mode_and_bad_input():
    p = mk()
    p.set_default("block")
    assert p.decide("unknown.test") == ("block", "default")
    for bad in ("a b", "x.com/path", ""):
        try: p.set_custom(bad, "block"); assert False
        except ValueError: pass


def test_sandbox_toggles():
    p = mk()
    p.set_sandbox("machine_id", False); p.set_sandbox("hide", True, ".ssh")
    s = Policy(p.path).snapshot()["sandbox"]
    assert s["machine_id"] is False and s["hide"][".ssh"] is True


def test_most_specific_pattern_wins():
    p = mk()
    assert p.decide("downloads.claude.ai") == ("allow", "updates")   # not swallowed by *.claude.ai (core)
    assert p.decide("assets.claude.ai") == ("allow", "assets")
    assert p.decide("chat.claude.ai") == ("allow", "core")
    p.set_group("updates", "block")
    assert p.decide("downloads.claude.ai") == ("block", "updates")
    assert p.decide("claude.ai") == ("allow", "core")
