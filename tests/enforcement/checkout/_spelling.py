from __future__ import annotations

import os
from pathlib import Path


def also_found_as(stored: Path, found: Path) -> None:
    """
    Args:
        stored: a file or link that is there.
        found: another spelling of its name; it leads to the same file
            afterwards, as a filesystem does that treats both names alike.
    """
    if not os.path.lexists(found):
        os.link(stored, found, follow_symlinks=False)
