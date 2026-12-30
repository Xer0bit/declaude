# DeClaude for macOS — design

Date: 2026-12-30
Status: approved; updated after implementation and live testing (sandbox is opt-in and disables Chromium's sandbox; the app is built with `swiftc`, not SwiftPM)

## Intent

DeClaude's Linux daemon guards Claude Desktop/Claude Code on Linux: proxy-level network rules, an nftables
egress firewall scoped to Claude's cgroups, a namespace sandbox that hides secret folders and fakes machine
identity, an inspector that reads `/proc`, a management layer (sessions, caches, permissions, process control,
resource caps) and a GTK4 client. This port brings the parts that have a real macOS equivalent to macOS 15+
with a native SwiftUI app, while keeping the Linux version intact.

## Goals

- `declaude serve` runs on macOS: proxy, policy, event log, inspector, management, governance, usage, loopback API.
- `declaude run` launches `/Applications/Claude.app/Contents/MacOS/Claude` through the proxy, and optionally
  inside a `sandbox-exec` profile that denies reading the secret folders the Linux version hides.
- A native SwiftUI app in `macapp/` shows the same 13 pages and drives the same loopback API, including demo mode.
- The Linux behaviour is unchanged; shared modules branch on `sys.platform == "darwin"` or pick a
  platform module.

## Non-goals (macOS)

- Kernel-enforced egress firewall (needs Network Extension + Apple entitlement) — proxy-level only.
- cgroup resource caps / whole-tree freeze — pause, renice and end per process via signals only.
- Faking the machine ID / hostname. Recon of Claude.app 20.3155.2: the device registry's `machineId` is an HMAC
  of `readMacPlatformUuid()` (native IOKit read of `IOPlatformUUID`), not `ioreg` output, and device
  attestation uses an enclave key. A PATH shim cannot change it; only dylib injection into a re-signed app
  could, which is out of scope. The policy fields stay for the Linux version; macOS reports them unavailable.
- Notarization / Developer ID signing. The app is built locally and ad-hoc signed (`codesign -s -`).
- Windows, macOS < 14.
- Replacing the Linux app or its install path; both platforms stay in the repo and the installer dispatches.

## Findings that constrain the design

- Host: macOS 15.0.1, Xcode CLI tools with Swift 6.0.3, Python 3.14 at `/usr/local/opt/python@3.14/bin/python3.14`
  (no PyGObject; the GTK app cannot run).
- Claude Desktop 20.3155.2 bundle: main binary `Contents/MacOS/Claude`, helpers under `Contents/Frameworks/`.
  Data root `~/Library/Application Support/Claude` (verified: `Cache`, `Code Cache`, `GPUCache`,
  `GPUPersistentCache`, `DawnGraphiteCache`, `DawnWebGPUCache`, `Crashpad`, `claude_desktop_config.json`,
  `config.json`). Logs `~/Library/Logs/Claude`. Cache dirs `~/Library/Caches/com.anthropic.claudefordesktop*`,
  `~/Library/Caches/claude-cli-nodejs`.
- Claude Code paths are unchanged on macOS: `~/.claude/` (projects, settings, skills, plugins, memory),
  `~/.claude.json`; CLI found by `shutil.which("claude")` (`~/.local/bin/claude` here).
- `sandbox-exec` and `/usr/bin/sandbox-exec` exist. `os.rename()` into `~/.Trash` works from this process even
  though listing `~/.Trash` is TCC-denied; Finder "Put Back" will not work for moved items.
- `/proc` does not exist. Process data comes from `libproc` via `ctypes` (stdlib only).
- Existing tests are pytest; pytest is not installed for the default interpreter (use a project venv).

## Approaches considered

- **A. Proxy-level guard + daemon-served web UI** — smallest, but a browser tab is off-brand.
- **B. A with a native SwiftUI app** — chosen. Same enforcement as A; on macOS the client is a SwiftUI
  executable app bundle (`macapp/`), built with `swiftc` via `scripts/build_mac_app.sh` (SwiftPM's manifest
  link fails with Command Line Tools 6.0.3 on x86_64). The Linux GTK app stays in the repo; platform
  selection is at runtime and at install time, not a fork.
- **C. Network Extension firewall + EndpointSecurity** — rejected for now: requires Apple Developer account,
  approved entitlements, signing and notarization; cannot be completed or tested end-to-end here.

## Architecture

### Platform split

New files, no change to `declaude/policy.py`, `proxy.py`, `events.py`, `server.py`, `demo.py` beyond macOS paths
in `demo.py` if it hardcodes Linux ones:

- `declaude/macos.py` — paths (app bundle, data/log/cache roots), launch command + env, `sandbox-exec`
  profile generation, `trash()`, `is_darwin()`.
- `declaude/inspector_mac.py` — same public surface as `inspector.py`: `Sampler` (`.sample()`, `.history`,
  `.last`), `access_snapshot(snap)`, `_disk`, `_read`, `findings(...)`, plus whatever `daemon.py` and
  `manage.py` import from `inspector` (`_read` is used in `daemon.guard_state`).
- `macapp/` SwiftUI app (built with `swiftc`, see below).
- `declaude/procmap.py` gains a darwin branch (`procmap_mac` logic, same `owner(client_port)` /
  `describe(pid)` pair): socket-inode → pid via libproc fd info, so proxy events stay attributed to a
  process. Linux path untouched.
- `install.sh` keeps its name and detects the OS: `uname -s` = `Linux` → the existing install steps (moved
  into a Linux function); `Darwin` → build the Swift app, copy to `~/Applications/DeClaude.app`, write the
  `declaude` wrapper and `~/Library/LaunchAgents/dev.declaude.daemon.plist` using the Python interpreter
  that ran the installer (`command -v python3`), then `launchctl bootstrap gui/$UID …` to start it.
  `scripts/build_mac_app.sh` does the build only and is called by the Darwin branch.

`daemon.py` selects `inspector_mac` when `sys.platform == "darwin"` and does not start `_fw_watch` on macOS:
`firewall_status()` returns `{"active": False, "available": False, "reason": "not available on macOS"}`,
`firewall_action()` / `set_fw_port` raise `ValueError("firewall is not available on macOS")`.
`scope` actions in `manage_do` (`scope_control`) raise the same; `scope_state()` is not called on macOS.

### Inspector on macOS (`inspector_mac.py`)

Port the snapshot schema exactly (`ts`, `procs[]` with `pid, ppid, role, why, exe, cmd, stale_binary, state,
cpu, pss_mb, threads, cpu_time_s, age_s, cwd, seccomp, nonewprivs, origin`, totals; `history` tuples).

- Process enumeration: `libproc` `proc_listallpids`, `proc_pidinfo(PROC_PIDTBSDINFO)`,
  `proc_pidinfo(PROC_PIDTASKALLINFO)` / `proc_pid_rusage` for CPU time (`ri_user_time + ri_system_time`,
  ns) and memory (`ri_phys_footprint`, bytes → MB), `proc_pidpath` for exe, `sysctl KERN_PROCARGS2` for argv,
  `proc_pidinfo(PROC_PIDVNODEPATHINFO)` for cwd.
- Tree roots: main app executable `…/Claude.app/Contents/MacOS/Claude` (path resolved from
  `DECLAUDE_CLAUDE_APP`, default `/Applications/Claude.app`), Claude Code binaries, then ppid walk like Linux.
- Roles: same role names; helper executables under `Contents/Frameworks/` are `renderer` / `gpu` / `utility`
  Electron helpers (reuse `--type=` heuristics); `seccomp` field is `"0"` except Electron renderers, where it
  reports `"2"` if `sandbox-exec` is not in play; simpler acceptable mapping: report `"?"` when unknown.
  Findings copy in `inspector_mac.py` is macOS-worded (no `/proc/...` `src` strings; `libproc`/`sandbox-exec`).
- Access snapshot: same keys as Linux `access_snapshot`:
  `perm`, `mcp`, `desktop`, `listening`, `sensitive_open`, `env_exposure`, `persistence`, `disk`, `findings`.
  - `mcp`/`perm` read `~/.claude.json`, `~/.claude/settings.json`, project `.claude/settings.local.json`.
  - `desktop` reads `~/Library/Application Support/Claude/claude_desktop_config.json` and native-messaging
    host dirs under `~/Library/Application Support/{Claude,Google/Chrome,Chromium}/NativeMessagingHosts`.
  - `listening`: `libproc` open sockets (`PROC_PIDLISTFDS` + `PROC_PIDFDSOCKETINFO`) for the Claude pids.
  - `sensitive_open`: same socket/vnode fd walk, matching the same sensitive paths as Linux
    (`.ssh`, `.aws`, `.gnupg`, `.netrc`, keychain dirs are not included).
  - `env_exposure`: secret-looking env var *names* from `KERN_PROCARGS2`, never values.
  - `persistence`: `~/Library/LaunchAgents/*laude*.plist`, `~/Library/Application Support/Claude` autostart
    entries if any.
  - `disk`: same registry with macOS paths; sizes via `os.scandir` (same 20 s budget pattern).
- Sensitive directory hide list (policy `sandbox.hide`) defaults stay the same: `.gnupg`, `.aws`,
  `.config/gcloud`, `.azure`, `.ssh`.

### Launching guarded (`macos.py`)

`declaude run` (and `restart_claude`) builds:

- env: `HTTP_PROXY`, `HTTPS_PROXY`, `http_proxy`, `https_proxy`, `ALL_PROXY` = `http://127.0.0.1:<proxy_port>`,
  `NO_PROXY`/`no_proxy` = `localhost,127.0.0.1,::1`, `NODE_USE_ENV_PROXY=1`.
- argv: `<Claude binary> [--no-sandbox] --proxy-server=http://127.0.0.1:<port> --proxy-bypass-list=<-loopback>`
  + extra args (`--no-sandbox` only in sandbox mode, see below).
- with sandbox on: `["/usr/bin/sandbox-exec", "-f", <profile>, …]`. Profile: `(version 1) (allow default)` plus
  `(deny file-read* (subpath "<abs hidden dir>"))` for each enabled hide dir that exists. Profile written to
  `CONF_DIR/sandbox-claude.sb` (0600) on each launch.
- Sandbox semantics on macOS (revised after live test): `declaude run` is **proxy-only by default**; `--sandbox`
  opts into `sandbox-exec` plus Electron `--no-sandbox`. Chromium's seatbelt sandbox cannot initialize inside
  `sandbox-exec` (GPU process crash-loop, verified on Claude Desktop 20.3155.2), so the two cannot be active
  together; hiding folders costs Chromium's renderer sandbox. `--no-sandbox` disables the hiding flag. The
  daemon's `restart_claude` launches proxy-only. Linux keeps its existing `--sandbox` opt-in unchanged.
- `launch_guarded`: starts the process `start_new_session=True`, returns the `Popen`; no cgroup/firewall barrier.
  `macos.launch` records `{pid, start, sandboxed}` in `CONF_DIR/last-launch.json` (the `start` from
  `libproc.bsdinfo`), because `sandbox-exec` execs in place and leaves no ancestor process to detect.
- `restart_claude`: write `last-sessions.json`, SIGTERM the desktop main pid, wait until `proc_pidpath` says it
  is gone (up to 12 s), `manage.apply_pending()`, `launch_guarded(...)`. Never force-kill.
- `guard_state` on macOS: `proxied` from argv containing `--proxy-server=…`; `sandboxed` true when the recorded
  last launch has `sandboxed: true` and the same pid and start time as the live desktop main process;
  `fake_machine_id: False`, `in_scope: False`, `firewall_available: False`. The inspector's renderer
  `seccomp` ("2") uses the same record. The app's guard checks on macOS are just proxied + sandboxed.
- `declaude run` fails fast with "daemon is not running (start it with install.sh / launchctl)" if the proxy
  port is not accepting connections; it does not auto-start the daemon.
- Policy defaults stay whoever they are on Linux (`.gnupg .aws .config/gcloud .azure .kube .docker .netrc` on,
  `.ssh` off) on both platforms. `machine_id` / `hostname` toggles stay in policy for Linux; macOS reports
  them unavailable.
- Fake identity on macOS (added after the first live spike): `declaude run --fake-id` copies and ad-hoc re-signs
  Claude.app into `CONF_DIR/Claude-fake.app`, compiles hook dylibs from `native/` with clang (`fakeid.c` interposes
  `IORegistryEntryCreateCFProperty` for `IOPlatformUUID`, `gethost.c` interposes `gethostname`) and injects them with
  `DYLD_INSERT_LIBRARIES`; `DECLAUDE_FAKE_MACHINE_ID` comes from `CONF_DIR/fake-machine-id` and `DECLAUDE_FAKE_HOSTNAME`
  from `--fake-hostname`, gated by the policy `sandbox.machine_id` / `sandbox.hostname` toggles. Costs: one keychain
  "Always Allow" per Claude version, ~730 MB copy, invalidated by app updates, `sysctlbyname` hostname not hooked, local
  device id/registry row/attestation unchanged. `last-launch.json` records `fake_machine_id` / `fake_hostname` flags so
  `guard_state` reports `fake_machine_id` when the live pid/start matches.
- Demo data: `demo.py` presents a macOS-coherent snapshot when `sys.platform == "darwin"` (no firewall, no fake
  machine-id, Library paths); Linux demo unchanged.
- `sensitive_open` on macOS reuses the Linux list with browser profile dirs mapped under
  `~/Library/Application Support/…`, and adds `~/Library/Keychains` as a reported sensitive path (never in
  the default sandbox hide list).
- Deployment target: macOS 14+ (swiftc `-target $(uname -m)-apple-macos14.0`, Info.plist `LSMinimumSystemVersion 14.0`).

### Management and governance on macOS

- Paths: keep `CONF_DIR = ~/.config/declaude` (`DECLAUDE_HOME`) unchanged. `manage.desktop_home()` →
  `~/Library/Application Support/Claude`. `claude_home()`, `claude_json()` unchanged.
- Cache registry (`manage.registry`): same ids/tiers/wording; on macOS `d_logs` points to `~/Library/Logs/Claude`;
  `d_crash` points to the `Crashpad` subdirs that exist; everything else is resolved under `desktop_home()`.
  Verified paths above are present on this machine.
- `trash(path)`: macOS branch moves the path into `~/.Trash/<name>` (on collision `<name> <epoch>`), same
  return/guard behaviour (`_inside` checks stay where they are). If the rename fails (TCC), raise a clear error.
- `proc_action`: same as Linux, but pid-reuse check compares `libproc` exe path to the snapshot's `exe`.
  `scope` controls unavailable (see above).
- `desktop_prefs` / queued prefs / `apply_pending`: work unchanged once `desktop_home()` is fixed.
- `govern.py`: unchanged; `claude_bin()` already falls back to `shutil.which("claude")`. Paths under `~/.claude`
  are identical.
- `usage.py`: unchanged (reads `~/.claude` transcripts).


### SwiftUI app (`macapp/`)

- SwiftUI `@main` App compiled with `swiftc -parse-as-library -O -target $(uname -m)-apple-macos14.0` by
  `scripts/build_mac_app.sh` into `macapp/build/DeClaude.app` with Info.plist (bundle id `dev.declaude.mac`,
  `CFBundleName DeClaude`, `LSMinimumSystemVersion 14.0`, `NSAppTransportSecurity` not needed for 127.0.0.1
  HTTP) and ad-hoc signed. No SwiftPM package.
- `APIClient`: `GET /api/state`, `/api/inspect`, `/api/manage`, `POST /api/manage` with header `X-Guard: 1`.
  v1 polls those every 2 s (events come with `/api/state`); `/api/stream` SSE is not used by v1.
  Base URL `DECLAUDE_API` env or `http://127.0.0.1:8898`.
  Decoding: lightweight `JSONValue`/`[String: Any]`-style accessors or `Codable` structs for the shapes the
  views need — builder's call.
- `NavigationSplitView` sidebar with the 13 pages: Overview, Usage & limits, Sessions, Resources, Findings,
  Access, Permissions, Instructions, Extensions, Ownership, Brain & caches, Network, Protection. Each page
  mirrors the GTK page's controls against the same API actions (`/api/manage` `a` values and `gov` `op`s are
  unchanged). Confirmations for destructive actions; every POST goes through one helper that adds `X-Guard`.
