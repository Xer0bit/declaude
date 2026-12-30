"""Map a local TCP port to the process that owns the socket on macOS (libproc, same uid, no root)."""
import os, time
from . import libproc

_cache = {}


def _find(client_port):
    for pid in libproc.list_pids():
        try:
            fds = libproc.fds(pid)
        except OSError:
            continue
        for f in fds:
            if f["kind"] == "socket" and f.get("lport") == client_port and f.get("family") in (2, 30):
                return pid
    return None


def owner(client_port):
    """Return (pid, short process description) for the socket whose local port is client_port."""
    now = time.time()
    hit = _cache.get(client_port)
    if hit and now - hit[0] < 30:
        return hit[1]
    pid = _find(client_port)
    res = (pid, describe(pid)) if pid else (None, "unknown")
    _cache[client_port] = (now, res)
    if len(_cache) > 2000:
        _cache.clear()
    return res


def describe(pid):
    exe = libproc.exe(pid)
    if not exe:
        return f"pid {pid}"
    base = os.path.basename(exe)
    args = libproc.args(pid)
    kind = ""
    for a in args:
        if a.startswith("--type="):
            kind = a.split("=", 1)[1]
        if a.startswith("--utility-sub-type="):
            kind += ":" + a.rsplit(".", 1)[-1]
    if kind:
        return f"{base}/{kind}"
    rest = " ".join(args[1:4])
    return f"{base} {rest}"[:60] if rest else base
