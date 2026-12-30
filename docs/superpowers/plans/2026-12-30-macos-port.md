# DeClaude macOS Port Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make DeClaude run on macOS: same daemon (proxy, policy, inspector, management, governance, usage), a native SwiftUI client, and one `install.sh` that dispatches per OS, while the Linux build stays untouched.

**Architecture:** Shared Python modules gain `sys.platform == "darwin"` branches; the Linux-specific pieces get macOS twins (`macos.py`, `libproc.py`, `inspector_mac.py`, `procmap_mac.py`). A SwiftPM/SwiftUI app in `macapp/` talks to the existing loopback API. No firewall, no cgroup caps, no machine-id faking on macOS.

**Tech Stack:** Python 3.11+ stdlib only (ctypes for libproc/sysctl), pytest (venv), Swift 6 / SwiftUI (SwiftPM executable bundle), macOS 14+, `sandbox-exec`, `launchd`.

**Spec:** `docs/superpowers/specs/2026-12-30-macos-port-design.md`

**Post-execution notes (this plan was executed; these differ from the plan text below):**
- SwiftPM was dropped: `swift build` could not link its manifest with CLT 6.0.3 on x86_64. The app is built with `swiftc` in `scripts/build_mac_app.sh`; `Package.swift` does not exist.
- macOS sandbox is opt-in (`declaude run --sandbox`) and passes Electron `--no-sandbox`; live testing showed sandbox-exec breaks Chromium's own sandbox. Default launch and `restart_claude` are proxy-only (design doc updated).
- `launch` records `{pid, start, sandboxed}` in `CONF_DIR/last-launch.json`; `guard_state`/inspector check that record instead of a `sandbox-exec` parent process (execs in place).
- `clear_cache` on macOS also allows `~/Library/Logs/Claude`; `govern.claude_bin` checks `~/.local/bin`, `/opt/homebrew/bin`, `/usr/local/bin`; the LaunchAgent gets a PATH.
- `declaude/libproc.py` only loads the dylib on darwin so the Linux suite still collects.

## Global Constraints

- Linux behaviour must not change: Linux GTK app, nftables firewall, cgroup control, `gio trash`, `declaude run --sandbox` opt-in stay as they are.
- macOS 14+; SwiftPM `.macOS(.v14)`; Info.plist `LSMinimumSystemVersion 14.0`; bundle id `dev.declaude.mac`.
- Python: stdlib only, no new pip dependencies (pytest is dev-only, installed in `.venv`).
- Paths: Claude Desktop data `~/Library/Application Support/Claude`, logs `~/Library/Logs/Claude`, Claude Code `~/.claude` and `~/.claude.json`; DeClaude config stays `~/.config/declaude` (`DECLAUDE_HOME`).
- Policy `sandbox.hide` defaults stay as-is: `.gnupg .aws .config/gcloud .azure .kube .docker .netrc` on, `.ssh` off. `machine_id`/`hostname` toggles remain in policy but macOS reports them unavailable.
- Hide dirs in sandbox profile: home-relative, resolved, must stay inside `$HOME`; missing dirs skipped.
- macOS `declaude run`: sandbox when any hide dir is enabled, unless `--no-sandbox`; `restart_claude` same. Linux keeps `--sandbox`.
- `declaude run` fails fast if the daemon proxy port is not accepting connections.
- Sensitive paths: reuse Linux list, map browser dirs to `~/Library/Application Support/...`, include `~/Library/Keychains` for detection only.
- Demo data is macOS-coherent when `sys.platform == "darwin"` (no firewall, no fake machine-id, Library paths).
- API security unchanged: `Host: 127.0.0.1|localhost`, POSTs need `X-Guard: 1`.
- Every task ends on a green `.venv/bin/pytest -q tests` (macOS) and commits.

## Review Focus

1. A hide dir that is a symlink pointing outside `$HOME` (e.g. `~/.aws -> /Volumes/x`) must not put the outside path into the sandbox profile (Task 2).
2. Proxy attribution when the client socket is already closed or the pid is gone: `owner()` returns `(None, "unknown")` without hanging (Task 6).
3. No Claude running: sampler returns an empty snapshot; Overview/Resources show empty state, `/api/inspect` still valid (Task 4, Task 11).
4. Trash collision: two files with the same basename must not overwrite each other in `~/.Trash` (Task 7).
5. Pid reuse: `proc_action` refuses when the live exe path differs from the snapshot's (Task 7).

---

### Task 1: macOS test baseline

**Files:**
- Create: `.venv/` (untracked), `tests/conftest.py` (if needed)
- Modify: Linux-only test modules under `tests/` (`pytestmark` guards)

**Interfaces:**
- Produces: `.venv/bin/pytest` runs the suite on macOS; Linux-only tests skip via `pytest.mark.skipif(sys.platform == "darwin", ...)`.

- [ ] **Step 1: Create venv and install pytest**

```bash
cd /Users/mac/Documents/PROJECTS/declaude
python3 -m venv .venv && .venv/bin/pip -q install pytest
.venv/bin/python -m pytest -q tests | tail -n 20
```

- [ ] **Step 2: Gate Linux-only tests**

For each failing test on darwin, mark it skipped on darwin only:
`pytestmark = pytest.mark.skipif(sys.platform == "darwin", reason="Linux-only: /proc, gio, cgroups")` at module level (e.g. `tests/test_inspector.py` — it imports `inspector`, which reads `os.sysconf("SC_CLK_TCK")`), or `@pytest.mark.skipif(...)` per test where only some tests are Linux-bound. Do not change Linux code to satisfy tests yet.

- [ ] **Step 3: Run suite, expect all pass/skip**

Run: `.venv/bin/pytest -q tests | tail -n 3`
Expected: no failures, only passes/skips on darwin.

