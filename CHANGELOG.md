# Changelog

## 0.2.0

First public release.

### See
- Every process Claude runs, with real CPU and memory (shared memory counted once), grouped by role.
- What Claude can reach: folders, tool permissions, hooks, MCP servers and the *names* of secrets they are handed (values are never read), browser pairing, open ports.
- Every host it connects to, grouped by purpose and attributed to the process that connected.
- **Usage and limits**: token use over 5 hours, 24 hours, 7 days and 30 days, by model and project, and every plan limit you hit with its reset time. Read from Claude Code's own transcripts, deduplicated per message, indexed incrementally.

### Control
- **Home** lists plain-English recommendations with one-press fixes. Each says what it will change; any can be snoozed; "Apply all" lets you choose.
- **Sessions**: pause, resume or end live agent sessions, copy a resume command, trash old transcripts by age.
- **Processes**: pause, resume, lower the priority of or end any process in Claude's tree; freeze all of Claude; cap its memory and CPU; end leftover MCP servers.
- **Permissions**: Claude Desktop's internal settings (bypass-permissions opt-in, browser pairing, scheduled tasks, web search, remote-control folders, preview origins) and Claude Code's rules, with deny presets, undo, and a switch that blocks bypass mode.
- **Instructions**: global and per-project `CLAUDE.md` with managed blocks that never touch what you wrote, and output styles.
- **Extensions**: switch skills off without deleting them, enable or disable plugins, add and remove MCP servers through `claude mcp`.
- **Memory and caches**: memory files, prompt and edit history, caches, logs and crash dumps. Anything irreplaceable goes to the Trash first.

### Protect
- A per-app proxy and an nftables egress firewall that follows Claude's cgroups, plus a masked machine identity.
- **Ownership and privacy**: remove the `Co-Authored-By` trailer and pull request credit Claude Code adds by default, count where it already appears in your commits, and install a per-repository `commit-msg` guard that strips it and still runs your own hook. Repositories whose hooks live inside the project (husky and similar) are skipped, never modified. Telemetry, nonessential traffic, WebFetch, auto memory and transcript retention switches.

### Ease of use
- Five sections (Home, Activity, Protect, Control, Audit) with related pages as tabs, `Ctrl+1` to `Ctrl+5`.
- An (i) explanation next to every page title and each piece of jargon.
- Advanced settings behind one switch. Scroll position kept across refreshes; no rebuild while you type.

### Packaging
- `.deb` for Debian and Ubuntu, source tarball, `install.sh` for a per-user install, `declaude --version`, and `declaude run` starts the daemon itself when it is not running.

### Fixed along the way
- Backups of two projects' settings files no longer share one undo history.
- A project rooted at your home folder is no longer reported as overriding your own global settings.
- The commit guard never writes into a hooks folder that belongs to the project.
- Repeated usage lines for one streamed message are counted once (a plain sum overcounted by more than 2x).

### Known limits
- Linux only; developed and tested on Ubuntu with Wayland, libadwaita 1.5 or newer required.
- Usage covers Claude Code and the Code tab of Claude Desktop on this machine. Your current percent used is not stored locally, so it is not shown.
- Removing credit from existing history is never done for you; only the command is shown.
- Changes to Claude Desktop's own config are queued until a restart from DeClaude, because the app rewrites that file while it runs. That path is unit-tested but was not exercised against a live restart.
- Independent project, not affiliated with Anthropic.

## 0.1.0

Internal prototype: proxy, firewall, inspector and the first native window.
