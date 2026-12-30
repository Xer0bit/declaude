from declaude import advice as A

GUARDED = {"running": True, "proxied": True, "sandboxed": True, "fake_machine_id": True, "in_scope": True}
FW_ON = {"active": True}


def data(**kw):
    d = {"guard": GUARDED, "firewall": FW_ON, "snap": {"procs": [{"role": "desktop main", "stale_binary": False}]}, "access": {"perm": {"hooks": []}}}
    d.update(kw); return d


def mg(**kw):
    m = {"desktop": {"bypass_opted_in": False, "bypass_accounts": 0}, "settings": {"bypass_disabled": True, "hooks_disabled": False},
         "pending": {"clear": [], "prefs": []}, "orphans": [], "scope": {"memory_current": 2 * 2**30, "memory_high": None},
         "gov": {"attribution": {"mode": "removed", "project_overrides": []}, "audit": [],
                 "instructions": {"blocks": {"authorship": True}, "global_path": "/g/CLAUDE.md"},
                 "switches": {"switches": [{"id": "nonessential", "on": True}, {"id": "telemetry", "on": True}]}},
         "usage": {"limit_active": None, "limit_hits": {}, "projects": []}}
    m.update(kw); return m


def ids(items):
    return [a["id"] for a in items]


def test_a_healthy_setup_has_no_advice():
    assert A.recommend(data(), mg()) == []


def test_everything_is_safe_with_no_data_at_all():
    assert A.recommend(None, None) == [] and A.recommend({}, {}) == []


def test_unguarded_claude_is_high_and_needs_a_restart_not_a_one_click():
    d = data(guard={"running": True, "proxied": False, "sandboxed": False, "fake_machine_id": False, "in_scope": False}, firewall={"active": False})
    r = A.recommend(d, mg())
    assert ids(r) == ["unguarded"] and r[0]["sev"] == "high" and r[0]["actions"] == [{"restart": True}] and r[0]["one_click"] is False
    partly = data(guard={**GUARDED, "proxied": False}); assert A.recommend(partly, mg())[0]["sev"] == "medium"
    assert A.recommend(data(guard={"running": False}), mg()) == []            # not running: nothing to protect


def test_stale_binary_and_queued_changes_suggest_a_restart():
    d = data(snap={"procs": [{"role": "desktop main", "stale_binary": True}]})
    assert "stale" in ids(A.recommend(d, mg()))
    r = A.recommend(data(), mg(pending={"clear": ["d_web"], "prefs": [{"revoke_bypass": True}]}))
    assert ids(r) == ["pending"] and "2 changes" in r[0]["title"]


def test_bypass_mode_gets_both_fixes_in_one_click():
    r = A.recommend(data(), mg(desktop={"bypass_opted_in": True, "bypass_accounts": 1}, settings={"bypass_disabled": False}))
    b = next(a for a in r if a["id"] == "bypass")
    assert b["sev"] == "high" and len(b["actions"]) == 2 and b["actions"][0]["body"]["op"] == {"revoke_bypass": True}
    assert b["actions"][1]["body"]["op"] == {"op": "bypass_disabled", "value": True}
    only_setting = A.recommend(data(), mg(desktop={"bypass_opted_in": False, "bypass_accounts": 1}, settings={"bypass_disabled": False}))
    assert len(next(a for a in only_setting if a["id"] == "bypass")["actions"]) == 1


def test_credit_on_commits_counts_and_offers_the_guard():
    audit = [{"repo": "/a", "coauthor": 28, "generated": 0, "authored": 0, "hook": False}, {"repo": "/b", "coauthor": 0, "generated": 0, "authored": 0, "hook": False},
             {"repo": "/c", "coauthor": 5, "generated": 1, "authored": 0, "hook": True}]
    g = mg()["gov"]; g["audit"] = audit
    r = A.recommend(data(), mg(gov=g)); a = next(x for x in r if x["id"] == "guard-repos")
    assert a["sev"] == "high" and "2 projects" in a["title"] and "34 of your recent commits in 2 projects" in a["why"]
    assert a["actions"][0]["body"] == {"a": "gov", "op": "hook_all", "enable": True}


def test_when_every_repo_is_guarded_old_credit_is_only_information():
    g = mg()["gov"]; g["audit"] = [{"repo": "/a", "coauthor": 3, "generated": 0, "authored": 0, "hook": True}]
    a = next(x for x in A.recommend(data(), mg(gov=g)) if x["id"] == "old-credit")
    assert a["sev"] == "info" and a["actions"] == [{"goto": "ownership"}] and a["one_click"] is False


