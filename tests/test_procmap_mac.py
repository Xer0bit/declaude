import socket, subprocess, sys
import pytest

if sys.platform != "darwin":
    pytest.skip("macOS-only", allow_module_level=True)

from declaude import procmap_mac as PM


def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close()
    return p


def test_owner_finds_client_process_and_describes():
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
    port = srv.getsockname()[1]
    code = f"import socket,time; s=socket.create_connection(('127.0.0.1',{port})); time.sleep(5)"
    child = subprocess.Popen([sys.executable, "-c", code])
    conn = None
    try:
        conn, addr = srv.accept()
        pid, desc = PM.owner(addr[1])
        assert pid == child.pid
        assert "python" in desc.lower()
    finally:
        if conn: conn.close()
        child.terminate(); child.wait(timeout=5); srv.close()


def test_owner_unknown_port():
    assert PM.owner(_free_port()) == (None, "unknown")
