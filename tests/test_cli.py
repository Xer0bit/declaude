import http.server, subprocess, sys, threading
from pathlib import Path
from declaude import cli, __version__


def free_port():
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


class _H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
    def log_message(self, *a): pass


def serve(port):
    srv = http.server.HTTPServer(("127.0.0.1", port), _H); threading.Thread(target=srv.serve_forever, daemon=True).start(); return srv


def test_version_is_printed_and_matches_the_package():
    out = subprocess.run([sys.executable, "-m", "declaude.cli", "--version"], capture_output=True, text=True, cwd=Path(__file__).parent.parent)
    assert out.returncode == 0 and out.stdout.strip() == f"declaude {__version__}" and __version__.count(".") == 2


def test_ensure_daemon_does_nothing_when_it_is_already_running():
    port = free_port(); srv = serve(port); spawned = []
    try:
        assert cli.ensure_daemon(port, spawn=lambda: spawned.append(1)) is True and spawned == []
    finally:
        srv.shutdown()


def test_ensure_daemon_starts_it_and_waits_until_it_answers():
    port = free_port(); started = {}
    def spawn():
        threading.Timer(0.6, lambda: started.setdefault("srv", serve(port))).start()          # comes up a moment later
    try:
        assert cli.ensure_daemon(port, wait=5, spawn=spawn) is True
    finally:
        if "srv" in started: started["srv"].shutdown()


def test_ensure_daemon_gives_up_instead_of_hanging():
    port = free_port()
    assert cli.ensure_daemon(port, wait=1.0, spawn=lambda: None) is False
