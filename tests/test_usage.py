import json, os, time
from pathlib import Path
import pytest
from declaude import manage as M, usage as U

NOW = 1_800_000_000.0


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))


def amsg(mid, t, model="claude-sonnet-5-5", inp=2, out=100, cc=1000, cr=5000, think=10, cwd="/w/app", side=False):
    return json.dumps({"type": "assistant", "timestamp": iso(t), "cwd": cwd, "isSidechain": side, "requestId": "req_" + mid,
                       "message": {"id": mid, "model": model, "usage": {"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": cc,
                                                                         "cache_read_input_tokens": cr, "output_tokens_details": {"thinking_tokens": think}}}})


def limit(t, wtype="five_hour", status="rejected", resets=None, rid="r1"):
    return json.dumps({"type": "assistant", "timestamp": iso(t), "requestId": rid, "apiError": "usage_limit_reached",
                       "apiErrorParams": {"rate_limit_info": {"status": status, "resetsAt": resets, "rateLimitType": wtype, "overageStatus": "rejected", "isUsingOverage": False}}, "message": {"id": "x" + rid, "content": []}})


@pytest.fixture
def env(tmp_path, monkeypatch):
    ch = tmp_path / "claude"; (ch / "projects" / "-w-app").mkdir(parents=True)
    monkeypatch.setenv("DECLAUDE_CLAUDE_HOME", str(ch)); monkeypatch.setenv("DECLAUDE_CLAUDE_JSON", str(tmp_path / "cj.json"))
    monkeypatch.setattr(time, "time", lambda: NOW)
    (tmp_path / "cj.json").write_text(json.dumps({"oauthAccount": {"organizationRateLimitTier": "default_claude_max_5x", "hasExtraUsageEnabled": True,
                                                                   "subscriptionCreatedAt": "2026-04-15T09:32:50Z", "emailAddress": "secret@example.com"}}))
    f = ch / "projects" / "-w-app" / "s1.jsonl"
    return type("E", (), {"ch": ch, "f": f, "idx": U.Index(tmp_path / "u.db"), "tmp": tmp_path})


def write(f, lines, mode="w"):
    with open(f, mode) as fh:
        fh.write("\n".join(lines) + "\n")
    os.utime(f, (NOW, NOW))


def test_streamed_message_repeats_are_counted_once(env):
    # the same message id on 4 lines, as Claude Code streams it: usage must count once, with the largest output
    write(env.f, [amsg("m1", NOW - 60, out=40), amsg("m1", NOW - 59, out=40), amsg("m1", NOW - 58, out=428), amsg("m1", NOW - 57, out=428), amsg("m2", NOW - 30, out=10)])
    env.idx.update()
    w = env.idx.summary(NOW)["windows"]["5h"]
    assert w["messages"] == 2 and w["output"] == 438 and w["input"] == 4 and w["cache_write"] == 2000 and w["cache_read"] == 10000
    assert w["fresh"] == 4 + 438 + 2000                                      # fresh work excludes cheap cache reads


def test_windows_models_projects_and_days(env):
    write(env.f, [amsg("a", NOW - 3600), amsg("b", NOW - 3 * 3600, model="claude-opus-5"), amsg("c", NOW - 20 * 3600), amsg("d", NOW - 3 * 86400),
                  amsg("e", NOW - 20 * 86400), amsg("old", NOW - 40 * 86400)])
    env.idx.update()
    s = env.idx.summary(NOW)
    assert [s["windows"][k]["messages"] for k in ("5h", "24h", "7d", "30d")] == [2, 3, 4, 5]
    assert {m["model"] for m in s["models"]} == {"claude-sonnet-5-5", "claude-opus-5"} and s["projects"][0]["proj"] == "-w-app"
    assert len(s["daily"]) == 30 and sum(d["messages"] for d in s["daily"]) == 5


