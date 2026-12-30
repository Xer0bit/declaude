"""Forward proxy (CONNECT + plain HTTP). It never decrypts TLS: it sees the host a client
asks for, decides allow/block, and counts bytes. Path-level blocking is impossible by design."""
import asyncio, re
from urllib.parse import urlsplit
from . import procmap

IDLE = 600


async def _pipe(r, w, counter, idx):
    try:
        while True:
            data = await asyncio.wait_for(r.read(65536), IDLE)
            if not data:
                break
            counter[idx] += len(data)
            w.write(data)
            await w.drain()
    except Exception:
        pass
    finally:
        try:
            w.close()
        except Exception:
            pass


class Proxy:
    def __init__(self, policy, bus, host="127.0.0.1", port=8899):
        self.policy, self.bus, self.host, self.port = policy, bus, host, port

    async def start(self):
        return await asyncio.start_server(self.handle, self.host, self.port)

    async def handle(self, cr, cw):
        peer = cw.get_extra_info("peername") or ("", 0)
        try:
            head = await asyncio.wait_for(cr.readuntil(b"\r\n\r\n"), 15)
        except Exception:
            cw.close(); return
        line = head.split(b"\r\n", 1)[0].decode("latin1")
        try:
            method, target, _ver = line.split(" ", 2)
        except ValueError:
            cw.close(); return

        if method.upper() == "CONNECT":
            host, _, port = target.rpartition(":")
            port = int(port or 443); kind = "tls"
        else:
            u = urlsplit(target)
            host, port, kind = u.hostname or "", u.port or 80, "http"
        host = host.strip("[]")
        loop = asyncio.get_running_loop()
        pid, who = await loop.run_in_executor(None, procmap.owner, peer[1])
        action, rule = self.policy.decide(host)
        ev = self.bus.emit(host=host, port=port, kind=kind, action=action, rule=rule,
                           pid=pid, proc=who, up=0, down=0, state="blocked" if action == "block" else "open")
        if action == "block":
            cw.write(b"HTTP/1.1 403 Blocked by declaude\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            try: await cw.drain()
            except Exception: pass
            cw.close(); return
        try:
            rr, rw = await asyncio.wait_for(asyncio.open_connection(host, port), 20)
        except Exception as e:
            self.bus.update(ev["id"], state=f"upstream-fail", error=str(e)[:80])
            cw.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            cw.close(); return
        counter = [0, 0]
        if kind == "tls":
            cw.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await cw.drain()
        else:
            # rewrite absolute-URI request line to origin form, force close
            path = urlsplit(target)
            origin = (path.path or "/") + (("?" + path.query) if path.query else "")
            head = re.sub(rb"^[^\r\n]*", f"{method} {origin} HTTP/1.1".encode(), head, count=1)
            head = re.sub(rb"(?im)^proxy-connection:.*\r\n", b"", head)
            rw.write(head)
            counter[0] += len(head)
        await asyncio.gather(_pipe(cr, rw, counter, 0), _pipe(rr, cw, counter, 1))
        self.bus.update(ev["id"], up=counter[0], down=counter[1], state="closed")
