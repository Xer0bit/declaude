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

- **See everything.** Every process Claude runs, with real CPU (sampled deltas, not lifetime averages) and real memory (PSS),
  grouped by role: desktop main, renderers, agent sessions, MCP servers, tool calls.
- **See what it can touch.** Folders agents work in, tool permissions, auto-run hooks, MCP servers and which secrets they are
  handed, browser pairing, native messaging hosts, open ports, SSH agent exposure, data kept on disk.
- **See where it connects.** Every host, grouped by capability (browser bridge, crash reports, connectors, updates, ...),
  attributed to the process that made the connection.
- **Block it.** One switch per capability. A per-app firewall drops everything that does not go through the guard proxy.
- **Mask your machine.** Claude sees a fake machine ID and hostname, and empty folders where your secrets live.

<p align="center">
<img src="docs/screenshots/access.png" width="430" alt="Access">
<img src="docs/screenshots/network.png" width="430" alt="Network">
<img src="docs/screenshots/resources.png" width="430" alt="Resources">
<img src="docs/screenshots/protection.png" width="430" alt="Protection">
</p>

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

- Restarted inside the guard and read back from the live process: proxied, fake machine ID, renderers `Seccomp: 2`, cgroup covered by the kernel rule.
- A shell moved into Claude's real cgroup: direct HTTPS blocked, raw `:5432` blocked, proxied request fine, git over SSH fine; a shell outside the cgroup unaffected.
- Live traffic from the real app: browser-bridge and Datadog log upload attempts refused; API, claude.ai, MCP hosts, GitHub and npm allowed.
- Inspector leak check: 58 real secret values read from live processes and `~/.claude.json`; none appear in its output (names only).
- `python3 -m pytest -q tests`

## Limits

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