def test_attribution_overrides_and_missing_rule():
    g = mg()["gov"]; g["attribution"] = {"mode": "default", "project_overrides": [{"cwd": "/p"}]}; g["instructions"]["blocks"] = {}
    r = ids(A.recommend(data(), mg(gov=g)))
    assert "attribution" in r and "overrides" in r and "authorship-rule" in r
    g["attribution"]["project_overrides"] = [{"cwd": "/p"}, {"cwd": "/q"}]
    two = next(a for a in A.recommend(data(), mg(gov=g)) if a["id"] == "overrides"); assert two["title"].startswith("2 projects override your")
    g["attribution"]["project_overrides"] = [{"cwd": "/p"}]
    assert next(a for a in A.recommend(data(), mg(gov=g)) if a["id"] == "overrides")["title"].startswith("1 project overrides your")


def test_privacy_only_offers_the_switches_that_are_off():
    g = mg()["gov"]; g["switches"]["switches"] = [{"id": "nonessential", "on": False}, {"id": "telemetry", "on": True}]
    a = next(x for x in A.recommend(data(), mg(gov=g)) if x["id"] == "privacy")
    assert [x["body"]["id"] for x in a["actions"]] == ["nonessential"]


def test_running_things_and_memory():
    r = A.recommend(data(access={"perm": {"hooks": [1, 2, 3]}}), mg(orphans=[{"pid": 1}], scope={"memory_current": 7.4 * 2**30, "memory_high": None}))
    assert {"orphans", "hooks", "memory"} <= set(ids(r)) and next(a for a in r if a["id"] == "hooks")["actions"] == [{"goto": "permissions"}]
    assert "memory" not in ids(A.recommend(data(), mg(scope={"memory_current": 7.4 * 2**30, "memory_high": 8 * 2**30})))      # already capped


def test_limits_are_information_with_the_biggest_project_called_out():
    u = {"limit_active": None, "limit_hits": {"five_hour": {"7d": 2, "30d": 3}}, "projects": [{"fresh": 60}, {"fresh": 40}]}
    a = next(x for x in A.recommend(data(), mg(usage=u)) if x["id"] == "limit-hits")
    assert a["sev"] == "info" and "2 times" in a["title"] and "60%" in a["why"]
    act = A.recommend(data(), mg(usage={**u, "limit_active": {"type": "five_hour"}}))
    assert ids(act) == ["limit-active"]


def test_most_important_things_come_first():
    g = mg()["gov"]; g["audit"] = [{"repo": "/a", "coauthor": 9, "generated": 0, "authored": 0, "hook": False}]
    r = A.recommend(data(guard={**GUARDED, "proxied": False}), mg(gov=g, desktop={"bypass_opted_in": True, "bypass_accounts": 1}, settings={"bypass_disabled": False}, orphans=[{"pid": 1}]))
    sev = [a["sev"] for a in r]
    assert sev == sorted(sev, key={"high": 0, "medium": 1, "low": 2, "info": 3}.get) and sev[0] == "high"


def test_apply_all_never_includes_restarts_navigation_or_dismissed_items():
    g = mg()["gov"]; g["audit"] = [{"repo": "/a", "coauthor": 9, "generated": 0, "authored": 0, "hook": False}]
    r = A.recommend(data(guard={**GUARDED, "proxied": False}, access={"perm": {"hooks": [1]}}), mg(gov=g, orphans=[{"pid": 1}]))
    batch = A.one_click_batch(r)
    assert batch and all(not any("restart" in x or "goto" in x for x in a["actions"]) and a["sev"] != "info" for a in batch)
    assert "unguarded" not in ids(batch) and "hooks" not in ids(batch)
    assert "orphans" not in ids(A.one_click_batch(r, dismissed={"orphans"}))


def test_overrides_are_fixed_with_a_private_setting_per_project():
    g = mg()["gov"]; g["attribution"] = {"mode": "removed", "project_overrides": [{"cwd": "/p"}, {"cwd": "/q"}]}
    a = next(x for x in A.recommend(data(), mg(gov=g)) if x["id"] == "overrides")
    assert a["one_click"] is True and [x["body"]["cwd"] for x in a["actions"]] == ["/p", "/q"] and all(x["body"]["mode"] == "removed" for x in a["actions"])
    assert "overrides" in [x["id"] for x in A.one_click_batch([a])] or A.one_click_batch([a])[0]["id"] == "overrides"


def test_repos_that_cannot_be_guarded_are_not_offered_a_guard():
    g = mg()["gov"]; g["audit"] = [{"repo": "/a", "coauthor": 0, "generated": 0, "authored": 0, "hook": False, "hook_blocked": "uses .husky"}]
    assert "guard-repos" not in [x["id"] for x in A.recommend(data(), mg(gov=g))]


def test_bypass_card_waits_quietly_once_its_fix_is_queued():
    base = dict(desktop={"bypass_opted_in": True, "bypass_accounts": 1}, settings={"bypass_disabled": True})
    assert "bypass" in ids(A.recommend(data(), mg(**base)))
    queued = A.recommend(data(), mg(**base, pending={"clear": [], "prefs": [{"revoke_bypass": True}]}))
    assert "bypass" not in ids(queued) and "pending" in ids(queued)
    assert next(a for a in queued if a["id"] == "pending")["title"] == "1 change is waiting for a restart"