- [ ] **Step 4: Commit**

```bash
git add tests && git commit -m "test: skip Linux-only tests on macOS"
```

---

### Task 2: `declaude/macos.py` — paths, trash, sandbox profile, launch, daemon check

**Files:**
- Create: `declaude/macos.py`
- Test: `tests/test_macos.py`

**Interfaces:**
- Produces:
  - `IS_MAC: bool` (`sys.platform == "darwin"`)
  - `HOME: Path` (module attr, tests monkeypatch), `CLAUDE_APP` via `claude_app() -> Path` (env `DECLAUDE_CLAUDE_APP`, default `/Applications/Claude.app`), `claude_binary() -> Path` (`claude_app() / "Contents/MacOS/Claude"`)
  - `logs_dir() -> Path` (`HOME / "Library/Logs/Claude"`)
  - `TRASH_DIR: Path` (module attr, default `Path.home() / ".Trash"`)
  - `trash(path: Path) -> None` — move into `TRASH_DIR`, collision → `<name> <epoch>`, never overwrite; raise `RuntimeError` on failure
  - `sandbox_profile(hide_dirs: list[str]) -> str` — `(version 1)`, `(allow default)`, one `(deny file-read* (subpath "<resolved abs>"))` per existing dir that resolves inside `HOME`; symlinks resolving outside `HOME` are skipped
  - `write_profile(hide_dirs: list[str]) -> Path` — writes `CONF_DIR / "sandbox-claude.sb"`, mode 0600
  - `build_launch(proxy_port: int, hide_dirs: list[str], sandbox: bool, extra_args: list[str] = ()) -> tuple[list[str], dict[str, str]]`
  - `launch(proxy_port: int, hide_dirs: list[str], sandbox: bool, extra_args=(), env_extra: dict | None = None) -> subprocess.Popen`
  - `daemon_up(port: int) -> bool` — TCP connect to `127.0.0.1:<port>` with 0.5 s timeout

- [ ] **Step 1: Write failing tests** in `tests/test_macos.py` (module skipped off darwin: `pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS-only")`):
  - `test_build_launch_proxied_no_sandbox`: `argv[0] == str(macos.claude_binary())`, `argv` contains `--proxy-server=http://127.0.0.1:8899`, env has `HTTPS_PROXY == HTTP_PROXY == http://127.0.0.1:8899`, `NODE_USE_ENV_PROXY == "1"`, `NO_PROXY == "localhost,127.0.0.1,::1"`; no `sandbox-exec` in argv.
  - `test_build_launch_sandboxed`: with monkeypatched `macos.HOME = tmp_path` and `(tmp_path/".aws").mkdir()`, `hide=[".aws", ".ssh", "../outside"]`, `sandbox=True`: `argv[:3] == ["/usr/bin/sandbox-exec", "-f", str(macos.CONF_DIR / "sandbox-claude.sb")]`; profile file mode `0o600`; profile text has `(version 1)`, `(allow default)`, contains `(deny file-read* (subpath "<tmp>/.aws"))`, does not contain `outside`.
  - `test_sandbox_profile_skips_escaping_symlink`: create `(tmp_path/"real")` outside a fake home (`monkeypatch macos.HOME = tmp_path/"home"`), symlink `home/.aws -> tmp_path/real`; profile does not contain `tmp_path/real`.
  - `test_trash_moves_and_does_not_overwrite`: `monkeypatch macos.TRASH_DIR = tmp_path/"Trash"`; trash file `a.txt` twice (second from another dir); both files exist under Trash with distinct names; originals gone.
  - `test_daemon_up`: create a listening socket on an ephemeral port and assert True there, False on another unused ephemeral port.

- [ ] **Step 2: Run tests, expect ImportError/AttributeError**

Run: `.venv/bin/pytest tests/test_macos.py -q` → FAIL (module missing).

- [ ] **Step 3: Implement `declaude/macos.py`**

Keys: proxy env for `HTTP_PROXY, HTTPS_PROXY, http_proxy, https_proxy, ALL_PROXY`; `NO_PROXY`/`no_proxy = "localhost,127.0.0.1,::1"`; `NODE_USE_ENV_PROXY="1"`; argv `[claude_binary, f"--proxy-server=http://127.0.0.1:{port}", "--proxy-bypass-list=<-loopback>", *extra_args]`, prefixed by `["/usr/bin/sandbox-exec", "-f", str(write_profile(hide_dirs))]` when `sandbox`. `sandbox_profile` must resolve each `HOME / rel` with `Path.resolve()` and skip unless `is_dir()` and `resolved.is_relative_to(HOME.resolve())`. `env` passed to `Popen` starts from `os.environ.copy()`; `env_extra` only merged by caller. `launch` uses `start_new_session=True`, `stdout=DEVNULL`, `stderr=DEVNULL`.

- [ ] **Step 4: Run tests → PASS; full suite green**
- [ ] **Step 5: Commit** `git add declaude/macos.py tests/test_macos.py && git commit -m "feat: macOS paths, trash, sandbox profile and launch"`

---

### Task 3: `declaude/libproc.py` — ctypes bindings

**Files:**
- Create: `declaude/libproc.py`
- Test: `tests/test_libproc.py`

**Interfaces:**
- Produces:
  - `list_pids() -> list[int]`
  - `bsdinfo(pid: int) -> dict | None` keys `ppid: int, state: int, comm: str, start: int`
  - `exe(pid: int) -> str` ("" on failure)
  - `args(pid: int) -> list[str]` (argv, [] on failure; `KERN_PROCARGS2`)
  - `cwd(pid: int) -> str | None`
  - `rusage(pid: int) -> tuple[int, int] | None` → `(cpu_time_ns, phys_footprint_bytes)`
  - `fds(pid: int) -> list[dict]` each `{"fd": int, "kind": "vnode"|"socket"|"other", "path": str|None, "family": int|None, "lport": int|None, "rport": int|None}`

