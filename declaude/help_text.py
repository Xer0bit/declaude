"""Plain-English explanations shown in "what is this?" popovers. Written for someone who has never heard the jargon."""
from .ui_common import info_btn

PAGE_HELP = {
    "overview": "A one-screen summary. The top card says whether Claude is protected. Below it, DeClaude lists what it suggests you do, most important first. Each suggestion says what it will change before you press anything.",
    "usage": "How much you have used Claude and which plan limits you hit. The numbers come from records Claude Code keeps on this computer, so they cover this machine only. Your current percent used lives on Claude's servers and is not shown here.",
    "sessions": "Each Claude Code agent that is working right now, plus the history of past ones. You can pause or end a live session, and copy the command that resumes an old one.",
    "resources": "Every program Claude runs on your computer and what it costs in processor time and memory. You can pause, slow down or stop things here, or freeze all of Claude at once.",
    "network": "Every website and service Claude connected to, grouped by purpose. Switch a group off to block it. Learn mode allows new places and shows them to you; Strict blocks anything you have not allowed.",
    "protection": "How DeClaude contains Claude: a proxy that sees its connections, a firewall that stops it going around the proxy, and a disguise for your computer's identity so Claude cannot fingerprint your machine.",
    "ownership": "Keeps your work yours. Stops Claude putting its name on your commits, shows where it already did, and turns off data Claude Code would otherwise send out.",
    "permissions": "What Claude is allowed to do without asking you. Change its rules, switch off risky modes, and see what runs automatically.",
    "instructions": "Rules Claude reads at the start of every session, and the saved style that shapes how it behaves. Use this to tell Claude how you want it to work, in every project or just one.",
    "extensions": "Extra abilities added to Claude: skills, plugins and tool servers. Turn them off without deleting them, or add new ones.",
    "findings": "Everything DeClaude noticed on your system that is worth a look, most serious first. Secret values are never read, only their names.",
    "access": "The folders, tools, browsers and accounts Claude can reach right now, read from its own settings and from the programs running.",
    "brain": "What Claude remembers and keeps on disk: instruction and memory files, saved conversations, caches and logs. Nothing irreplaceable is deleted outright; it goes to the Trash first.",
}

GLOSS = {
    "bypass": "Bypass-permissions mode lets an agent run commands and change files without asking you first. It is useful for trusted automation and risky for everything else.",
    "mode": "Controls how Claude asks before acting. Ask: it asks before every risky step. Accept edits: file changes are allowed without asking, commands still ask. Plan: it only plans and changes nothing.",
    "mcp": "MCP servers are small programs or online services that give Claude extra tools, such as reading a database or talking to GitHub. A local one runs with all of your permissions.",
    "hooks": "Hooks are commands that run automatically before or after Claude uses a tool. They are powerful and invisible unless you look, so it is worth knowing what yours do.",
    "style": "An output style is a saved set of instructions that changes how Claude behaves and writes, for example always concise, or always explaining. It takes effect on your next message.",
    "attribution": "By default Claude Code adds a Co-Authored-By line to commits and a credit line to pull requests. This sets what it adds, including nothing at all.",
    "freeze": "Freezing stops every Claude program instantly and keeps its exact state. Nothing is lost. Switch it off and they continue from the same point.",
    "memcap": "A soft limit on how much memory Claude may use. Past it, Claude slows down and gives memory back. Nothing is killed.",
    "cpucap": "The most processor time all of Claude together may use. 100% is one full core. Needs administrator rights, which DeClaude asks for only here.",
    "skills": "A skill is a saved set of instructions Claude can use for a task. Off hides it from Claude and from the slash menu. The skill's files stay exactly where they are.",
    "retention": "Claude Code deletes saved conversations older than this itself. Shorter means less of your code sitting on disk. The default is 30 days.",
    "tokens": "Tokens are the pieces of text Claude reads and writes. New work is what it actually processed. Re-reading earlier conversation (cached) costs far less, so it is counted separately.",
    "guard": "A tiny program in a repository that removes Claude's credit line from each new commit message, then runs your own hook if you have one. It can be removed at any time.",
    "firewall": "A rule in your computer's firewall that lets Claude connect only through DeClaude's proxy. Anything that tries to go around it is dropped.",
}


def gloss(key):
    return info_btn(GLOSS[key])


def page_help(pid):
    return info_btn(PAGE_HELP[pid])
