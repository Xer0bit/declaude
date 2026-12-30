<p align="center"><img src="assets/icon-256.png" width="112" alt="DeClaude"></p>

<h1 align="center">DeClaude</h1>
<p align="center"><b>Anti-spy for Claude Desktop.</b><br>Use Claude Code safely on your Linux desktop.</p>

<p align="center"><img src="docs/screenshots/overview.png" width="860" alt="DeClaude overview"></p>

If you run Claude Desktop and Claude Code all day, you are giving a large process tree your user's full permissions:
dozens of processes, MCP servers, hooks, a paired browser, your SSH agent, and a steady stream of connections out.
DeClaude shows you exactly what that is, what it costs in CPU and RAM, and lets you block it. It is a native
Linux app, not a browser tab and not another Electron app.

> Independent project. Not affiliated with or endorsed by Anthropic. "Claude" is a trademark of Anthropic.
> DeClaude makes behaviour visible and enforceable on your own machine. It does not claim to prove anyone's intent.

## What you get

**See it**
- Every process Claude runs, with real CPU (sampled deltas, not lifetime averages) and real memory (PSS), grouped by role: desktop main, renderers, agent sessions, MCP servers, tool calls.
- What it can touch: folders agents work in, tool permissions, auto-run hooks, MCP servers and which secrets they are handed, browser pairing, native messaging hosts, open ports, SSH agent exposure.
- Where it connects: every host, grouped by capability, attributed to the process that made the connection.

**Manage it** (things Claude gives you no screen for)
- **Sessions.** Live agent sessions with pause, resume, end, and a copyable `claude --resume` command. History across every project, with transcripts you can trash singly or by age.
- **Processes.** Pause, resume, lower the priority of, or end any process in Claude's tree. Freeze all of Claude instantly with nothing lost. Cap its memory and CPU as one unit. End leftover MCP servers whose session is gone.
- **Permissions.** Claude Desktop's *internal* settings in one place (bypass-permissions opt-in, browser pairing, scheduled tasks, web search, remote-control folders, preview-browser origins) and Claude Code's rules (deny presets for secrets, shell network access and destructive commands; block bypass mode; disable hooks; deny individual MCP servers; revoke project pre-approvals). Every edit is backed up and undoable.
- **Brain and caches.** Memory files agents read at session start (view, trash), prompt and edit history, and the app's caches, logs and crash dumps, with sizes, what each is, and whether it is recoverable.

**Block it**
- One switch per network capability. A per-app firewall drops everything that does not go through the guard proxy.
- Claude sees a fake machine ID and hostname, and empty folders where your secrets live.

<p align="center">
<img src="docs/screenshots/sessions.png" width="430" alt="Sessions">
<img src="docs/screenshots/permissions.png" width="430" alt="Permissions">
<img src="docs/screenshots/brain.png" width="430" alt="Brain and caches">
<img src="docs/screenshots/resources.png" width="430" alt="Resources">
<img src="docs/screenshots/access.png" width="430" alt="Access">
<img src="docs/screenshots/protection.png" width="430" alt="Protection">
</p>

### How management stays safe

- Nothing irreplaceable is deleted: transcripts, memory files and history go to the system Trash. Only regenerable caches are removed outright, and never through symlinks.
- Every settings edit makes a timestamped backup first, and **Undo** restores it.
- Claude Desktop rewrites its own config while it runs, so edits to it are queued and applied after it has fully closed, during a restart from DeClaude. Cache clears for Desktop work the same way.
- Signals and cgroup writes go only to processes in Claude's own tree, re-checked against the program path to avoid pid reuse. The one privileged write (CPU ceiling) is limited to a short list of files inside Claude's own cgroup.
- The API takes no client-supplied paths except transcripts and known memory files, and only under Claude's own folders.

## Install

Requires Linux with systemd, GTK 4 and libadwaita via system PyGObject, `nft`, and passwordless `sudo` (for the firewall).

```bash
git clone https://github.com/Xer0bit/declaude && cd declaude
./install.sh          # daemon as a login service; "DeClaude" and "Claude (guarded)" in the app menu
declaude app          # or open DeClaude from the menu
```

Quit Claude Desktop, then start **Claude (guarded)** from the menu, or press *Restart Claude inside the guard* in the app.
Claude is single-instance: a second launch while it is running hands off to the unguarded copy.
Restarting ends its agent sessions (SIGTERM, never forced); their folders are saved to `~/.config/declaude/last-sessions.json`.

Try it without touching anything real: `declaude --proxy-port 18899 serve --demo --ui-port 18898` and
`DECLAUDE_API=http://127.0.0.1:18898 declaude app` show a fictional setup.

## What it enforces

| Layer | Mechanism |
|---|---|
| Proxy | `--proxy-server` plus `HTTPS_PROXY` / `NODE_USE_ENV_PROXY` into every child. A local CONNECT proxy logs host, owning process and bytes, and blocks by rule. TLS is not decrypted. |
| Firewall | nftables drops every packet from Claude's cgroups except loopback, so anything that ignores the proxy fails closed. The daemon follows Claude's cgroups (Electron re-parents itself into `app-com.anthropic.Claude-<pid>.scope`) and reloads atomically. Raw ports such as SSH are an allowlist, and allowing one also allows DNS. |
| Identity | `unshare` user + mount + uts namespace: fake `/etc/machine-id` and hostname, tmpfs over secret folders. Chromium's own sandbox stays on. |

Why `unshare` and not `bwrap`: on Ubuntu, AppArmor's `unpriv_bwrap` profile denies `CAP_SYS_ADMIN` to everything under bwrap,
so Chromium cannot create its sandbox and aborts. `--no-sandbox` is never used.

## Verified on a real machine

Ubuntu 26.04, GNOME/Wayland, Claude Desktop 45.8.2:

- Management layer: 28 tests (real files, real signals to a real process, a real `gio trash` round trip). Freeze took a busy loop from 100% to 0% CPU and back; a 25% CPU ceiling held it at 26%; a memory ceiling applied. Cache clears never follow symlinks, and every path-traversal or out-of-tree attempt is refused.
- UI wiring: a self-test opens every page and clicks every button, switch, dropdown and entry (confirm dialogs auto-accepted, against the demo daemon only) with no errors.
- Restarted inside the guard and read back from the live process: proxied, fake machine ID, renderers `Seccomp: 2`, cgroup covered by the kernel rule.
- A shell moved into Claude's real cgroup: direct HTTPS blocked, raw `:5432` blocked, proxied request fine, git over SSH fine; a shell outside the cgroup unaffected.
- Live traffic from the real app: browser-bridge and Datadog log upload attempts refused; API, claude.ai, MCP hosts, GitHub and npm allowed.
- Inspector leak check: 58 real secret values read from live processes and `~/.claude.json`; none appear in its output (names only).
- `python3 -m pytest -q tests`

## Limits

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
- Linux only. Developed and tested on Ubuntu with Wayland.

## How it works

`declaude serve` is a small daemon (stdlib Python): proxy, event log, an inspector that reads `/proc` and Claude's config, and
firewall control. `declaude app` is a GTK4/libadwaita client over the daemon's loopback API (Host-header checked, writes need a
custom header). Secret values are never read, only names. `declaude/demo.py` provides the fictional data used for screenshots.

MIT licensed.
