<p align="center"><img src="assets/icon-256.png" width="112" alt="DeClaude"></p>

<h1 align="center">DeClaude</h1>
<p align="center"><b>Anti-spy for Claude Desktop.</b><br>Use Claude Code safely on your Linux desktop.</p>

<p align="center"><img src="docs/screenshots/overview.png" width="860" alt="DeClaude home: protection status and recommendations"></p>

If you run Claude Desktop and Claude Code all day, you are giving a large process tree your user's full permissions:
dozens of processes, MCP servers, hooks, a paired browser, your SSH agent, and a steady stream of connections out.
DeClaude shows you exactly what that is, what it costs in CPU and RAM, and lets you block it. It is a native
Linux app, not a browser tab and not another Electron app.

> Independent project. Not affiliated with or endorsed by Anthropic. "Claude" is a trademark of Anthropic.
> DeClaude makes behaviour visible and enforceable on your own machine. It does not claim to prove anyone's intent.

## Find your way around

Open DeClaude and start on **Home**. It says whether Claude is protected and lists what is worth doing, most important first, in plain words. Each card says what its button will change, and you can snooze any of them.

| Section | Tabs | Use it to |
|---|---|---|
| **Home** | Overview | See if Claude is protected and follow the recommendations |
| **Activity** | Usage & limits, Sessions, Processes | See what Claude is doing and what it costs you |
| **Protect** | Network, Firewall & identity, Ownership & privacy | Block what you do not want, keep your work yours |
| **Control** | Permissions, Instructions, Extensions | Change what Claude may do and how it behaves |
| **Audit** | Findings, What Claude can reach, Memory & caches | Look at everything it can touch and keeps |

`Ctrl+1` to `Ctrl+5` jump between sections. Every page has an (i) next to its title that explains it in plain words, and the jargon (bypass mode, MCP, hooks, tokens, output styles) has its own (i). Rarely needed settings sit behind **Show advanced settings** on the Permissions tab.

## What you get

**See it**
- Every process Claude runs, with real CPU (sampled deltas, not lifetime averages) and real memory (PSS), grouped by role: desktop main, renderers, agent sessions, MCP servers, tool calls.
- What it can touch: folders agents work in, tool permissions, auto-run hooks, MCP servers and which secrets they are handed, browser pairing, native messaging hosts, open ports, SSH agent exposure.
- Where it connects: every host, grouped by capability, attributed to the process that made the connection.

**Understand your usage**
- **Usage and limits.** Your plan, tokens over the last 5 hours, 24 hours, 7 days and 30 days, a 30-day chart, usage by model and by project, and every plan limit you hit with when it reset. It is read from what Claude Code records on disk. Your *current* percent used is not stored locally, so it is never invented.

**Manage it** (things Claude gives you no screen for)
- **Sessions.** Live agent sessions with pause, resume, end, and a copyable `claude --resume` command. History across every project, with transcripts you can trash singly or by age.
- **Processes.** Pause, resume, lower the priority of, or end any process in Claude's tree. Freeze all of Claude instantly with nothing lost. Cap its memory and CPU as one unit. End leftover MCP servers whose session is gone.
- **Permissions.** Claude Desktop's *internal* settings in one place (bypass-permissions opt-in, browser pairing, scheduled tasks, web search, remote-control folders, preview-browser origins) and Claude Code's rules (deny presets for secrets, shell network access and destructive commands; block bypass mode; disable hooks; deny individual MCP servers; revoke project pre-approvals). Every edit is backed up and undoable.
- **Instructions.** Global and per-project `CLAUDE.md` (managed blocks that never touch what you wrote, plus a full editor), and output styles, the saved layer that changes Claude Code's system prompt.
- **Extensions.** Switch skills off without deleting them (`skillOverrides`), enable or disable plugins, add and remove MCP servers through Claude's own `claude mcp` command.
- **Brain and caches.** Memory files agents read at session start (view, trash), prompt and edit history, and the app's caches, logs and crash dumps, with sizes, what each is, and whether it is recoverable.

