"""Icon names that are missing from the stock Adwaita theme render as blank boxes. Keep them out of the source."""
import re
from pathlib import Path

# verified missing from Adwaita on a clean install (they only existed in some desktop themes)
MISSING_IN_ADWAITA = {"utilities-system-monitor-symbolic", "emblem-ok-symbolic", "speedometer-symbolic", "puzzle-piece-symbolic",
                      "extension-symbolic", "emblem-default-symbolic", "process-completed-symbolic", "dialog-ok-symbolic"}


def used_icons():
    out = {}
    for f in Path(__file__).parent.parent.joinpath("declaude").glob("*.py"):
        for m in re.finditer(r'["\']([a-z0-9.\-]+-symbolic)["\']', f.read_text()):
            out.setdefault(m.group(1), set()).add(f.name)
    return out


def test_no_icon_that_adwaita_lacks():
    bad = {k: v for k, v in used_icons().items() if k in MISSING_IN_ADWAITA}
    assert not bad, f"these icons render blank on a stock Adwaita desktop: {bad}"


def test_some_icons_are_used_at_all():
    assert len(used_icons()) > 20          # guards the regex itself against silently matching nothing
