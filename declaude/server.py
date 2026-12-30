"""Dashboard HTTP API + static UI. Localhost only."""
import json, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path



def make_handler(policy, bus, stats, ext):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _json(self, obj, code=200):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers(); self.wfile.write(b)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def _local_only(self):
            # DNS-rebinding guard: only accept our own Host header
            host = (self.headers.get("Host") or "").split(":")[0]
            if host not in ("127.0.0.1", "localhost"):
                self.send_error(403); return False
            return True

        def do_GET(self):
            if not self._local_only(): return
            if self.path in ("/", "/index.html"):
                b = b"DeClaude daemon API. Open the DeClaude app.\n"
                self.send_response(200); self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            elif self.path == "/api/state":
                self._json({"policy": policy.snapshot(), "events": bus.history()[-500:], "stats": stats()})
            elif self.path == "/api/manage":
                self._json(ext["manage"]())
            elif self.path == "/api/inspect":
                self._json(ext["inspect"]())
            elif self.path == "/api/stream":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache"); self.end_headers()
                q = bus.subscribe()
                try:
                    while True:
                        try:
                            ev = q.get(timeout=15)
                            self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode())
                        except Exception:
                            self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                except Exception:
                    pass
                finally:
                    bus.unsubscribe(q)
            else:
                self.send_error(404)

        def do_POST(self):
            if not self._local_only(): return
            # require a custom header so a random web page can't POST rules via the browser
            if self.headers.get("X-Guard") != "1":
                self.send_error(403); return
            try:
                b = self._body()
                if self.path == "/api/group":
                    self._json(policy.set_group(b["id"], b["action"]))
                elif self.path == "/api/custom":
                    policy.set_custom(b["pattern"], b["action"]); self._json({"ok": True})
                elif self.path == "/api/sandbox":
                    policy.set_sandbox(b["key"], b["value"], b.get("dir")); self._json({"ok": True})
                elif self.path == "/api/firewall":
                    self._json(ext["firewall"](b["action"]))
                elif self.path == "/api/manage":
                    self._json(ext["manage_do"](b))
                elif self.path == "/api/fwport":
                    self._json(ext["fwport"](b["port"], bool(b["on"])))
                elif self.path == "/api/restart":
                    self._json(ext["restart"](bool(b.get("confirm")), b.get("env")))
                elif self.path == "/api/default":
                    policy.set_default(b["action"]); self._json({"ok": True})
                else:
                    self.send_error(404)
            except Exception as e:
                self._json({"error": str(e)}, 400)

    return H


def serve(policy, bus, stats, ext=None, host="127.0.0.1", port=8898):
    srv = ThreadingHTTPServer((host, port), make_handler(policy, bus, stats, ext or {}))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
