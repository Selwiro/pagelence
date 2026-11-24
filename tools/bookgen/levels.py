"""Unit size by CEFR level.

The target is a reading-time budget, not a hard limit: about five minutes at an
assumed 40 (A1) to 90 (C2) words per minute. The shipped books anchor A2 at 250
and B1 at 280; both stay frozen, new books get the defaults below unless the
project overrides `unitTargetWords` in `meta.json`.
"""

from __future__ import annotations

from .paths import CEFR_LEVELS

UNIT_TARGET_WORDS = {
    "A1": 200,
    "A2": 250,
    "B1": 300,
    "B2": 350,
    "C1": 400,
    "C2": 450,
}

#: A unit may drift this far around the target before the splitter forces a cut.
BAND_LOW = 0.85
BAND_HIGH = 1.15


def target_words(level: str, override: int | None = None) -> int:
    if override is not None:
        if override < 50:
            raise ValueError("unitTargetWords must be at least 50")
        return override
    if level not in UNIT_TARGET_WORDS:
        raise ValueError(f"level must be one of {sorted(CEFR_LEVELS)}")
    return UNIT_TARGET_WORDS[level]


def band(target: int) -> tuple[float, float]:
    return target * BAND_LOW, target * BAND_HIGH
