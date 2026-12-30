"""Map a local TCP port to the process that owns the socket (no root needed for own uid)."""
import os, sys, time

_cache = {}


def _inode_for_port(port):
    # connections from clients to our proxy: the client's *local* port is our peer's remote port
    for fn in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(fn) as f:
                next(f)
                for line in f:
                    p = line.split()
                    lport = int(p[1].rsplit(":", 1)[1], 16)
                    if lport == port:
                        return p[9]
        except OSError:
            pass
    return None


def owner(client_port):
    """Return (pid, short process description) for the socket bound to client_port."""
    now = time.time()
    hit = _cache.get(client_port)
    if hit and now - hit[0] < 30:
        return hit[1]
    inode = _inode_for_port(client_port)
    res = (None, "unknown")
    if inode and inode != "0":
        needle = f"socket:[{inode}]"
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            fd_dir = f"/proc/{pid}/fd"
            try:
                for fd in os.listdir(fd_dir):
                    try:
                        if os.readlink(f"{fd_dir}/{fd}") == needle:
                            res = (int(pid), describe(int(pid)))
                            raise StopIteration
                    except OSError:
                        continue
            except StopIteration:
                break
            except OSError:
                continue
    _cache[client_port] = (now, res)
    if len(_cache) > 2000:
        _cache.clear()
    return res


def describe(pid):
    try:
        cmd = open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")
        exe = os.path.basename(os.readlink(f"/proc/{pid}/exe"))
        args = " ".join(a.decode(errors="replace") for a in cmd[1:4])
        kind = ""
        for a in cmd:
            if a.startswith(b"--type="):
                kind = a.decode().split("=", 1)[1]
            if a.startswith(b"--utility-sub-type="):
                kind += ":" + a.decode().rsplit(".", 1)[-1]
        return f"{exe}{'/' + kind if kind else ''}" if kind else f"{exe} {args}"[:60]
    except OSError:
        return f"pid {pid}"


if sys.platform == "darwin":
    from .procmap_mac import owner, describe  # noqa: F811
