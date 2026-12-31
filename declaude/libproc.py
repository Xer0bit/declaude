"""libproc bindings (ctypes, stdlib only) for macOS process inspection. No root, same-uid processes."""
import ctypes, ctypes.util, os, socket, struct, sys
from ctypes import c_int, c_int32, c_uint32, c_void_p, POINTER, byref

MAXPATHLEN = 1024
PROC_PIDLISTFDS = 1
PROC_PIDTBSDINFO = 3
PROC_PIDTASKINFO = 4
PROC_PIDVNODEPATHINFO = 9
PROC_PIDFDVNODEPATHINFO = 2
PROC_PIDFDSOCKETINFO = 3
PROX_FDTYPE_VNODE = 1
PROX_FDTYPE_SOCKET = 2
RUSAGE_INFO_V2 = 2
CTL_KERN = 1
KERN_PROCARGS2 = 49

# offsets from <sys/proc_info.h> on macOS 14/15 (verified against the SDK headers)
_BSDINFO_SIZE, _BSDINFO_PPID, _BSDINFO_COMM, _BSDINFO_START = 136, 16, 48, 120
_TASKINFO_SIZE, _TASKINFO_THREADS = 96, 84
_VNODEPATH_SIZE, _VNODEPATH_CWD = 2352, 152
_FDINFO_SIZE = 8
_VNODEFD_SIZE, _VNODEFD_PATH = 1200, 176
_SOCKFD_SIZE, _SOCK_FAMILY, _SOCK_FPORT, _SOCK_LPORT = 792, 184, 264, 268
_RUSAGE_SIZE = 160

if sys.platform == "darwin":
    _lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    _lib.proc_listallpids.argtypes = [c_void_p, c_int]
    _lib.proc_listallpids.restype = c_int
    _lib.proc_pidinfo.argtypes = [c_int, c_int, ctypes.c_uint64, c_void_p, c_int]
    _lib.proc_pidinfo.restype = c_int
    _lib.proc_pidfdinfo.argtypes = [c_int, c_int, c_int, c_void_p, c_int]
    _lib.proc_pidfdinfo.restype = c_int
    _lib.proc_pidpath.argtypes = [c_int, c_void_p, c_uint32]
    _lib.proc_pidpath.restype = c_int
    _lib.proc_pid_rusage.argtypes = [c_int, c_int, c_void_p]
    _lib.proc_pid_rusage.restype = c_int

    _libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    _libc.sysctl.argtypes = [POINTER(c_int), ctypes.c_uint, c_void_p, POINTER(ctypes.c_size_t), c_void_p, ctypes.c_size_t]
    _libc.sysctl.restype = c_int
    _tb = (c_uint32 * 2)()
    _libc.mach_timebase_info(_tb)
    _TICK_NS = _tb[0] / _tb[1]       # rusage CPU times are Mach ticks: 1 ns on Intel, 125/3 ns on Apple Silicon
else:
    _lib = None
    _libc = None


def list_pids():
    n = _lib.proc_listallpids(None, 0)
    if n <= 0:
        return []
    buf = (c_int * (n + 64))()
    n = _lib.proc_listallpids(buf, ctypes.sizeof(buf))
    return [p for p in buf[:max(n, 0)] if p > 0]


def _pidinfo(pid, flavor, size):
    buf = ctypes.create_string_buffer(size)
    r = _lib.proc_pidinfo(pid, flavor, 0, buf, size)
    return buf.raw if r == size else None


def bsdinfo(pid):
    raw = _pidinfo(pid, PROC_PIDTBSDINFO, _BSDINFO_SIZE)
    if raw is None:
        return None
    ppid = struct.unpack_from("<I", raw, _BSDINFO_PPID)[0]
    state = struct.unpack_from("<I", raw, 4)[0]
    comm = raw[_BSDINFO_COMM:_BSDINFO_COMM + 16].split(b"\0", 1)[0].decode("utf-8", "replace")
    start = struct.unpack_from("<Q", raw, _BSDINFO_START)[0]
    return {"ppid": ppid, "state": state, "comm": comm, "start": start}


def exe(pid):
    buf = ctypes.create_string_buffer(MAXPATHLEN)
    n = _lib.proc_pidpath(pid, buf, MAXPATHLEN)
    if n <= 0:
        return ""
    return buf.value.decode("utf-8", "replace")


def _param2(pid):
    """KERN_PROCARGS2 blob: argc, exec path, NUL padding, argv..., env..."""
    mib = (c_int * 3)(CTL_KERN, KERN_PROCARGS2, pid)
    size = ctypes.c_size_t(0)
    if _libc.sysctl(mib, 3, None, byref(size), None, 0) != 0 or size.value < 4:
        return None
    buf = ctypes.create_string_buffer(size.value)
    size = ctypes.c_size_t(len(buf))
    if _libc.sysctl(mib, 3, buf, byref(size), None, 0) != 0:
        return None
    return buf.raw[:size.value]


