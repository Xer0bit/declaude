import os, socket, sys
import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS-only")

from declaude import libproc


def test_self_identity():
    me = os.getpid()
    assert me in libproc.list_pids()
    bi = libproc.bsdinfo(me)
    assert bi["ppid"] == os.getppid()
    assert os.path.basename(libproc.exe(me)).lower().startswith("python")
    assert os.path.exists(libproc.exe(me))
    assert libproc.cwd(me) == os.path.realpath(os.getcwd())
    args = libproc.args(me)
    assert args and "python" in args[0].lower()
    assert "PATH" in libproc.env_keys(me)


def test_rusage():
    cpu, mem = libproc.rusage(os.getpid())
    assert cpu >= 0 and mem > 0


def test_fds_socket_ports():
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
    cli = socket.socket(); cli.connect(srv.getsockname())
    try:
        lport = cli.getsockname()[1]; rport = srv.getsockname()[1]
        socks = [f for f in libproc.fds(os.getpid()) if f["kind"] == "socket"]
        assert any(f["lport"] == lport and f["rport"] == rport for f in socks)
        srv_ent = [f for f in socks if f["lport"] == rport and f["rport"] == 0]
        assert srv_ent and srv_ent[0]["laddr"] == "127.0.0.1"
    finally:
        cli.close(); srv.close()