- [ ] **Step 1: Failing tests** (`tests/test_libproc.py`, skip off darwin):
  - `test_self_identity`: `os.getpid() in list_pids()`; `bsdinfo(os.getpid())["ppid"] == os.getppid()`; `os.path.realpath(exe(os.getpid())) == os.path.realpath(sys.executable)`; `cwd(os.getpid()) == os.path.realpath(os.getcwd())`; `args(os.getpid())` is a non-empty list starting with a path containing "python" (pytest process argv).
  - `test_rusage`: `cpu, mem = rusage(os.getpid())`; both `> 0`.
  - `test_fds_socket`: create `socket.socketpair()`; `fds(os.getpid())` has an entry with `kind == "socket"`; close the sockets first if needed.

- [ ] **Step 2: Run tests → FAIL**
- [ ] **Step 3: Implement** using `ctypes.CDLL("/usr/lib/libproc.dylib")` (fallback `ctypes.util.find_library("proc")`): `proc_listallpids`, `proc_pidinfo(PROC_PIDTBSDINFO=3, PROC_PIDTASKALLINFO=2, PROC_PIDLISTFDS=1, PROC_PIDFDVNODEPATHINFO=2, PROC_PIDFDSOCKETINFO=3)`, `proc_pidpath`, `proc_pid_rusage` (RUSAGE_INFO_V2), `sysctl` `KERN_PROCARGS2=49` for argv, `PROC_PIDVNODEPATHINFO=9` for cwd. Struct layouts: `proc_bsdinfo` (ppid at 16, comm at 48..64, state at 36?, start_tvsec near end — verify sizes against `sizeof` and real output), `proc_vnodepathinfo` (two `proc_filepath`, first is cwd? verify: cwd then exe), `rusage_info_v2` (`ri_user_time`/`ri_system_time` ns, `ri_phys_footprint` bytes), `socket_fdinfo` (soi_family, soi_proto, local/remote `in_sin_addr`/sin_port — ports are network byte order). Keep each struct as `ctypes.Structure` with explicit padding; test results, not assumptions.

- [ ] **Step 4: Run tests → PASS**
- [ ] **Step 5: Commit** `git add declaude/libproc.py tests/test_libproc.py && git commit -m "feat: libproc bindings for macOS process inspection"`

---

### Task 4: `declaude/inspector_mac.py` — sampler and snapshot

**Files:**
- Create: `declaude/inspector_mac.py`
- Test: `tests/test_inspector_mac.py`

**Interfaces:**
- Consumes: `libproc.*` (Task 3)
- Produces:
  - `Sampler` with `.sample() -> dict`, `.history: list`, `.last`, `.prev`, `.prev_t` (same shape as `inspector.Sampler`)
  - Snapshot dict keys identical to Linux: `ts, procs, total_cpu, total_pss_mb, count`; each proc: `pid, ppid, role, why, exe, cmd, stale_binary, state, cpu, pss_mb, threads, cpu_time_s, age_s, cwd, seccomp, nonewprivs, origin`
  - `mask_cmd(cmd: str) -> str`, `_read(p, default="") -> str`, `_json(p) -> dict`
  - `CLAUDE_APP_PREFIX` derived from `macos.claude_app()`; main binary path `str(macos.claude_binary())`
  - Roles: `desktop main`, `renderer`, `gpu`, `utility`, `claude code`, `mcp server`, `tool call`, `bash`, `other` (reuse Linux `_role` wording where names match: check `inspector._role` for exact role names and mirror them).

- [ ] **Step 1: Failing tests** with `monkeypatch` on `libproc` functions (no Claude needed):
  - Fake tree: pid 100 exe `<app>/Contents/MacOS/Claude`, args `["Claude", "--proxy-server=http://127.0.0.1:8899"]`; 101 exe `<app>/Contents/Frameworks/Claude Helper (Renderer).app/Contents/MacOS/Claude Helper` args `["...","--type=renderer"]` ppid 100; 102 exe `~/.local/share/claude/versions/2/ claude`-style path ending `/claude` args `["claude"]` ppid 100; 103 exe `/usr/bin/node` args `["node","mcp-server.js"]` ppid 102 → assert roles: `desktop main`, `renderer`, `claude code`, `mcp server`; assert `totals`: `total_pss_mb` equals sum of `pss_mb`; assert `cpu is None` on first sample and a number on second sample after bumping fake rusage.
  - `test_empty_when_no_claude`: fake list has only unrelated pids → `sample()["procs"] == []`, `count == 0`, totals 0.
  - `test_mask_cmd`: `mask_cmd("node x --token=abc123")` hides `abc123`.
  - `test_origin`: claude-code child has `origin == "Claude Desktop"`.

- [ ] **Step 2: Run → FAIL**
- [ ] **Step 3: Implement** `Sampler` following `inspector.Sampler` structure: enumerate pids; keep tree roots where exe is inside `CLAUDE_APP_PREFIX` with no `--type=` (main), or basename `claude` / path contains `/claude-code/`; walk ppid children; compute cpu delta from `rusage` cpu_ns vs previous sample and `time.time()`; pss_mb = footprint/1e6 (MB); threads: `proc_pidinfo(PROC_PIDTASKALLINFO)` or `bsdinfo`-adjacent field, else 0; `age_s` from `bsdinfo` start epoch; `cwd` for `claude code`/`mcp server`/`tool call`/`bash` via `libproc.cwd`; `stale_binary: False`; `seccomp`: `"0"` (renderers "2" if launched under sandbox-exec — check parent chain contains sandbox-exec, else "0"); `nonewprivs: "?"`; history capped 300, tuples `(now, total_cpu, total_pss_mb, count)`; keep `prev` keyed by pid with `(cpu_ns, start)`.

