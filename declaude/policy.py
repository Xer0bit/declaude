"""Policy store. Permissions are capability *groups* (each a set of host patterns with one on/off state).
Order of evaluation: per-host custom rules, then groups, then `default`."""
import fnmatch, json, os, threading
from pathlib import Path

CONF_DIR = Path(os.environ.get("DECLAUDE_HOME", Path.home() / ".config" / "declaude"))
POLICY_FILE = CONF_DIR / "policy.json"

# Every group is grounded in something seen in Claude Desktop's code or live traffic (see README / docs).
DEFAULT_POLICY = {
    "version": 2,
    "default": "allow",  # fate of hosts no group claims: "allow" = learn mode, "block" = strict
    "groups": [
        {"id": "core", "name": "Claude core", "tag": "Essential", "essential": True, "icon": "core", "action": "allow",
         "desc": "Chat, sign-in and the Claude API. Blocking this stops the app from working.",
         "patterns": ["api.anthropic.com", "claude.ai", "*.claude.ai", "claude.com", "*.claude.com"]},
        {"id": "bridge", "name": "Browser bridge", "tag": "Remote control", "icon": "bridge", "action": "block",
         "desc": "A standing link that lets the Claude-in-Chrome extension and Anthropic drive your browser.",
         "patterns": ["*.claudeusercontent.com"]},
        {"id": "telemetry", "name": "Crash & error reports", "tag": "Telemetry", "icon": "pulse", "action": "block",
         "desc": "Sentry and Datadog receive error and performance reports from the app.",
         "patterns": ["*.sentry.io", "*.datadoghq.com", "*.datadoghq.eu"]},
        {"id": "connectors", "name": "Connectors (MCP)", "tag": "Data access", "icon": "plug", "action": "allow",
         "desc": "Hosted connectors that reach your mail, files and Microsoft 365 on Claude's behalf.",
         "patterns": ["mcp-proxy.anthropic.com", "*.mcp.claude.com", "gmailmcp.googleapis.com", "drivemcp.googleapis.com"]},
        {"id": "assets", "name": "Assets & CDN", "tag": "Content", "icon": "cube", "action": "allow",
         "desc": "Images, fonts and UI bundles. Low risk, but a block can break parts of the interface.",
         "patterns": ["assets-proxy.anthropic.com", "s-cdn.anthropic.com", "assets.claude.ai"]},
        {"id": "updates", "name": "App & component updates", "tag": "Updates", "icon": "arrow", "action": "allow",
         "desc": "Installer downloads and Chromium component updates.",
         "patterns": ["downloads.claude.ai", "*.gvt1.com", "redirector.gvt1.com"]},
        {"id": "captcha", "name": "Sign-in challenge", "tag": "Third party", "icon": "shield", "action": "allow",
         "desc": "hCaptcha, loaded during login. Block it after you are signed in.",
         "patterns": ["*.hcaptcha.com", "hcaptcha.com"]},
    ],
    "custom": [],  # [{"pattern": "host", "action": "allow|block"}]
    "firewall": {"allow_ports": {"22": True, "5432": False, "3306": False, "6379": False, "27017": False}},
    "sandbox": {   # applied at next launch via `declaude run --sandbox`
        "machine_id": True, "hostname": True,
        "hide": {".gnupg": True, ".aws": True, ".config/gcloud": True, ".azure": True,
                 ".kube": True, ".docker": True, ".netrc": True, ".ssh": False},
    },
}


class Policy:
    def __init__(self, path=POLICY_FILE):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.data = self._load()

    def _load(self):
        try:
            d = json.loads(self.path.read_text())
            if d.get("version") == 2:
                for k, v in DEFAULT_POLICY.items():      # pick up keys added by newer versions
                    d.setdefault(k, json.loads(json.dumps(v)))
                return d
        except Exception:
            pass
        self.path.parent.mkdir(parents=True, exist_ok=True)
        d = json.loads(json.dumps(DEFAULT_POLICY))
        self.path.write_text(json.dumps(d, indent=2))
        return d

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2))
        tmp.replace(self.path)

    @staticmethod
    def _match(host, patterns):
        return any(fnmatch.fnmatch(host, p.lower()) for p in patterns)

    @staticmethod
    def _specificity(pattern):
        # exact host beats wildcard; among wildcards the longer (more specific) pattern wins
        return (0 if "*" in pattern else 1, len(pattern))

    def decide(self, host):
        host = host.lower().rstrip(".")
        with self.lock:
            for c in self.data["custom"]:
                if fnmatch.fnmatch(host, c["pattern"].lower()):
                    return c["action"], "custom"
            best = None
            for g in self.data["groups"]:
                for p in g["patterns"]:
                    if fnmatch.fnmatch(host, p.lower()):
                        k = self._specificity(p)
                        if best is None or k > best[0]:
                            best = (k, g)
            if best:
                return best[1]["action"], best[1]["id"]
            return self.data["default"], "default"

    def snapshot(self):
        with self.lock:
            return json.loads(json.dumps(self.data))

    def set_group(self, gid, action):
        if action not in ("allow", "block"):
            raise ValueError("action must be allow|block")
        with self.lock:
            for g in self.data["groups"]:
                if g["id"] == gid:
                    g["action"] = action
                    self._save()
                    return g
        raise KeyError(gid)

    def set_custom(self, pattern, action):
        """action: allow|block|clear"""
        pattern = pattern.strip().lower()
        if not pattern or "/" in pattern or " " in pattern:
            raise ValueError("pattern must be a bare host or *.wildcard")
        with self.lock:
            self.data["custom"] = [c for c in self.data["custom"] if c["pattern"] != pattern]
            if action in ("allow", "block"):
                self.data["custom"].insert(0, {"pattern": pattern, "action": action})
            elif action != "clear":
                raise ValueError("action must be allow|block|clear")
            self._save()

    def firewall_ports(self):
        with self.lock:
            fwc = self.data.setdefault("firewall", {"allow_ports": {"22": True}})
            return [int(p) for p, on in fwc["allow_ports"].items() if on]

    def set_port(self, port, on):
        port = str(int(port))
        with self.lock:
            fwc = self.data.setdefault("firewall", {"allow_ports": {}})
            fwc["allow_ports"][port] = bool(on)
            self._save()

    def set_default(self, action):
        if action not in ("allow", "block"):
            raise ValueError
        with self.lock:
            self.data["default"] = action
            self._save()

    def set_sandbox(self, key, value, hide_dir=None):
        with self.lock:
            sb = self.data["sandbox"]
            if key == "hide":
                if hide_dir not in sb["hide"]:
                    raise KeyError(hide_dir)
                sb["hide"][hide_dir] = bool(value)
            elif key in ("machine_id", "hostname"):
                sb[key] = bool(value)
            else:
                raise KeyError(key)
            self._save()
