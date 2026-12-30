"""Plain-English advice: turn what DeClaude already knows into a short list of things worth doing.

Pure functions, no GUI and no I/O, so every rule is unit-tested. Each item says what is wrong in one sentence, why it
matters in one more, and what pressing the button will do. An action is one of:
    {"post": "/api/manage", "body": {...}}   change something through the daemon
    {"restart": True}                       restart Claude inside DeClaude (always confirmed first)
    {"goto": "<page id>"}                   open the page where a human has to decide
"""

SEV_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}


def guard_checks(g, fw):
    """The four things that make Claude 'guarded'. Returns ([(text, ok)], how_many_ok)."""
    checks = [("Traffic routed through DeClaude's proxy", bool(g.get("proxied"))),
              ("Direct internet access blocked by the firewall", bool(fw.get("active") and g.get("in_scope"))),
              ("Machine ID and hostname replaced", bool(g.get("sandboxed") and g.get("fake_machine_id"))),
              ("Running in its own tracked process group", bool(g.get("in_scope")))]
    return checks, sum(1 for _, ok in checks if ok)


def _gov(gv, ops):
    return [{"post": "/api/manage", "body": {"a": "gov", "op": op, **kw}} for op, kw in ops]


def recommend(data, mg, state=None):
    """data = /api/inspect, mg = /api/manage, state = /api/state (unused for now). Any of them may be None."""
    out = []
    data, mg = data or {}, mg or {}
    g, fw = data.get("guard") or {}, data.get("firewall") or {}
    snap = data.get("snap") or {}
    gv, ds, st = mg.get("gov") or {}, mg.get("desktop") or {}, mg.get("settings") or {}

    def add(id_, sev, title, why, label, actions, one_click=True, group="protect"):
        out.append({"id": id_, "sev": sev, "title": title, "why": why, "label": label, "actions": actions, "one_click": one_click, "group": group})

    # ---- is Claude guarded at all
    if g.get("running"):
        _, n = guard_checks(g, fw)
        if n < 4:
            add("unguarded", "high" if n == 0 else "medium", "Claude isn't fully protected yet",
                "It was started outside DeClaude, so it can reach the internet directly and see your real machine ID. Restarting it inside DeClaude fixes that.",
                "Restart protected", [{"restart": True}], one_click=False)
        main = next((p for p in snap.get("procs", []) if p.get("role") == "desktop main"), None)
        if main and main.get("stale_binary"):
            add("stale", "medium", "Claude was updated but is still running the old version",
                "The program on disk changed while it was running, so you are not getting the update's fixes yet.", "Restart", [{"restart": True}], one_click=False)
    pend = mg.get("pending") or {}
    if pend.get("prefs") or pend.get("clear"):
        n = len(pend.get("prefs", [])) + len(pend.get("clear", []))
        add("pending", "medium", f"{n} change{'s are' if n != 1 else ' is'} waiting for a restart",
            "Claude Desktop only accepts some changes while it is closed, so they are queued.", "Restart now", [{"restart": True}], one_click=False)

    # ---- permissions
    if ds.get("bypass_opted_in") or (ds and not st.get("bypass_disabled") and ds.get("bypass_accounts")):
        acts = []
        queued = any(isinstance(x, dict) and x.get("revoke_bypass") for x in (mg.get("pending") or {}).get("prefs", []))     # already waiting for a restart
        if ds.get("bypass_opted_in") and not queued:
            acts.append({"post": "/api/manage", "body": {"a": "pref", "op": {"revoke_bypass": True}}})
        if not st.get("bypass_disabled"):
            acts.append({"post": "/api/manage", "body": {"a": "settings", "op": {"op": "bypass_disabled", "value": True}}})
        if acts:
            add("bypass", "high", "Agents are allowed to skip approval prompts",
                "Your account has \"bypass permissions\" switched on, so an agent can run commands and change files without asking you first.",
                "Turn it off", acts, group="control")

    # ---- authorship
    attr = gv.get("attribution") or {}
    if attr and attr.get("mode") != "removed":
        add("attribution", "medium", "Claude is set to credit itself on your commits",
            "By default Claude Code adds \"Co-Authored-By: Claude\" to commits and a credit line to pull requests.", "Remove the credit",
            _gov(gv, [("attribution", {"mode": "removed"})]), group="own")
    audit = gv.get("audit") or []
    unguarded = [r for r in audit if not r.get("hook") and not r.get("hook_blocked")]
    credited = sum(r.get("coauthor", 0) + r.get("generated", 0) + r.get("authored", 0) for r in audit)
    repos_with = sum(1 for r in audit if r.get("coauthor", 0) + r.get("generated", 0) + r.get("authored", 0))
    if unguarded:
        extra = f" It already appears on {credited} of your recent commits in {repos_with} project{'s' if repos_with != 1 else ''}." if credited else ""
        add("guard-repos", "high" if credited else "low", f"Stop Claude's name appearing on commits in {len(unguarded)} project{'s' if len(unguarded) != 1 else ''}",
            "A small hook removes Claude's credit line from every new commit and still runs your own hooks." + extra, "Guard my projects",
            _gov(gv, [("hook_all", {"enable": True})]), group="own")
    elif credited:
        add("old-credit", "info", f"{credited} older commits still carry Claude's name",
            "They are already in your history. Removing them rewrites history, so DeClaude only shows you the command.", "Show me", [{"goto": "ownership"}], one_click=False, group="own")
    over = attr.get("project_overrides") or []
    if over:
        n = len(over)
        add("overrides", "medium", f"{n} project{'s override' if n != 1 else ' overrides'} your credit setting",
            "A project's own settings file can switch Claude's credit line back on, even after you turned it off everywhere else. "
            "DeClaude can override it with a private setting that is not committed to the project.", "Turn it off there",
            [{"post": "/api/manage", "body": {"a": "gov", "op": "attribution", "mode": "removed", "cwd": o["cwd"]}} for o in over], group="own")
    blocks = (gv.get("instructions") or {}).get("blocks") or {}
    if gv and not blocks.get("authorship"):
        add("authorship-rule", "low", "Tell Claude your work is yours",
            "Adds a rule to your global instructions so it never credits itself or claims your code, in every project.", "Add the rule",
            _gov(gv, [("block", {"path": (gv.get("instructions") or {}).get("global_path"), "name": "authorship", "enabled": True})]), group="control")

    # ---- privacy
    sw = {s["id"]: s for s in (gv.get("switches") or {}).get("switches", [])}
    off = [i for i in ("nonessential", "telemetry") if i in sw and not sw[i]["on"]]
    if off:
        add("privacy", "medium", "Claude Code is allowed to send usage data",
            "Telemetry, error reports and update checks are on by default. Two switches stop them without affecting how Claude works.", "Stop it",
            _gov(gv, [("switch", {"id": i, "on": True}) for i in off]), group="protect")

    # ---- things running
    orph = mg.get("orphans") or []
    if orph:
        add("orphans", "low", f"{len(orph)} leftover tool server{'s are' if len(orph) != 1 else ' is'} still running",
            "Their session ended, so nothing is using them, but they still take memory.", "End them", [{"post": "/api/manage", "body": {"a": "orphans_term"}}], group="activity")
    hooks = ((data.get("access") or {}).get("perm") or {}).get("hooks") or []
    if hooks and not st.get("hooks_disabled"):
        add("hooks", "info", f"{len(hooks)} command{'s run' if len(hooks) != 1 else ' runs'} automatically around Claude's actions",
            "Hooks run shell commands with your permissions every time Claude uses a tool. Worth knowing what they do.", "Review", [{"goto": "permissions"}], one_click=False, group="control")
    sc = mg.get("scope") or {}
    if sc.get("memory_current", 0) > 6 * 2**30 and not sc.get("memory_high"):
        gb = sc["memory_current"] / 2**30
        add("memory", "low", f"Claude is holding {gb:.1f} GB of memory",
            "A memory ceiling makes it give memory back when it grows past the limit. It slows Claude down a little instead of stopping it.", "Cap at 8 GB",
            [{"post": "/api/manage", "body": {"a": "scope", "action": "memory_high", "value": 8 * 2**30}}], group="activity")

    # ---- limits and usage
    us = mg.get("usage") or {}
    act = us.get("limit_active")
    if act:
        add("limit-active", "info", "You've reached a plan limit right now", "Claude will start working again when the limit resets.", "See details", [{"goto": "usage"}], one_click=False, group="activity")
    else:
        hits = sum(v.get("7d", 0) for v in (us.get("limit_hits") or {}).values())
        if hits:
            top = (us.get("projects") or [None])[0]
            tot = sum(p["fresh"] for p in us.get("projects", [])) or 1
            extra = f" One project took {top['fresh'] / tot * 100:.0f}% of your week." if top and top["fresh"] / tot > 0.4 else ""
            add("limit-hits", "info", f"You hit a plan limit {hits} time{'s' if hits != 1 else ''} this week", "See where the usage went." + extra, "Open usage", [{"goto": "usage"}], one_click=False, group="activity")

    out.sort(key=lambda a: SEV_ORDER[a["sev"]])
    return out


def one_click_batch(items, dismissed=()):
    """Items 'Apply recommended' would run: real changes, no restart, no human decision, not dismissed."""
    return [a for a in items if a["one_click"] and a["sev"] != "info" and a["id"] not in dismissed and not any("restart" in x or "goto" in x for x in a["actions"])]