**Own your work**
- **Ownership.** Remove the `Co-Authored-By` trailer and PR credit Claude Code adds by default, and find where it already did: your last 500 commits in each project repository, counted. Install a `commit-msg` guard per repo that strips credit lines and still runs your own hook. A project's own settings file can override the global setting; DeClaude flags those. Privacy switches for telemetry, nonessential traffic, WebFetch, auto memory and transcript retention.

**Block it**
- One switch per network capability (proxy, both platforms).
- *(Linux)* A per-app firewall drops everything that does not go through the guard proxy.
- *(Linux)* Claude sees a fake machine ID and hostname, and empty folders where your secrets live. On macOS the same
  folder hiding exists only as `declaude run --sandbox` (deny-read via `sandbox-exec`, with Chromium's sandbox off),
  and identity is not faked.

<p align="center">
<img src="docs/screenshots/usage.png" width="430" alt="Usage and limits">
<img src="docs/screenshots/ownership.png" width="430" alt="Ownership">
<img src="docs/screenshots/instructions.png" width="430" alt="Instructions">
<img src="docs/screenshots/extensions.png" width="430" alt="Extensions">
<img src="docs/screenshots/sessions.png" width="430" alt="Sessions">
<img src="docs/screenshots/permissions.png" width="430" alt="Permissions">
</p>

### Who owns what Claude writes

Read from Anthropic's own terms (information, not legal advice; check the terms that apply to your account):

- Consumer terms, effective Oct 8, 2025: *"you retain any right, title, and interest that you have in the Inputs you submit. Subject to your compliance with our Terms, we assign to you all of our right, title, and interest—if any—in Outputs."*
- Commercial terms: *"Anthropic agrees that Customer (a) retains all rights to its Inputs, and (b) owns its Outputs."* Anthropic may not train models on Customer Content from the Services.

A `Co-Authored-By: Claude` trailer is Claude Code's default behaviour, controlled by the `attribution` setting. It is a credit line, not an ownership claim. It can still matter to you: client contracts, provenance policies, and how a repository's history reads.

### How management stays safe

- Nothing irreplaceable is deleted: transcripts, memory files and history go to the system Trash. Only regenerable caches are removed outright, and never through symlinks.
- Every settings edit makes a timestamped backup first, and **Undo** restores it.
- Claude Desktop rewrites its own config while it runs, so edits to it are queued and applied after it has fully closed, during a restart from DeClaude. Cache clears for Desktop work the same way.
- Signals and cgroup writes go only to processes in Claude's own tree, re-checked against the program path to avoid pid reuse. The one privileged write (CPU ceiling) is limited to a short list of files inside Claude's own cgroup.
- The API takes no client-supplied paths except transcripts and known memory files, and only under Claude's own folders.

## Install

`install.sh` detects the OS and installs the matching client; on Linux there is also a `.deb` package.

**Linux:** needs systemd, GTK 4 and **libadwaita 1.5 or newer** (Ubuntu 24.04 and later, Debian 13, Fedora 40 and later), Python 3 with PyGObject, `nft`, `git`, and passwordless `sudo` for the firewall.

**Debian and Ubuntu.** Download the `.deb` from the [latest release](https://github.com/Xer0bit/declaude/releases/latest):

```bash
sudo apt install ./declaude_0.2.0_all.deb
declaude app                      # or open DeClaude from the application menu
```

The window starts its own background service when needed. To start it at every login instead: `systemctl --user enable --now declaude`.
Check the download against `SHA256SUMS` from the same release.

**macOS app.** Build a DMG with `./scripts/build_dmg.sh` (needs the Swift toolchain), open it and drag DeClaude to Applications.
It needs macOS 14+ and Python 3.11+. The daemon is inside the app: opening the app starts it when none is running, and it keeps
running after you quit the app, until you log out. For a login service and the `declaude` command, install from source instead.
The app is ad-hoc signed, not notarized, so another Mac asks you to approve it in System Settings > Privacy & Security.

**From source** (Linux and macOS):

```bash
git clone https://github.com/Xer0bit/declaude && cd declaude
./install.sh          # Linux: per-user install: launcher, login service, "DeClaude" and "Claude (guarded)" in the app menu
                      # macOS: launchd agent + SwiftUI app in ~/Applications/DeClaude.app
declaude app          # Linux GTK app (macOS: open ~/Applications/DeClaude.app)
```

**macOS:** requires macOS 14+, the Swift toolchain (Xcode or Command Line Tools) and Python 3.11+.

Build the Debian package yourself with `./scripts/build-deb.sh` (needs `dpkg-deb` and `fakeroot`).
```

Build the package yourself with `./scripts/build-deb.sh` (needs `dpkg-deb` and `fakeroot`).

Quit Claude Desktop, then start **Claude (guarded)** from the menu, or press *Restart Claude inside the guard* in the app.
Claude is single-instance: a second launch while it is running hands off to the unguarded copy.
Restarting ends its agent sessions (SIGTERM, never forced); their folders are saved to `~/.config/declaude/last-sessions.json`.

Regenerate the screenshots with `scripts/screenshots.sh` (virtual display, demo data). Try it without touching anything real: `declaude --proxy-port 18899 serve --demo --ui-port 18898` and
`DECLAUDE_API=http://127.0.0.1:18898 declaude app` show a fictional setup.

## What it enforces

| Layer | Mechanism |
|---|---|
| Proxy | `--proxy-server` plus `HTTPS_PROXY` / `NODE_USE_ENV_PROXY` into every child. A local CONNECT proxy logs host, owning process and bytes, and blocks by rule. TLS is not decrypted. |
| Firewall | nftables drops every packet from Claude's cgroups except loopback, so anything that ignores the proxy fails closed. The daemon follows Claude's cgroups (Electron re-parents itself into `app-com.anthropic.Claude-<pid>.scope`) and reloads atomically. Raw ports such as SSH are an allowlist, and allowing one also allows DNS. |
| Identity | `unshare` user + mount + uts namespace: fake `/etc/machine-id` and hostname, tmpfs over secret folders. Chromium's own sandbox stays on. |

Why `unshare` and not `bwrap`: on Ubuntu, AppArmor's `unpriv_bwrap` profile denies `CAP_SYS_ADMIN` to everything under bwrap,
so Chromium cannot create its sandbox and aborts. In that sandbox `--no-sandbox` is never used.

**On macOS only the proxy layer is enforced by default.** `declaude run` passes `--proxy-server` and the proxy env vars;
Claude's own Chromium sandbox stays on. There is no nftables equivalent, so the firewall and its port allowlist do not exist,
and there is no fake machine ID or hostname (Claude Desktop reads `IOPlatformUUID` natively). Resource caps and whole-tree
freeze need cgroups; macOS gets per-process pause, renice and end.

Fake identity on macOS is **opt-in**: `declaude run --fake-id` copies Claude Desktop to `~/.config/declaude/Claude-fake.app`,
ad-hoc re-signs it (`ditto` + `codesign --force --deep --sign -`, hardened runtime off), compiles two hook dylibs with `clang`
(`native/fakeid.c` interposes `IORegistryEntryCreateCFProperty("IOPlatformUUID")`, `native/gethost.c` interposes `gethostname`)
and launches the copy with `DYLD_INSERT_LIBRARIES`. The fake UUID persists in `~/.config/declaude/fake-machine-id`; the policy's
`sandbox.machine_id` / `sandbox.hostname` toggles decide which hooks are used. Because the copy's signature is ad-hoc, the
first launch asks for keychain access (one "Always Allow" per Claude version); app auto-updates or a new Claude version
invalidate the copy and it is rebuilt on the next `--fake-id` run. `sysctlbyname("kern.hostname")` is not hooked (Node's
`os.hostname()` uses `gethostname`). Local device id, device-registry row and the attestation key are not changed.

Secret-folder hiding on macOS is **opt-in**: `declaude run --sandbox` wraps Claude in `sandbox-exec` with
`(deny file-read* (subpath …))` for the hidden dirs. That mode also has to pass Electron's `--no-sandbox`, because
Chromium's own seatbelt sandbox cannot initialize inside `sandbox-exec` (verified against Claude Desktop 20.3155.2:
without the flag the GPU process crash-loops). So `--sandbox` trades Chromium's renderer sandbox for folder hiding;
the default launch keeps Chromium's sandbox and does not hide folders.

## Verified on a real machine

Ubuntu 26.04, GNOME/Wayland, Claude Desktop 45.8.2:

- Usage: indexed 6.4 GB of real transcripts in 39 s, then 0.04 s per refresh; repeated usage lines for one streamed message are counted once (a naive sum overcounts by more than 2x); limit retries are grouped into one episode.
- Ownership: the commit guard was tested on real git repositories (strips the trailer and `Generated with` line, runs the repo's own hook afterwards, removes cleanly); MCP add and remove run through the real `claude mcp` CLI under a throwaway HOME.
- Management layer: 79 tests in all (real files, real signals to a real process, a real `gio trash` round trip). Freeze took a busy loop from 100% to 0% CPU and back; a 25% CPU ceiling held it at 26%; a memory ceiling applied. Cache clears never follow symlinks, and every path-traversal or out-of-tree attempt is refused.
- UI wiring: a self-test opens every page and clicks every button, switch, dropdown and entry (confirm dialogs auto-accepted, demo daemon only), checks that all 24 (i) explanations have real text, then does a **real mouse click through the X server** on an (i) button and checks that the popover opens and Escape closes it. No GTK warnings.
- Packaging: `apt` resolves the package's dependencies; the daemon, the GUI and the full UI selftest were run from the **extracted package contents** in a neutral directory (not from the source folder); the maintainer scripts and desktop entries validate; the core logic (usage index, commit guard, audit, settings edits, advice engine) also runs on Python 3.9; the test suite passes in a clean environment with no `~/.claude`, no GTK bindings and no `claude` CLI.
- Recommendations: 13 tests cover every rule, including that a healthy setup shows nothing, that nothing runs a restart or a change without asking, and that snoozed items stay hidden.
- Restarted inside the guard and read back from the live process: proxied, fake machine ID, renderers `Seccomp: 2`, cgroup covered by the kernel rule.
- A shell moved into Claude's real cgroup: direct HTTPS blocked, raw `:5432` blocked, proxied request fine, git over SSH fine; a shell outside the cgroup unaffected.
- Live traffic from the real app: browser-bridge and Datadog log upload attempts refused; API, claude.ai, MCP hosts, GitHub and npm allowed.
- Inspector leak check: 58 real secret values read from live processes and `~/.claude.json`; none appear in its output (names only).
- `python3 -m pytest -q tests`

**macOS (verified on macOS 15.0.1, x86_64, Claude Desktop 20.3155.2):** `install.sh` registers the launchd daemon and builds
the SwiftUI app (`swiftc`, ad-hoc signed); the daemon reads real configuration, transcripts and processes via `libproc`;
`declaude run` launched Claude Desktop through the proxy (7 processes, attributed traffic to `api.anthropic.com`,
`claude.ai`, `api.github.com`, `downloads.claude.ai`; blocked bridge and telemetry hosts through the proxy);
`sandbox-exec` was exercised: without `--no-sandbox` Chromium's sandbox fails to initialize, with `--no-sandbox` the app
runs and the profile denies `~/.docker` reads. Fake-ID hooks were exercised: the hooked native addon's
`readMacPlatformUuid()` returned the fake UUID and the re-signed copy ran with both hooks loaded; the app did not call the
UUID path during idle startup, so fake identity inside sign-in/device-registry flows is unverified. Not yet exercised live: the guarded restart against a running app, and
`declaude run --sandbox` for a full session (the UI has no button for it). The SwiftUI app runs against the demo daemon
and the live daemon; pages were not clicked through.

## Limits

- Usage is what Claude Code and the Code tab of Claude Desktop recorded on this machine. It does not include claude.ai chat, other devices or other accounts, and it cannot show your current percent used.
- Removing credit from existing history rewrites it, so DeClaude only shows you the command. It never runs it.
- `git commit --no-verify` skips the commit guard, and a project's own settings file can override the global attribution setting.

- Edits to Claude Desktop's own config are queued until a restart from DeClaude. That path is unit-tested but was not exercised against a live restart, to avoid ending real sessions again.
- Claude Code rule edits apply immediately; new sessions are guaranteed to pick them up. Enforcement is Claude Code's own.
- A CPU ceiling needs administrator rights because the cpu controller is not delegated to users.
- `Pause` stops the agent process; tool processes it already started keep running. Use *Freeze everything* to stop the whole tree.

- Only hostnames are visible, never encrypted content. Two things on one host (crash reports and chat on claude.ai) cannot be told apart.
- Claude's own permission prompts for apps (files, shell, screen) happen inside Claude and are not intercepted.
- A window of roughly 100-200 ms exists between Claude creating a cgroup and the rule reload.
- Containers started through the Docker daemon run outside Claude's cgroup and are not firewalled.
- Agents inherit `SSH_AUTH_SOCK` and can use keys loaded in your ssh-agent.
- Detached processes an agent starts inside Claude's cgroup (dev servers) are firewalled too. Allow their ports, or start them outside Claude.
- Faking the machine ID makes Claude see a new device.

macOS-specific limits:
- Blocking is proxy-level only: anything that ignores the proxy (or is not launched through the guard) is not blocked. A
  kernel firewall needs a Network Extension with an Apple entitlement, which this project does not ship.
- No CPU/memory caps and no atomic whole-tree freeze: pause, resume, renice and end work per process.
- Fake machine ID / hostname is still off by default; `declaude run --fake-id` opts in with a re-signed copy + hook dylibs
  (one keychain prompt per Claude version, ~730 MB copy, breaks with app updates, `sysctlbyname` hostname not hooked).
  Secret folders are hidden only with `declaude run --sandbox`: `sandbox-exec` (deprecated Apple tooling) denies reads
  instead of mounting empty folders, and that mode disables Chromium's own sandbox (Electron `--no-sandbox`), which cannot
  nest inside `sandbox-exec`. The default guarded launch is proxy-only.
- No `seccomp` column; memory is `phys_footprint`; `stale_binary` is not detected. `~/.ssh` stays off in the hide list by
  default because hiding it breaks git over SSH. Moving files to `~/.Trash` does not support Finder "Put Back".
- Claude Code paths and transcripts are the same as on Linux; Claude Desktop data lives under `~/Library/Application Support/Claude`,
  logs under `~/Library/Logs/Claude`.

## How it works

`declaude serve` is a small daemon (stdlib Python): proxy, event log, an inspector that reads `/proc` (Linux) or `libproc`
(macOS) and Claude's config, and firewall control on Linux. `declaude app` is a GTK4/libadwaita client on Linux; on macOS the
client is a SwiftUI app in `macapp/` (`scripts/build_mac_app.sh` builds it with `swiftc`). Both talk to the same loopback API
(Host-header checked, writes need a custom header). Secret values are never read, only names. `declaude/demo.py` provides the
fictional data used for screenshots (Linux- or macOS-shaped depending on the platform).

MIT licensed.