def test_limit_events_and_active_window(env):
    write(env.f, [amsg("a", NOW - 100), limit(NOW - 7200, "five_hour", "rejected", NOW - 3600, "r1"), limit(NOW - 600, "five_hour", "rejected", NOW + 1800, "r2"),
                  limit(NOW - 86400 * 2, "seven_day", "rejected", NOW - 86400, "r3"), limit(NOW - 500, "five_hour", "allowed_warning", None, "r4")])
    env.idx.update()
    s = env.idx.summary(NOW)
    assert s["limit_hits"]["five_hour"] == {"7d": 2, "30d": 2} and s["limit_hits"]["seven_day"] == {"7d": 1, "30d": 1}
    assert s["limit_active"]["resets"] == NOW + 1800 and s["limit_active"]["type"] == "five_hour"
    assert sum(d["limit_hits"] for d in s["daily"]) == 3                      # warnings are not hits


def test_no_active_limit_when_all_have_reset(env):
    write(env.f, [limit(NOW - 7200, resets=NOW - 3600)]); env.idx.update()
    assert env.idx.summary(NOW)["limit_active"] is None


def test_incremental_reads_only_new_bytes_and_waits_for_partial_lines(env):
    write(env.f, [amsg("a", NOW - 100)]); env.idx.update()
    with open(env.f, "a") as fh:                                              # a writer is mid-line: no newline yet
        fh.write(amsg("b", NOW - 50)[:40])
    os.utime(env.f, (NOW, NOW)); env.idx.update()
    assert env.idx.summary(NOW)["windows"]["5h"]["messages"] == 1
    with open(env.f, "a") as fh:
        fh.write(amsg("b", NOW - 50)[40:] + "\n" + amsg("c", NOW - 20) + "\n")
    os.utime(env.f, (NOW, NOW)); env.idx.update()
    assert env.idx.summary(NOW)["windows"]["5h"]["messages"] == 3
    env.idx.update(); assert env.idx.summary(NOW)["windows"]["5h"]["messages"] == 3     # re-run: nothing double counted


def test_rewritten_file_is_reindexed_and_old_files_skipped(env):
    write(env.f, [amsg("a", NOW - 100), amsg("b", NOW - 90)]); env.idx.update()
    write(env.f, [amsg("z", NOW - 10)]); env.idx.update()                      # shorter file => offset reset
    assert env.idx.summary(NOW)["windows"]["5h"]["messages"] == 3
    old = env.ch / "projects" / "-w-app" / "ancient.jsonl"; write(old, [amsg("q", NOW - 1000)])
    os.utime(old, (NOW - 90 * 86400, NOW - 90 * 86400)); env.idx.update()
    assert env.idx.summary(NOW)["windows"]["5h"]["messages"] == 3


def test_bad_lines_do_not_break_indexing(env):
    write(env.f, ['{"usage": broken', amsg("a", NOW - 10), '{"type":"assistant","timestamp":"nope","message":{"id":"x","usage":{"input_tokens":1}}}'])
    env.idx.update(); assert env.idx.summary(NOW)["windows"]["5h"]["messages"] == 1


def test_plan_reads_tier_without_exposing_identity(env):
    p = U.plan(); assert p["tier"] == "Claude Max 5x" and p["extra_usage"] is True and p["since"] == "2026-04-15"
    assert "secret@example.com" not in json.dumps(env.idx.summary(NOW))
    assert U.pretty_tier("default_claude_pro") == "Claude Pro" and U.pretty_tier("weird_tier") == "weird_tier" and U.pretty_tier(None) is None


def test_retries_inside_one_limit_are_a_single_episode(env):
    # three refused requests for the same window and reset time are ONE hit
    write(env.f, [limit(NOW - 900, "five_hour", "rejected", NOW + 3000, "a"), limit(NOW - 880, "five_hour", "rejected", NOW + 3000, "b"), limit(NOW - 860, "five_hour", "rejected", NOW + 3000, "c")])
    env.idx.update(); s = env.idx.summary(NOW)
    assert s["limit_hits"]["five_hour"] == {"7d": 1, "30d": 1} and s["limit_events"][0]["attempts"] == 3 and len(s["limit_events"]) == 1
