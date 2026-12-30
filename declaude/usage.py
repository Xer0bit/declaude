"""Usage and limits, from what Claude Code actually writes to disk.

Two honest sources, and one honest gap:
  * every assistant message in a transcript carries its token counts (deduplicated here by message id, because a
    streamed message repeats its usage on several lines);
  * when Claude hits a plan limit it records the event with the window (five_hour / seven_day), the reset time and the
    overage status;
  * the *current* percent-used is server-side and is not stored locally, so it is never invented here.

Transcripts are append-only, so each file is read once and then only from the byte offset where it last ended."""
import json, os, re, sqlite3, threading, time
from datetime import datetime
from pathlib import Path
from . import manage as M
from .policy import CONF_DIR

SCHEMA = """
CREATE TABLE IF NOT EXISTS msgs(id TEXT PRIMARY KEY, ts REAL, model TEXT, proj TEXT, cwd TEXT, inp INT, out INT, cc INT, cr INT, think INT);
CREATE INDEX IF NOT EXISTS msgs_ts ON msgs(ts);
CREATE TABLE IF NOT EXISTS limits(k TEXT PRIMARY KEY, ts REAL, wtype TEXT, status TEXT, resets REAL, overage TEXT, using_overage INT);
CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, off INT, mtime REAL);
"""


def _ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def pretty_tier(raw):
    if not raw:
        return None
    m = re.fullmatch(r"(?:default_)?claude_(max|pro|team|enterprise)(?:_(\d+)x)?", raw)
    if not m:
        return raw
    return "Claude " + m.group(1).capitalize() + (f" {m.group(2)}x" if m.group(2) else "")