def args(pid):
    blob = _param2(pid)
    if not blob:
        return []
    argc = struct.unpack_from("<i", blob, 0)[0]
    if argc <= 0:
        return []
    i = blob.find(b"\0", 4)          # end of exec path
    if i < 0:
        return []
    i += 1
    while i < len(blob) and blob[i] == 0:
        i += 1
    out = []
    for _ in range(argc):
        j = blob.find(b"\0", i)
        if j < 0:
            break
        out.append(blob[i:j].decode("utf-8", "replace"))
        i = j + 1
    return out


def cwd(pid):
    raw = _pidinfo(pid, PROC_PIDVNODEPATHINFO, _VNODEPATH_SIZE)
    if raw is None:
        return None
    p = raw[_VNODEPATH_CWD:_VNODEPATH_CWD + MAXPATHLEN].split(b"\0", 1)[0].decode("utf-8", "replace")
    return p or None


def rusage(pid):
    buf = ctypes.create_string_buffer(_RUSAGE_SIZE)
    if _lib.proc_pid_rusage(pid, RUSAGE_INFO_V2, buf) != 0:
        return None
    user, system, fp = struct.unpack_from("<QQ40xQ", buf.raw, 16)  # user@16, system@24, phys_footprint@72
    return int((user + system) * _TICK_NS), fp


def threads(pid):
    raw = _pidinfo(pid, PROC_PIDTASKINFO, _TASKINFO_SIZE)
    if raw is None:
        return 0
    return struct.unpack_from("<i", raw, _TASKINFO_THREADS)[0]


def fds(pid):
    """Open fds: [{"fd", "kind": "vnode"|"socket"|"other", "path", "family", "lport", "rport"}]."""
    out = []
    cap = 64
    while True:
        buf = ctypes.create_string_buffer(cap * _FDINFO_SIZE)
        r = _lib.proc_pidinfo(pid, PROC_PIDLISTFDS, 0, buf, ctypes.sizeof(buf))
        if r <= 0:
            return out
        raw = buf.raw[:r]
        n = len(raw) // _FDINFO_SIZE
        for k in range(n):
            fd, ftype = struct.unpack_from("<iI", raw, k * _FDINFO_SIZE)
            ent = {"fd": fd, "kind": "other", "path": None, "family": None, "lport": None, "rport": None, "laddr": None}
            if ftype == PROX_FDTYPE_VNODE:
                vb = ctypes.create_string_buffer(_VNODEFD_SIZE)
                if _lib.proc_pidfdinfo(pid, fd, PROC_PIDFDVNODEPATHINFO, vb, _VNODEFD_SIZE) == _VNODEFD_SIZE:
                    p = vb.raw[_VNODEFD_PATH:_VNODEFD_PATH + MAXPATHLEN].split(b"\0", 1)[0].decode("utf-8", "replace")
                    ent.update(kind="vnode", path=p or None)
                else:
                    ent["kind"] = "other"
            elif ftype == PROX_FDTYPE_SOCKET:
                sb = ctypes.create_string_buffer(_SOCKFD_SIZE)
                if _lib.proc_pidfdinfo(pid, fd, PROC_PIDFDSOCKETINFO, sb, _SOCKFD_SIZE) == _SOCKFD_SIZE:
                    fam = struct.unpack_from("<i", sb.raw, _SOCK_FAMILY)[0]
                    fp = struct.unpack_from(">H", sb.raw, _SOCK_FPORT)[0]   # ports are stored network byte order
                    lp = struct.unpack_from(">H", sb.raw, _SOCK_LPORT)[0]
                    laddr = None
                    if fam == 2:
                        laddr = socket.inet_ntoa(sb.raw[324:328])
                    elif fam == 30:
                        laddr = socket.inet_ntop(socket.AF_INET6, sb.raw[312:328])
                    ent.update(kind="socket", family=fam, lport=lp, rport=fp, laddr=laddr)
                else:
                    ent["kind"] = "other"
            out.append(ent)
        if r < ctypes.sizeof(buf):
            return out
        cap *= 2


def env_keys(pid):
    """Environment variable names of a process (values are never returned)."""
    blob = _param2(pid)
    if not blob:
        return []
    argc = struct.unpack_from("<i", blob, 0)[0]
    i = blob.find(b"\0", 4)
    if i < 0 or argc <= 0:
        return []
    i += 1
    while i < len(blob) and blob[i] == 0:
        i += 1
    for _ in range(argc):
        j = blob.find(b"\0", i)
        if j < 0:
            return []
        i = j + 1
    out = []
    for kv in blob[i:].split(b"\0"):
        if b"=" not in kv:
            continue
        k = kv.split(b"=", 1)[0].decode("utf-8", "replace")
        if k:
            out.append(k)
    return out
