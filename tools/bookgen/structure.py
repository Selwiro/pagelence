"""Freeze unit ranges: paragraph boundaries only, target words by level."""

from __future__ import annotations

from .levels import BAND_HIGH, BAND_LOW
from .paths import word_count


def split_ranges(chapters: list[dict], target: int) -> tuple[dict[str, list[list[int]]], list[dict]]:
    """Return `unitRanges` and a flat list of unit stats.

    Ranges are 1-based, inclusive, per chapter. A paragraph is never split; a
    paragraph heavier than the band top becomes its own unit.
    """
    low, high = target * BAND_LOW, target * BAND_HIGH
    ranges: dict[str, list[list[int]]] = {}
    flat: list[dict] = []

    for chapter in chapters:
        paragraphs = chapter["paragraphs"]
        counts = [word_count(text) for text in paragraphs]
        bounds: list[list[int]] = []
        start = 0
        words = 0
        for index, count in enumerate(counts):
            if words and words >= low and words + count > high:
                bounds.append([start + 1, index])
                flat.append({"chapter": chapter["number"], "start": start + 1, "end": index, "words": words})
                start, words = index, 0
            words += count
        if start < len(paragraphs):
            bounds.append([start + 1, len(paragraphs)])
            flat.append({"chapter": chapter["number"], "start": start + 1, "end": len(paragraphs), "words": words})
        ranges[str(chapter["number"])] = bounds

    return ranges, flat


def preview(flat: list[dict], target: int) -> dict:
    words = [item["words"] for item in flat] or [0]
    over = [item for item in flat if item["words"] > target * BAND_HIGH]
    short = [item for item in flat if item["words"] < target * BAND_LOW]
    return {
        "units": len(flat),
        "targetWords": target,
        "minWords": min(words),
        "maxWords": max(words),
        "meanWords": round(sum(words) / len(words)),
        "overBand": len(over),
        "shortUnits": len(short),
        "overBandUnits": over,
    }