class Index:
    def __init__(self, path=None):
        self.path = Path(path or (CONF_DIR / "usage.db"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.progress = {"indexing": False, "done": 0, "total": 0, "last": None}
        self.lock = threading.Lock()
        with self._c() as c:
            c.executescript(SCHEMA)

    def _c(self):
        c = sqlite3.connect(self.path, timeout=60)
        c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA synchronous=NORMAL")
        return c

    # ------------------------------------------------------------------ indexing
    def _transcripts(self, days):
        root = M.claude_home() / "projects"
        cutoff = time.time() - days * 86400
        out = []
        for dp, dn, fn in os.walk(root):
            if dp[len(str(root)):].count(os.sep) > 3:
                dn[:] = []
                continue
            for f in fn:
                if f.endswith(".jsonl"):
                    p = os.path.join(dp, f)
                    try:
                        if os.path.getmtime(p) >= cutoff:
                            out.append(p)
                    except OSError:
                        pass
        return out

    def update(self, days=35):
        """Read whatever is new in recent transcripts. Safe to call often; a second caller waits instead of duplicating work."""
        with self.lock:
            files = self._transcripts(days)
            self.progress.update(indexing=True, done=0, total=len(files))
            root = str(M.claude_home() / "projects")
            with self._c() as c:
                state = {p: (o, m) for p, o, m in c.execute("SELECT path, off, mtime FROM files")}
                for i, p in enumerate(files):
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    off = state.get(p, (0, 0))[0]
                    if st.st_size < off:
                        off = 0                                   # file was rewritten: start over
                    if st.st_size == off:
                        self.progress["done"] = i + 1
                        continue
                    proj = os.path.relpath(p, root).split(os.sep)[0]
                    consumed = self._read(c, p, off, proj)
                    c.execute("INSERT OR REPLACE INTO files VALUES(?,?,?)", (p, off + consumed, st.st_mtime))
                    self.progress["done"] = i + 1
                    if i % 20 == 0:
                        c.commit()
                c.commit()
                c.execute("DELETE FROM msgs WHERE ts < ?", (time.time() - (days + 5) * 86400,))
                c.execute("DELETE FROM limits WHERE ts < ?", (time.time() - 120 * 86400,))
                c.commit()
            self.progress.update(indexing=False, last=time.time())

    def _read(self, c, path, off, proj):
        with open(path, "rb") as f:
            f.seek(off)
            data = f.read()
        end = data.rfind(b"\n")
        if end < 0:
            return 0                                              # no complete line yet: wait for the writer
        for line in data[:end + 1].splitlines():
            has_u, has_r = b'"usage"' in line, b"rate_limit_info" in line or b'"quotaLimits"' in line
            if not (has_u or has_r):
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            ts = _ts(d.get("timestamp", ""))
            if ts is None:
                continue
            msg = d.get("message") or {}
            u = msg.get("usage")
            if d.get("type") == "assistant" and isinstance(u, dict) and msg.get("id"):
                think = (u.get("output_tokens_details") or {}).get("thinking_tokens") or 0
                c.execute("INSERT INTO msgs VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                          "out=max(out, excluded.out), think=max(think, excluded.think)",
                          (msg["id"], ts, msg.get("model") or "?", proj, d.get("cwd"), u.get("input_tokens") or 0, u.get("output_tokens") or 0,
                           u.get("cache_creation_input_tokens") or 0, u.get("cache_read_input_tokens") or 0, think))
            rl = (d.get("apiErrorParams") or {}).get("rate_limit_info") or d.get("quotaLimits")
            if isinstance(rl, dict) and rl.get("rateLimitType"):
                key = d.get("requestId") or f"{ts}-{rl.get('rateLimitType')}"
                c.execute("INSERT OR IGNORE INTO limits VALUES(?,?,?,?,?,?,?)",
                          (key, ts, rl.get("rateLimitType"), rl.get("status"), rl.get("resetsAt"), rl.get("overageStatus"), 1 if rl.get("isUsingOverage") else 0))
        return end + 1

    # ------------------------------------------------------------------ queries
    def summary(self, now=None, tz_offset=None):
        now = now or time.time()
        off = time.localtime(now).tm_gmtoff if tz_offset is None else tz_offset
        with self._c() as c:
            def win(sec):
                r = c.execute("SELECT COUNT(*), COALESCE(SUM(inp),0), COALESCE(SUM(out),0), COALESCE(SUM(cc),0), COALESCE(SUM(cr),0), COALESCE(SUM(think),0) FROM msgs WHERE ts >= ?", (now - sec,)).fetchone()
                return {"messages": r[0], "input": r[1], "output": r[2], "cache_write": r[3], "cache_read": r[4], "thinking": r[5],
                        "fresh": r[1] + r[2] + r[3]}
            windows = {"5h": win(5 * 3600), "24h": win(86400), "7d": win(7 * 86400), "30d": win(30 * 86400)}
            models = [{"model": m, "messages": n, "output": o, "fresh": f} for m, n, o, f in
                      c.execute("SELECT model, COUNT(*), SUM(out), SUM(inp+out+cc) FROM msgs WHERE ts >= ? GROUP BY model ORDER BY 4 DESC LIMIT 8", (now - 30 * 86400,))]
            projects = [{"proj": p, "cwd": w, "messages": n, "output": o, "fresh": f} for p, w, n, o, f in
                        c.execute("SELECT proj, MAX(cwd), COUNT(*), SUM(out), SUM(inp+out+cc) FROM msgs WHERE ts >= ? GROUP BY proj ORDER BY 5 DESC LIMIT 8", (now - 7 * 86400,))]
            daily = {}
            for ts, f, o in c.execute("SELECT ts, inp+out+cc, out FROM msgs WHERE ts >= ?", (now - 30 * 86400,)):
                day = time.strftime("%Y-%m-%d", time.gmtime(ts + off))
                d = daily.setdefault(day, {"day": day, "fresh": 0, "output": 0, "messages": 0}); d["fresh"] += f; d["output"] += o; d["messages"] += 1
            series = []
            for i in range(29, -1, -1):
                day = time.strftime("%Y-%m-%d", time.gmtime(now + off - i * 86400))
                series.append(daily.get(day, {"day": day, "fresh": 0, "output": 0, "messages": 0}))
            # A limit episode is one (window, reset time): the several refused retries inside it are one hit, not many.
            ev = [{"type": w, "resets": r, "first": t0, "last": t1, "attempts": n, "overage": o, "status": "rejected"} for w, r, t0, t1, n, o in
                  c.execute("SELECT wtype, resets, MIN(ts), MAX(ts), COUNT(*), MAX(overage) FROM limits WHERE status='rejected' AND resets IS NOT NULL "
                            "GROUP BY wtype, resets ORDER BY MIN(ts) DESC LIMIT 25")]
            hits = {}
            for e in ev:
                if e["first"] >= now - 30 * 86400:
                    h = hits.setdefault(e["type"], {"7d": 0, "30d": 0}); h["30d"] += 1; h["7d"] += 1 if e["first"] >= now - 7 * 86400 else 0
            active = next((e for e in ev if e["resets"] > now), None)
            per_day_hits = {}
            for e in ev:
                if e["first"] >= now - 30 * 86400:
                    day = time.strftime("%Y-%m-%d", time.gmtime(e["first"] + off)); per_day_hits[day] = per_day_hits.get(day, 0) + 1
            for s_ in series:
                s_["limit_hits"] = per_day_hits.get(s_["day"], 0)
            busiest = c.execute("SELECT strftime('%H', ts + ?, 'unixepoch') h, SUM(inp+out+cc) FROM msgs WHERE ts >= ? GROUP BY h ORDER BY 2 DESC LIMIT 1", (off, now - 30 * 86400)).fetchone()
        return {"windows": windows, "models": models, "projects": projects, "daily": series, "limit_events": ev, "limit_hits": hits, "limit_active": active,
                "busiest_hour": int(busiest[0]) if busiest else None, "progress": dict(self.progress), "now": now,
                "plan": plan(), "scope_note": "Claude Code and the Code tab of Claude Desktop on this machine. Not claude.ai chat, other devices or other accounts."}


LIMIT_NAMES = {"five_hour": "5-hour limit", "seven_day": "Weekly limit", "seven_day_opus": "Weekly Opus limit", "seven_day_sonnet": "Weekly Sonnet limit",
               "seven_day_overage_included": "Weekly limit (overage included)"}


def pretty_limit(t):
    return LIMIT_NAMES.get(t) or (t or "limit").replace("_", " ")


def plan():
    a = (M._json(M.claude_json()).get("oauthAccount") or {})
    return {"tier": pretty_tier(a.get("organizationRateLimitTier") or a.get("userRateLimitTier")), "raw_tier": a.get("organizationRateLimitTier"),
            "extra_usage": a.get("hasExtraUsageEnabled"), "since": (a.get("subscriptionCreatedAt") or "")[:10] or None}


def start_background(idx, every=90):
    def loop():
        while True:
            try:
                idx.update()
            except Exception:
                pass
            time.sleep(every)
    threading.Thread(target=loop, daemon=True).start()
