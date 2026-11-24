"""Locate the content root for both repository and portable-kit layouts.

In the repository `content.py` lives in `tools/lib/`, so the root is two levels
up. In a portable kit it lives in `lib/`, one level below the kit root. Rather
than guessing from depth, pick the first ancestor that actually has a
`content/` directory.
"""

from __future__ import annotations

from pathlib import Path


def repository_root(module_file: str) -> Path:
    here = Path(module_file).resolve()
    for candidate in (here.parents[2], here.parents[1]):
        if (candidate / "content").is_dir():
            return candidate
    return here.parents[2]