- [ ] **Step 4: Run tests → PASS**
- [ ] **Step 5: Commit** `git add declaude/inspector_mac.py tests/test_inspector_mac.py && git commit -m "feat: macOS inspector sampler"`

---

### Task 5: `declaude/inspector_mac.py` — access snapshot and findings

**Files:**
- Modify: `declaude/inspector_mac.py`
- Test: `tests/test_inspector_mac.py`

**Interfaces:**
- Produces: `access_snapshot(snap: dict) -> dict` (keys `perm, mcp, desktop, listening, sensitive_open, env_exposure, persistence, disk, findings`), `findings(snap, access) -> list[dict]` (each `{sev, title, detail, src, cat}`), `_disk` module dict.
- Consumes: `manage.claude_home()/desktop_home()/claude_json()`; `libproc.fds`; `libproc.args`.

- [ ] **Step 1: Failing tests** (fake HOME tree with `.claude.json` projects + settings, `Library/Application Support/Claude/claude_desktop_config.json`, `Library/LaunchAgents/dev.test.claude.plist`, `Library/Keychains/`):
  - `test_desktop_inventory_reads_library_path`: browser pairing from fake config appears in `access["desktop"]["prefs"]["chromeExtension"]`; `native_hosts` looks under `Library/Application Support/.../NativeMessagingHosts`.
  - `test_permission_and_mcp`: project settings allow/deny appear via `access["perm"]`; MCP server from fake `.claude.json` appears in `access["mcp"]` (mirror Linux `permission_inventory`/`mcp_inventory` shape; call the same field names).
  - `test_sensitive_open_and_keychains`: fake `fds` containing a vnode path `~/Library/Keychains/login.keychain-db` and `~/.ssh/id_rsa` → `open_sensitive` lists both; Linux browser dirs not expected.
  - `test_persistence_launchagents`: fake LaunchAgent plist listed in `access["persistence"]`.
  - `test_findings_macos_sources`: findings generated include no `/proc/` `src` strings.
  - `test_disk_usage`: fake `desktop_home` and `claude_home` with files → two disk entries with MB > 0 (patch a small budget, call `disk_usage(force=True)`).

- [ ] **Step 2: Run → FAIL**
- [ ] **Step 3: Implement** porting the read-only functions from `inspector.py` (`permission_inventory`, `mcp_inventory`, `desktop_inventory`, `listening`, `open_sensitive`, `env_exposure`, `persistence`, `disk_usage`, `findings`) with macOS paths and `SENSITIVE_PATHS` = Linux list + `Library/Keychains` + `Library/Application Support/Google/Chrome` (report only), excluding Linux-only `.config/...` browser entries and `~/.mozilla` for mac. `listening`: derive from `libproc.fds` socket entries with `lport` and pid. `open_sensitive`: vnode paths under sensitive roots. `env_exposure`: names only, regex `SECRET_NAME` copied. `findings`: same categories; drop seccomp-specific and machine-id findings; `src` strings use `libproc`/`sandbox-exec` wording.

- [ ] **Step 4: Run tests → PASS**
- [ ] **Step 5: Commit** `git add declaude/inspector_mac.py tests/test_inspector_mac.py && git commit -m "feat: macOS access snapshot and findings"`

---

### Task 6: macOS proxy attribution (`declaude/procmap_mac.py`, dispatch in `procmap.py`)

**Files:**
- Create: `declaude/procmap_mac.py`
- Modify: `declaude/procmap.py` (darwin override only; Linux path untouched)
- Test: `tests/test_procmap_mac.py`

**Interfaces:**
- Produces: `owner(client_port: int) -> tuple[int | None, str]`, `describe(pid: int) -> str` (uses libproc args/exe; masks nothing — proxy log shows cmd prefix like Linux).
- `procmap.py`: when `sys.platform == "darwin"`, `owner` and `describe` resolve to the mac implementations (e.g. `if sys.platform == "darwin": from .procmap_mac import owner, describe` at the end of the module after defining Linux helpers, or a top-of-file dispatch).

- [ ] **Step 1: Failing test**: open a listening TCP socket on loopback ephemeral port; spawn `sys.executable -c "import socket,time; s=socket.create_connection(('127.0.0.1', PORT)); time.sleep(0.5)"`; accept on the server side to get the client's peer port; call `owner(peer_port)` → `(child_pid, desc)` where `child_pid == child.pid` and `"python" in desc.lower()`. Also `owner` on an unused port → `(None, "unknown")`. Keep the test under a 10 s timeout with process cleanup.

