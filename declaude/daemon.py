"""The guard daemon: proxy + policy + event bus + inspector sampler + firewall control, behind one local API."""
import asyncio, json, os, signal, sys, tempfile, threading, time
from pathlib import Path
from .policy import Policy, CONF_DIR
from .events import Bus
from .proxy import Proxy
from .server import serve
from .macos import IS_MAC
if IS_MAC:
    from . import inspector_mac as I, macos
else:
    from . import inspector as I, firewall as fw, sandbox
from . import manage as MG, govern as GV, usage as US

PROXY_PORT = 8899
UI_PORT = 8898


class Daemon:
    def __init__(self, proxy_port=PROXY_PORT, ui_port=UI_PORT, demo=False):
        self.demo = demo
        self.proxy_port, self.ui_port = proxy_port, ui_port
        # demo clicks must not change the real rules
        self.policy = Policy(Path(tempfile.mkdtemp(prefix="declaude-demo-")) / "policy.json") if demo else Policy()
        self.bus = Bus()
        self.sampler = I.Sampler()
        self.snap = None
        self.access = None
        self.fw_cache = (0, {"active": False})
        self.lock = threading.Lock()
        self.restarting = False
        self.fw_have = set()          # cgroup ids the kernel rule currently covers
        self.fw_on = False
        self.drops_base = [0, 0]       # counters survive atomic reloads
        self.fw_lock = threading.Lock()
        self._mcache = {}
        self.usage = US.Index()

    # --- background sampling
    def _loop(self):
        n = 0
        while True:
            try:
                snap = self.sampler.sample()
                with self.lock:
                    self.snap = snap
                if n % 3 == 0 or self.access is None:
                    acc = I.access_snapshot(snap)
                    with self.lock:
                        self.access = acc
            except Exception as e:  # keep sampling no matter what
                with self.lock:
                    self.err = repr(e)
            n += 1
            time.sleep(2)

    def _fw_watch(self):
        """Keep the firewall covering every Claude scope. Claude re-parents itself into its own cgroup right after
        start, so new scopes must be added fast. Polling a directory listing every 100 ms is cheap; nft only runs
        when something actually changed."""
        last_status = 0.0
        first = True
        while True:
            try:
                now = time.time()
                if now - last_status > 2.0:
                    st = fw.status(); last_status = now
                    self.fw_on = bool(st.get("active"))
                    # on daemon start, distrust whatever table is already loaded and re-apply current policy once
                    self.fw_have = set() if first else (set(st.get("covered_ids", [])) if self.fw_on else set())
                    first = False
                if self.fw_on:
                    paths = fw.claude_cgroups()
                    want = {fw.cgroup_id(p) for p in paths} - {None}
                    if want != self.fw_have and want:
                        with self.fw_lock:
                            old = fw.status()
                            if old.get("active"):
                                self.drops_base[0] += old.get("drops_packets", 0); self.drops_base[1] += old.get("drops_bytes", 0)
                            fw.install(paths, self.proxy_port, self.policy.firewall_ports())
                            self.fw_have = set(want)
                            last_status = 0.0
                            self.fw_cache = (0, {})
            except Exception as e:
                self.err = f"fw_watch: {e!r}"
            time.sleep(0.1)

    def firewall_status(self):
        if IS_MAC:
            return {"active": False, "available": False, "reason": "not available on macOS"}
        t, v = self.fw_cache
        if time.time() - t > 3:
            try:
                v = fw.status()
            except Exception as e:
                v = {"active": False, "error": str(e)}
            if v.get("active"):
                v["drops_packets"] = v.get("drops_packets", 0) + self.drops_base[0]
                v["drops_bytes"] = v.get("drops_bytes", 0) + self.drops_base[1]
                try:
                    v["drops"] = fw.recent_drops(10)
                except Exception:
                    v["drops"] = []
            self.fw_cache = (time.time(), v)
        return v

    def guard_state(self, snap):
        """Is the *running* Claude actually inside the guard? Read from the process, not from our config."""
        mains = [p for p in (snap or {}).get("procs", []) if p["role"] == "desktop main"]
        if not mains:
            return {"running": False}
        pid = mains[0]["pid"]
        if IS_MAC:
            from . import libproc
            cmd = " ".join(libproc.args(pid))
            proxied = f"--proxy-server=http://127.0.0.1:{self.proxy_port}" in cmd
            bi = libproc.bsdinfo(pid) or {}
            rec = macos.last_launch()
            same = rec.get("pid") == pid and rec.get("start") == bi.get("start")
            return {"running": True, "pid": pid, "in_scope": False, "proxied": proxied,
                    "sandboxed": bool(rec.get("sandboxed")) and same,
                    "fake_machine_id": bool(rec.get("fake_machine_id")) and same, "firewall_available": False}
        cg = I._read(f"/proc/{pid}/cgroup")
        cmd = I._read(f"/proc/{pid}/cmdline").replace("\0", " ")
        cgpath = next((l[3:] for l in cg.splitlines() if l.startswith("0::")), "")
        cid = fw.cgroup_id(cgpath.lstrip("/")) if cgpath else None
        in_scope = bool(cid and cid in (self.firewall_status().get("covered_ids") or []))
        proxied = f"--proxy-server=http://127.0.0.1:{self.proxy_port}" in cmd
        try:
            ns_other = os.readlink(f"/proc/{pid}/ns/uts") != os.readlink("/proc/self/ns/uts")
        except OSError:
            ns_other = False
        fake_id = I._read(f"/proc/{pid}/root/etc/machine-id").strip() != I._read("/etc/machine-id").strip() and bool(I._read(f"/proc/{pid}/root/etc/machine-id"))
        return {"running": True, "pid": pid, "in_scope": in_scope, "proxied": proxied, "sandboxed": ns_other, "fake_machine_id": fake_id}

    def inspect(self):
        with self.lock:
            snap, acc = self.snap, self.access
        fws = self.firewall_status()
        return {"snap": snap, "access": acc, "history": self.sampler.history[-150:], "firewall": fws,
                "guard": self.guard_state(snap), "now": time.time(), "disk_busy": I._disk["busy"]}

    # --- actions
    def firewall_action(self, action):
        if IS_MAC:
            raise ValueError("firewall is not available on macOS")
        if action == "enable":
            fw.install(proxy_port=self.proxy_port, allow_ports=self.policy.firewall_ports())
            self.fw_on = True
        elif action == "disable":
            fw.remove(); self.fw_on = False; self.fw_have = set(); self.drops_base = [0, 0]
        else:
            raise ValueError(action)
        self.fw_cache = (0, {})
        return {"ok": True, "status": self.firewall_status()}

    def set_fw_port(self, port, on):
        if IS_MAC:
            raise ValueError("firewall is not available on macOS")
        self.policy.set_port(port, on)
        if self.fw_on:
            self.fw_have = set()      # force the watcher to reload with the new allowlist
        return {"ok": True}

    # --- management layer
    def _cached(self, key, ttl, fn):
        t, v = self._mcache.get(key, (0, None))
        if time.time() - t > ttl or v is None:
            v = fn(); self._mcache[key] = (time.time(), v)
        return v

    def _running(self):
        with self.lock:
            snap = self.snap
        return any(p["role"] == "desktop main" for p in (snap or {}).get("procs", []))

    def manage_state(self):
        with self.lock:
            snap = self.snap
        running = self._running()
        cwds = sorted({p["cwd"] for p in (snap or {}).get("procs", []) if p["role"] == "claude code" and p.get("cwd")})
        return {"running": running, "sessions": self._cached("sessions", 6, lambda: MG.sessions(snap)),
                "memory": self._cached("memory", 30, MG.memory_inventory),
                "caches": self._cached(f"caches{running}", 45, lambda: MG.cache_inventory(running)),
                "desktop": MG.desktop_prefs(), "settings": MG.settings_view(), "project_rules": MG.project_rules(cwds),
                "scope": MG.scope_state() if running else None, "orphans": MG.orphans(snap),
                "pending": MG.pending(), "now": time.time(),
                "gov": self._gov(), "usage": self.usage.summary()}

    def _gov(self):
        g = GV.state(include_audit=False)
        g["audit"] = self._cached("audit", 120, GV.audit_repos)
        return g

    def manage_do(self, b):
        a = b.get("a")
        with self.lock:
            snap = self.snap
        running = self._running()
        self._mcache.clear()
        if a == "proc":
            return MG.proc_action(int(b["pid"]), b["action"], snap, b.get("nice", 10))
        if a == "scope":
            return MG.scope_control(b["action"], b.get("value"))
        if a == "orphans_term":
            done = [MG.proc_action(o["pid"], "term", snap) for o in MG.orphans(snap)]
            return {"ok": True, "ended": len(done)}
        if a == "trash_transcript":
            return MG.trash_transcript(b["path"])
        if a == "trash_old":
            cwds = [p["cwd"] for p in (snap or {}).get("procs", []) if p["role"] == "claude code" and p.get("cwd")]
            return MG.trash_old_transcripts(int(b["days"]), cwds, bool(b.get("dry_run", True)))
        if a == "memory_read":
            return {"text": MG.read_memory(b["path"])}
        if a == "memory_trash":
            return MG.trash_memory(b["path"])
        if a == "cache_clear":
            return MG.clear_cache(b["id"], running, bool(b.get("dry_run")))
        if a == "pref":
            return MG.queue_or_apply_pref(b["op"], running)
        if a == "settings":
            return MG.settings_apply(b["op"], b.get("cwd"))
        if a == "settings_undo":
            return MG.settings_undo(b.get("cwd"))
        if a == "gov":
            return self._gov_do(b)
        if a == "pending_cancel":
            MG.clear_pending(); return {"ok": True}
        raise ValueError("unknown management action")

    def _gov_do(self, b):
        op = b.get("op")
        self._mcache.pop("audit", None)
        if op == "instructions_read": return {"text": GV.read_instructions(b["path"])}
        if op == "instructions_undo": return GV.undo_instructions(b["path"])
        if op == "instructions_write": return GV.write_instructions(b["path"], b["text"])
        if op == "block": return GV.set_block(b["path"], b["name"], bool(b["enabled"]), b.get("text"))
        if op == "style_write": return GV.write_style(b["name"], b.get("description", ""), b["body"], bool(b.get("keep_coding", True)))
        if op == "style_delete": return GV.delete_style(b["file"])
        if op == "style_active": return GV.set_active_style(b.get("name"))
        if op == "attribution": return GV.set_attribution(b["mode"], b.get("commit", ""), b.get("pr", ""), b.get("cwd"))
        if op == "hook_install": return GV.install_hook(b["repo"])
        if op == "hook_remove": return GV.remove_hook(b["repo"])
        if op == "hook_all": return GV.hook_all(bool(b.get("enable", True)))
        if op == "skill_set": return GV.set_skill(b["name"], b["state"])
        if op == "plugin_set": return GV.set_plugin(b["id"], bool(b["enabled"]))
        if op == "mcp_add": return GV.mcp_add(b["spec"])
        if op == "mcp_remove": return GV.mcp_remove(b["name"], b.get("scope", "user"), b.get("cwd"))
        if op == "switch": return GV.set_switch(b["id"], bool(b["on"]))
        if op == "cleanup": return GV.set_cleanup_days(b.get("days"))
        if op == "usage_refresh":
            threading.Thread(target=self.usage.update, daemon=True).start(); return {"ok": True}
        raise ValueError("unknown governance operation")

    def restart_claude(self, confirm, env=None):
        """Quit Claude Desktop (ends its agent sessions, which can be resumed) and start it inside the guard."""
        if not confirm:
            raise ValueError("confirm required")
        with self.lock:
            snap = self.snap
        mains = [p["pid"] for p in (snap or {}).get("procs", []) if p["role"] == "desktop main"]
        sessions = [{"cwd": p["cwd"], "pid": p["pid"]} for p in (snap or {}).get("procs", []) if p["role"] == "claude code"]
        (CONF_DIR / "last-sessions.json").write_text(json.dumps({"ts": time.time(), "sessions": sessions}, indent=1))
        for pid in mains:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        for _ in range(60):  # up to 12 s for a clean exit
            if IS_MAC:
                from . import libproc
                if not any(libproc.bsdinfo(pid) for pid in mains):
                    break
            elif not any(os.path.exists(f"/proc/{pid}") for pid in mains):
                break
            time.sleep(0.2)
        if IS_MAC:
            from . import libproc
            left = [pid for pid in mains if libproc.bsdinfo(pid)]
        else:
            left = [pid for pid in mains if os.path.exists(f"/proc/{pid}")]
        if left:
            return {"ok": False, "error": f"Claude did not exit cleanly (pids {left}); not forcing it"}
        applied = MG.apply_pending()          # cache clears + Desktop preference edits queued while Claude was open
        sb = self.policy.snapshot()["sandbox"]
        hide = [d for d, on in sb["hide"].items() if on]
        if IS_MAC:
            # Proxy only by default: sandbox-exec breaks Chromium's own sandbox (Claude renders blank).
            macos.launch(self.proxy_port, hide, sandbox=False, env_extra=env)
        else:
            sandbox.launch_guarded(self.proxy_port, True, hide, "guarded-host" if sb["hostname"] else None, sb["machine_id"], env_extra=env)
        return {"ok": True, "ended_sessions": sessions, "applied": applied}

    # --- run
    def run(self):
        if self.demo:
            from . import demo
            self.bus.ring.extend(demo.events())
            ext = {"inspect": demo.inspect, "firewall": lambda a: {"ok": True}, "restart": lambda c, e=None: {"ok": True}, "fwport": lambda p, o: {"ok": True},
                   "manage": demo.manage_state, "manage_do": demo.manage_do}
            serve(self.policy, self.bus, lambda: {}, ext, port=self.ui_port)
            print(f"declaude DEMO daemon (fictional data): api http://127.0.0.1:{self.ui_port}", flush=True)
            import time as _t
            while True: _t.sleep(3600)
        threading.Thread(target=self._loop, daemon=True).start()
        if not IS_MAC:
            threading.Thread(target=self._fw_watch, daemon=True).start()
        US.start_background(self.usage)
        ext = {"inspect": self.inspect, "firewall": self.firewall_action, "restart": self.restart_claude, "fwport": self.set_fw_port,
               "manage": self.manage_state, "manage_do": self.manage_do}
        stats = lambda: {"conns": len(self.bus.history())}
        serve(self.policy, self.bus, stats, ext, port=self.ui_port)
        proxy = Proxy(self.policy, self.bus, port=self.proxy_port)

        async def main():
            s = await proxy.start()
            async with s:
                await s.serve_forever()

        print(f"declaude daemon: proxy 127.0.0.1:{self.proxy_port} api http://127.0.0.1:{self.ui_port}", flush=True)
        try:
            asyncio.run(main())
        except KeyboardInterrupt:
            pass