- Firewall controls and resource-cap controls are hidden/disabled on macOS with a one-line "not available on
  macOS" note; Protection shows proxy rules, the sandbox hide list (applied only by `declaude run --sandbox`,
  with the Chromium-sandbox tradeoff stated), and restart inside the guard (proxy-only).
- Demo: works against `declaude serve --demo`; no special code.
- Installer: the Darwin branch of `install.sh` (see Platform split).

### Safety invariants kept

- Loopback API still requires `Host: 127.0.0.1|localhost` and `X-Guard: 1` on POST.
- No client-supplied paths: only registry entries and validated roots.
- Irreplaceable data goes to Trash via rename; regenerable caches emptied in place; never follows symlinks
  (keep existing `_inside` / symlink guards).
- Signals only to pids present in the current Claude tree with a matching executable.
- Secret env values never read; names only. No secret file contents read.

## Tests

- Keep the existing pytest suite passing on macOS (run in a venv with pytest; tests that are Linux-only may be
  skipped with a darwin guard if they cannot apply).
- New `tests/test_macos.py` (skipped off darwin): libproc sampler returns the current process with pid/exe/
  memory; role/tree classification on synthetic process lists; `trash()` moves into `~/.Trash` in a tmp HOME;
  launch command contains proxy args/env and sandbox-exec profile denies each hidden dir; profile path is 0600;
  `desktop_home()` resolves to the Library path (via `DECLAUDE_*` overrides where the env allows).
- Swift app: builds with `scripts/build_mac_app.sh` (`swiftc`); no automated UI tests. Manual smoke against `--demo` and the real daemon.

## Docs

- README: macOS section (requirements: macOS 14+, Xcode CLI tools with Swift, Python 3.11+; build/install;
  what is and is not enforced on macOS); add macOS limits.
- `docs/` screenshot regen stays Linux-only (GTK); SwiftUI screenshots optional.

## Left to the builder

- Exact ctypes struct layouts/constants for `libproc` and `sysctl` on arm64/x86_64, and whether to keep `seccomp`
  as `"?"`/`"0"`/renderer heuristic.
- How much of the GTK UI's visual design to mirror in SwiftUI, and JSON decoding style.
- (Settled after live test) `sandbox-exec` breaks Chromium's own sandbox, so it is opt-in via `declaude run --sandbox`;
  the default guarded launch is proxy-only with Chromium's sandbox on.