- [ ] **Step 2: Run → FAIL**
- [ ] **Step 3: Implement**: iterate `libproc.list_pids()`, use `libproc.fds(pid)` sockets; a socket whose `lport == client_port` (i.e. peer port is the client's local port) maps to pid; cache 30 s (dict, clear > 2000). `describe(pid)`: basename of `exe`, plus `--type=` value from args when present.

- [ ] **Step 4: Run tests → PASS**
- [ ] **Step 5: Commit** `git add declaude/procmap.py declaude/procmap_mac.py tests/test_procmap_mac.py && git commit -m "feat: attribute proxied connections to processes on macOS"`

---

### Task 7: `manage.py` macOS branches

**Files:**
- Modify: `declaude/manage.py`
- Test: `tests/test_macos.py` (append)

**Interfaces:**
- Changes:
  - `desktop_home()` on darwin: `HOME / "Library/Application Support/Claude"` (env override `DECLAUDE_DESKTOP_HOME` still wins).
  - `trash(path)` on darwin delegates to `macos.trash`.
  - `registry()` on darwin: `d_logs` paths = `[macos.logs_dir()]`; other desktop entries resolve under `desktop_home()` as today; `c_*` under `claude_home()` as today.
  - `proc_action` on darwin: exe identity from `libproc.exe(pid)` instead of `/proc/<pid>/exe`; same refusal messages; `stop/cont/term/kill/nice` unchanged.
  - `scope_control` on darwin: `raise ValueError("resource caps are not available on macOS")`.
  - `scope_state` on darwin: returns `None` (daemon already guards on `running`).

- [ ] **Step 1: Failing tests** in `tests/test_macos.py`:
  - `test_desktop_home_library`: under monkeypatched `HOME` and cleared `DECLAUDE_DESKTOP_HOME`, `M.desktop_home() == HOME/"Library/Application Support/Claude"`. (Read `HOME` via `Path.home()` inside function or module attr — make the function resolve at call time for the test.)
  - `test_trash_uses_macos_trash`: monkeypatch `macos.TRASH_DIR`, `M.trash(f)` moves the file there.
  - `test_registry_mac_logs`: `d_logs` entry paths start with `str(macos.logs_dir())`; `d_web` under `desktop_home()`.
  - `test_scope_control_unavailable_on_mac`: `pytest.raises(ValueError, match="not available on macOS")`.
  - `test_proc_action_refuses_reused_pid`: snapshot proc `{pid: 4242, exe: "/x/Claude", role: "desktop main"}`; monkeypatch `libproc.exe` → `"/x/something-else"` → raises `ValueError` matching "reused"; monkeypatch to `"/x/Claude"` and `os.kill` → `{"ok": True}`.
  - `test_scope_state_none`: `M.scope_state() is None`.

- [ ] **Step 2: Run → FAIL**
- [ ] **Step 3: Implement** the branches with `from .macos import IS_MAC` (import `macos`, `libproc` lazily inside darwin branches so Linux imports stay clean).
- [ ] **Step 4: Run tests + full suite → PASS**
- [ ] **Step 5: Commit** `git add declaude/manage.py tests/test_macos.py && git commit -m "feat: macOS management paths, trash and process control"`

---

### Task 8: Daemon and CLI wiring for macOS

**Files:**
- Modify: `declaude/daemon.py`, `declaude/cli.py`
- Test: `tests/test_macos.py` (append)

**Interfaces:**
- `daemon.Daemon`: on darwin:
  - import `inspector_mac as I` instead of `inspector`
  - `run()` does not start `_fw_watch`
  - `firewall_status()` → `{"active": False, "available": False, "reason": "not available on macOS"}`
  - `firewall_action(action)` and `set_fw_port(port, on)` → `raise ValueError("firewall is not available on macOS")`
  - `guard_state(snap)` → `{"running": True, "pid": pid, "in_scope": False, "proxied": bool, "sandboxed": bool, "fake_machine_id": False, "firewall_available": False}` (`proxied`: `--proxy-server=http://127.0.0.1:{self.proxy_port}` in joined argv; `sandboxed`: parent pid's `libproc.exe` basename == `sandbox-exec`)
  - `restart_claude(confirm, env=None)` on darwin: wait for exit via `libproc.bsdinfo(pid) is None` instead of `/proc/<pid>` existence; launch via `macos.launch(self.proxy_port, hide, sandbox=bool(hide), env_extra=env)`
- CLI: `declaude run` on darwin accepts `--no-sandbox`; `cmd_run` on darwin: apply pending edits (same as Linux), `if not macos.daemon_up(a.proxy_port): sys.exit("declaude: daemon is not running ...")`; build hide list from `Policy().snapshot()["sandbox"]["hide"]`; call `macos.launch(..., sandbox=not a.no_sandbox and bool(hide), extra_args=a.args).wait()`; exit with its code. `--user-data-dir`, `--hide`, `--fake-hostname`, `--sandbox` accepted/ignored on darwin (kept for Linux parity).
- Linux code paths unchanged.

- [ ] **Step 1: Failing tests** in `tests/test_macos.py`:
  - `test_guard_state_proxied_sandboxed`: construct `Daemon.__new__(Daemon)` with `proxy_port=8899` (skip init side effects or set required attrs), snap with one `desktop main` pid 500; monkeypatch `libproc.args` → `["Claude", "--proxy-server=http://127.0.0.1:8899"]`, `libproc.bsdinfo` → `{"ppid": 490}`, `libproc.exe(490)` → `"/usr/bin/sandbox-exec"`; assert `proxied True`, `sandboxed True`, `fake_machine_id False`, `in_scope False`.
  - `test_firewall_unavailable`: `firewall_status()["available"] is False`; `pytest.raises(ValueError)` for `firewall_action("enable")`.
  - `test_cli_run_no_sandbox_flag_parses` and `test_cli_run_fails_when_daemon_down`: run `python -m declaude.cli run --no-sandbox` with `DECLAUDE_HOME` in tmp and a port where nothing listens (`--proxy-port 18999`); expect exit code 1 and stderr containing "daemon is not running". `main()` uses `argparse`; patch `sys.argv`.
  - `test_daemon_mac_selects_inspector`: `import declaude.daemon as D; assert D.I.__name__ == "declaude.inspector_mac"` on darwin.

- [ ] **Step 2: Run → FAIL**
- [ ] **Step 3: Implement** the darwin branches; keep Linux branches byte-for-byte equivalent.
- [ ] **Step 4: Run tests + full suite → PASS**
- [ ] **Step 5: Commit** `git add declaude/daemon.py declaude/cli.py tests/test_macos.py && git commit -m "feat: run daemon and CLI on macOS"`

---

### Task 9: macOS-coherent demo data

**Files:**
- Modify: `declaude/demo.py`
- Test: `tests/test_macos.py` (append)

**Interfaces:**
- `MAC = sys.platform == "darwin"`; module `HOME` string is `/Users/dev` on mac, `/home/dev` on Linux; `firewall()` on mac returns `{"active": False, "available": False, "reason": "not available on macOS", "drops_packets": 0, "drops_bytes": 0, "covered_ids": [], "rules": "", "drops": []}`; `inspect()["guard"]` on mac: `{"running": True, "pid": <main pid>, "in_scope": False, "proxied": True, "sandboxed": True, "fake_machine_id": False, "firewall_available": False}`; desktop paths use `~/Library/Application Support/Claude`; persistence uses `~/Library/LaunchAgents/dev.test.claude.plist`; disk entries use Library paths; unix socket path not `/run/user/...`.

- [ ] **Step 1: Failing tests**: on darwin, `demo.inspect()["firewall"]["available"] is False`; `"fake_machine_id" not ... or is False`; `demo.manage_state()`/`demo.inspect()` JSON contains no `"/home/dev"` and no `"/run/user/"`; `demo.events()` unchanged in shape.
- [ ] **Step 2: Run → FAIL**
- [ ] **Step 3: Implement** the platform switches (Linux values unchanged).
- [ ] **Step 4: Run tests + full suite → PASS**
- [ ] **Step 5: Commit** `git add declaude/demo.py tests/test_macos.py && git commit -m "feat: macOS-flavoured demo data"`

---

### Task 10: Swift package, API client and app shell

**Files:**
- Create: `macapp/Package.swift` (`.macOS(.v14)`, executable target `DeClaude`, no deps)
- Create: `macapp/Info.plist` (`CFBundleIdentifier dev.declaude.mac`, `CFBundleName DeClaude`, `CFBundleExecutable DeClaude`, `CFBundlePackageType APPL`, `LSMinimumSystemVersion 14.0`, `NSHighResolutionCapable true`)
- Create: `macapp/Sources/DeClaude/DeClaudeApp.swift`, `APIClient.swift`, `Models.swift`, `ContentView.swift`
- Create: `scripts/build_mac_app.sh`
- Test: build + manual API smoke

**Interfaces:**
- Produces:
  - `APIClient` (`@MainActor final class APIClient: ObservableObject`):
    - `init(baseURL: URL = URL(string: ProcessInfo.processInfo.environment["DECLAUDE_API"] ?? "http://127.0.0.1:8898")!)`
    - `func get(_ path: String) async throws -> Any` (GET)
    - `func post(_ path: String, _ body: [String: Any]) async throws -> Any` (sets `X-Guard: 1`, `Content-Type: application/json`)
  - `Models.swift`: `typealias JSON = [String: Any]`; helpers `func s(_ d: JSON, _ k: String) -> String`, `func n(_ d: JSON, _ k: String) -> Double?`, `func b(_ d: JSON, _ k: String) -> Bool?`, `func arr(_ d: JSON, _ k: String) -> [Any]`, `func obj(_ d: JSON, _ k: String) -> JSON`, and display formatters (`fmtBytes`, `fmtTok`, `fmtClock`).
  - `AppModel: ObservableObject` (`@Published var state, inspect, manage: JSON?`, `@Published var error: String?`, `var page: Page`, `func refresh() async`, `func perform(_ path: String, _ body: [String: Any]) async`), polled every 2 s via `Task.sleep`.
  - `enum Page: String, CaseIterable` with the 13 pages and SF Symbol names:
    Overview, Usage & limits, Sessions, Resources, Findings, Access, Permissions, Instructions, Extensions, Ownership, Brain & caches, Network, Protection.
  - `ContentView`: `NavigationSplitView` sidebar (`List(Page.allCases, selection: $model.page)`) + detail `switch`.

- [ ] **Step 1: Scaffold** `Package.swift`, `Info.plist`, the four Swift files with a placeholder detail per page; `swift build --package-path macapp` passes.
- [ ] **Step 2: `scripts/build_mac_app.sh`** (`set -euo pipefail`): `swift build -c release --package-path macapp`; assemble `macapp/build/DeClaude.app/Contents/MacOS/DeClaude`, `Contents/Info.plist`, `Contents/Resources/`; `codesign --force --sign - macapp/build/DeClaude.app`; print the bundle path. Run it; verify `codesign --verify macapp/build/DeClaude.app` exits 0.
- [ ] **Step 3: Smoke** start `python3 -m declaude.cli --proxy-port 18899 serve --demo --ui-port 18898`, `curl -s http://127.0.0.1:18898/api/state | head -c 200` succeeds and matches `APIClient` expectations (`policy`, `events`, `stats` keys); then launch the app with `DECLAUDE_API=http://127.0.0.1:18898 macapp/build/DeClaude.app/Contents/MacOS/DeClaude` and close after confirming the window lists pages (manual, screenshot if possible).
- [ ] **Step 4: Commit** `git add macapp scripts/build_mac_app.sh && git commit -m "feat: SwiftUI app shell and API client"`

---

### Task 11: SwiftUI monitoring pages (Overview, Network, Findings, Access, Resources)

**Files:**
- Create: `macapp/Sources/DeClaude/PagesOverview.swift`
- Modify: `ContentView.swift`
- Test: `swift build`, demo smoke

**Interfaces:** consumes `AppModel`/`JSON` helpers; reads `/api/inspect` (`snap`, `access`, `history`, `firewall`, `guard`, `now`), `/api/state` (`policy`, `events`, `stats`).

- [ ] **Step 1: Overview** — guard status cards from `inspect.guard`: Proxied, Sandboxed, Firewall ("not available on macOS" when `firewall.available == false`), Machine ID ("not available on macOS"); if `snap == nil` or `count == 0` show "Claude is not running". Totals (process count, total CPU %, total memory MB) and top 5 `access.findings` with severity. Structure mirrors the data, not the GTK layout.
- [ ] **Step 2: Network** — events from `state.events` grouped by action (blocked/allowed), table columns host, action, rule, proc, pid, bytes up/down; policy group toggles (`POST /api/group` with `{id, action}`), default toggle (`/api/default`), custom rule add/remove (`/api/custom` with `action: allow|block|clear`).
- [ ] **Step 3: Findings** — list `access.findings` grouped by `cat` with severity badge, title, detail, src.
- [ ] **Step 4: Access** — sections from `access`: permission rules per project (`perm`), MCP servers (`mcp`), desktop prefs/files (`desktop`), listening ports (`listening`), sensitive files open (`sensitive_open`), env exposure names (`env_exposure`), persistence, disk. Render arrays safely; missing keys show "none".
- [ ] **Step 5: Resources** — process table from `snap.procs` grouped by role: pid, role, cpu %, memory MB, threads, age, exe/cmd; expandable detail for `why`/`origin`; orphan MCP list from `manage.orphans` with action buttons (Task 12 wires actions); a chart of `history` totals is optional (skip if time; list last 30 points values is enough).
- [ ] **Step 6: Verify** `swift build --package-path macapp` clean; demo smoke shows populated pages with no crash. **Commit** `git add macapp && git commit -m "feat: SwiftUI monitoring pages"`

---

### Task 12: SwiftUI management pages (Sessions, Brain & caches, Permissions, Protection)

**Files:**
- Create: `macapp/Sources/DeClaude/PagesManage.swift`
- Modify: `ContentView.swift`, `PagesOverview.swift` (wire process action buttons)
- Test: `swift build`, demo smoke

**Interfaces:** POST `/api/manage` bodies:
- `{"a":"proc","pid":Int,"action":"stop|cont|term|kill|nice","nice":Int}`; `{"a":"orphans_term"}`; `{"a":"scope",...}` (do not send on macOS; no controls shown)
- `{"a":"trash_transcript","path":String}`; `{"a":"trash_old","days":Int,"dry_run":Bool}`; `{"a":"memory_read"|"memory_trash","path":String}`; `{"a":"cache_clear","id":String,"dry_run":Bool}`; `{"a":"pref","op":{...}}`; `{"a":"settings","op":{...}}`; `{"a":"settings_undo"}`; `{"a":"pending_cancel"}`
- `{"a":"gov","op":...}` — used in Task 13.
Data from `manage`: `sessions`, `memory`, `caches`, `desktop`, `settings`, `project_rules`, `scope`, `orphans`, `pending`, `gov`, `usage`.

- [ ] **Step 1: Sessions** — live sessions list (cwd, pid, running), buttons Pause (`proc stop`), Resume (`proc cont`), End (`proc term`), copy `claude --resume <session-id>` command when available; transcript history table with Trash button; "trash older than N days" with `dry_run: true` preview then confirm `dry_run: false`.
- [ ] **Step 2: Brain & caches** — memory files (kind, project, preview, path) with Read (`memory_read` → sheet) and Trash; cache registry rows (label, bytes, tier, needs_closed, why) with Clear (`cache_clear` dry_run then real) and queued state; pending queue with Cancel (`pending_cancel`); history files trash.
- [ ] **Step 3: Permissions** — Claude Code settings (`settings.path`, defaultMode, allow/deny/ask lists, presets from `settings.presets` with Apply via `{"a":"settings","op":{"preset":key}}` — check `manage.settings_apply` accepted ops and use only those; read `declaude/manage.py` before wiring), bypass/hooks toggles, denied MCP list, backups with Undo (`settings_undo`); project rules per cwd; Desktop prefs from `desktop` (bools, bypass revoke, unpair browser, list_remove) via `{"a":"pref","op":...}`; when a response has `queued: true` show its note.
- [ ] **Step 4: Protection** — proxy policy summary (link to Network), sandbox hide list toggles via `POST /api/sandbox` `{key:"hide", value:Bool, dir:name}` and machine_id/hostname rows marked "not available on macOS" (POST `/api/sandbox` only for hide); "Restart Claude inside the guard" button → `POST /api/restart` `{confirm: true}` with confirm dialog showing response `ended_sessions`; firewall section shows the unavailable reason and hides enable/disable.
- [ ] **Step 5: Process actions** wire pause/resume/renice/end buttons in Resources to `/api/manage` `a: proc`; confirm before `term`/`kill`.
- [ ] **Step 6: Verify** `swift build --package-path macapp` clean; demo smoke: click through pages via manual launch, no crash. **Commit** `git add macapp && git commit -m "feat: SwiftUI management pages"`

---

### Task 13: SwiftUI governance pages (Usage, Instructions, Extensions, Ownership)

**Files:**
- Create: `macapp/Sources/DeClaude/PagesGovern.swift`
- Modify: `ContentView.swift`
- Test: `swift build`, demo smoke

**Interfaces:** gov ops via `POST /api/manage` `{"a":"gov","op":...,...}` where `a` is `"gov"` and `b` merges the op fields (see `daemon._gov_do`): `usage_refresh`; `instructions_read|instructions_write|instructions_undo` (`path`); `block` (`path, name, enabled, text?`); `style_write` (`name, description, body, keep_coding`), `style_delete` (`file`), `style_active` (`name`); `attribution` (`mode, commit, pr`); `hook_install|hook_remove` (`repo`), `hook_all` (`enable`); `skill_set` (`name, state`); `plugin_set` (`id, enabled`); `mcp_add` (`spec`), `mcp_remove` (`name, scope, cwd`); `switch` (`id, on`); `cleanup` (`days`). Data from `manage.gov` (`GV.state`) and `manage.usage`.

- [ ] **Step 1: Usage** — from `manage.usage`: plan/limits, tokens 5h/24h/7d/30d, 30-day chart (simple SwiftUI bars), by model, by project, limit episodes; Refresh button (`usage_refresh`).
- [ ] **Step 2: Instructions** — global/project CLAUDE.md entries from `gov`, editor sheet with Save (`instructions_write`), Undo (`instructions_undo`), managed-block toggles (`block`); output styles list with create/delete/activate.
- [ ] **Step 3: Extensions** — skills list with on/off (`skill_set` state values from `govern.set_skill` — check accepted values), plugins toggle (`plugin_set`), MCP add form (transport stdio/http/sse fields matching `mcp_add`) and remove buttons.
- [ ] **Step 4: Ownership** — attribution mode selector + custom commit/pr text (`attribution`), audit summary from `gov.audit`, per-repo hook status with install/remove (`hook_install`/`hook_remove`), install-all, rollback command display (`rewrite_command` result read-only), privacy switches (`switch`) and cleanup days (`cleanup`).
- [ ] **Step 5: Verify** `swift build --package-path macapp`; demo smoke. **Commit** `git add macapp && git commit -m "feat: SwiftUI governance pages"`

---

### Task 14: `install.sh` OS dispatch

**Files:**
- Modify: `install.sh`
- Test: `bash -n`, real install on this Mac, Linux path unchanged by inspection

**Interfaces:** `install.sh` top: `case "$(uname -s)" in Linux) install_linux ;; Darwin) install_mac ;; *) echo unsupported; exit 1 ;; esac`.
- `install_linux()` = current body unchanged (systemd unit, .desktop entry, icon, wrapper with `/usr/bin/python3`).
- `install_mac()`: `PY="$(command -v python3)"`; write `$HOME/.local/bin/declaude` wrapper `cd "$REPO" && exec "$PY" -m declaude.cli "$@"`; run `scripts/build_mac_app.sh`; `mkdir -p "$HOME/Applications"`, replace `$HOME/Applications/DeClaude.app` with the build; write `$HOME/Library/LaunchAgents/dev.declaude.daemon.plist` (Label `dev.declaude.daemon`, `ProgramArguments` = `$PY -m declaude.cli serve`, `WorkingDirectory` = repo, `RunAtLoad` true, `KeepAlive` true? use `SuccessfulExit false` semantics or simple `KeepAlive true` as systemd `Restart=on-failure`; `StandardOutPath`/`StandardErrorPath` to `$HOME/.config/declaude/daemon.log`); `launchctl bootout gui/$(id -u) … 2>/dev/null || true`; `launchctl bootstrap gui/$(id -u) …`; print next step ("Open ~/Applications/DeClaude.app, or start Claude in the guard with: declaude run").
- Python version check in `install_mac`: require `python3 -c 'import sys; assert sys.version_info >= (3, 11)'`.

- [ ] **Step 1: Implement** the dispatch; `bash -n install.sh`.
- [ ] **Step 2: Run installer on this Mac**; verify: `~/Applications/DeClaude.app` exists and `codesign --verify`, `~/Library/LaunchAgents/dev.declaude.daemon.plist` loaded (`launchctl print gui/$(id -u)/dev.declaude.daemon | head -n 5`), `curl -s http://127.0.0.1:8898/api/state | head -c 80` returns JSON, `which declaude`, `declaude --help` works. If the daemon port is busy, stop and report.
- [ ] **Step 3: Commit** `git add install.sh && git commit -m "feat: install.sh dispatches Linux and macOS"`

---

### Task 15: README, final verification

**Files:**
- Modify: `README.md`

- [ ] **Step 1: README** — add macOS section: requirements (macOS 14+, Swift toolchain from Xcode/CLT, Python 3.11+), install (`./install.sh`), `declaude run` / `Declaude.app` / Restart inside guard; update "Install" heading to show both OSes; add macOS limits to "Limits": no kernel firewall (proxy-level only; bypassable by processes that ignore the proxy), no CPU/memory caps, no whole-tree freeze (per-process pause only), no fake machine ID/hostname, `sandbox-exec` deny-read hiding (deprecated Apple tool), no `seccomp` visibility, memory is `phys_footprint`.
- [ ] **Step 2: Full verification**
  - `.venv/bin/pytest -q tests | tail -n 3` → no failures
  - `swift build --package-path macapp` → clean
  - `scripts/build_mac_app.sh && codesign --verify macapp/build/DeClaude.app`
  - `python3 -m declaude.cli --proxy-port 18899 serve --demo --ui-port 18898` + `curl -s http://127.0.0.1:18898/api/inspect | head -c 120` → JSON; stop it
  - Light live check (no Claude restart): with Claude closed, `declaude run --no-sandbox` starts the app via proxy if the daemon is installed; or skip the launch and report it as manual. Do not force-kill Claude.
- [ ] **Step 3: Commit** `git add README.md && git commit -m "docs: macOS support and limits"`

## Self-review notes

- Spec coverage: procmap (Task 6), sandbox semantics/CLI fail-fast (Task 8, 2), hide defaults (no policy change; Task 2/7), install dispatch & Python pin (Task 14), guard checks/demo (Task 9, 11), sensitive paths incl. Keychains (Task 5), target 14+ (Task 10), SwiftUI pages (10–13), tests/docs (1, 15).
- Linux code is only touched where a darwin branch is added (`manage.py`, `daemon.py`, `cli.py`, `procmap.py`, `demo.py`, `install.sh`), plus new files.
