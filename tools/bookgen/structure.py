"""Freeze unit ranges: paragraph boundaries only, target words by level.

Two rules matter for the model budget and the package entry limit:

* a paragraph heavier than the band top becomes its own unit, even when the
  greedy packer would have glued it to a short predecessor;
* the short tail of a chapter is merged back when the merged unit still fits the
  band, so the last unit of every chapter is not a 60-word orphan.
"""

from __future__ import annotations

import json

from .levels import BAND_HIGH, BAND_LOW
from .paths import word_count


def _rebalance(counts: list[int], units: list[tuple[int, int]], low: float, high: float) -> list[tuple[int, int]]:
    def words(unit: tuple[int, int]) -> int:
        return sum(counts[unit[0]:unit[1] + 1])

    changed = True
    while changed and len(units) >= 2:
        changed = False
        # Merge a short last unit into its neighbour when the result stays in band.
        if words(units[-1]) < low:
            merged = (units[-2][0], units[-1][1])
            if words(merged) <= high:
                units[-2:] = [merged]
                changed = True
                continue
        # Move trailing paragraphs forward while both sides stay readable.
        if words(units[-1]) < low and units[-2][1] - units[-2][0] >= 1:
            tail = (units[-2][1], units[-2][1])
            if words(units[-2]) - counts[units[-2][1]] >= low and words(tail) + words(units[-1]) <= high:
                units[-2] = (units[-2][0], units[-2][1] - 1)
                units[-1] = (tail[0], units[-1][1])
                changed = True
    return units


def split_ranges(chapters: list[dict], target: int) -> tuple[dict[str, list[list[int]]], list[dict]]:
    """Return `unitRanges` and a flat list of unit stats.

    Ranges are 1-based, inclusive, per chapter. A paragraph is never split.
    """
    low, high = target * BAND_LOW, target * BAND_HIGH
    ranges: dict[str, list[list[int]]] = {}
    flat: list[dict] = []

    for chapter in chapters:
        paragraphs = chapter["paragraphs"]
        counts = [word_count(text) for text in paragraphs]
        units: list[tuple[int, int]] = []
        start: int | None = None
        words = 0
        for index, count in enumerate(counts):
            if count > high:
                # A single over-long paragraph cannot be split, so it is its own
                # unit instead of dragging its neighbour past the band.
                if start is not None:
                    units.append((start, index - 1))
                    start, words = None, 0
                units.append((index, index))
                continue
            if start is None:
                start, words = index, count
                continue
            if words + count > high:
                units.append((start, index - 1))
                start, words = index, count
                continue
            words += count
            if words >= target:
                units.append((start, index))
                start, words = None, 0
        if start is not None and start < len(paragraphs):
            units.append((start, len(paragraphs) - 1))

        units = _rebalance(counts, units, low, high)
        bounds: list[list[int]] = []
        for begin, end in units:
            bounds.append([begin + 1, end + 1])
            flat.append({
                "chapter": chapter["number"],
                "start": begin + 1,
                "end": end + 1,
                "words": sum(counts[begin:end + 1]),
            })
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


#: Per-sentence JSON in `book.json`: keys, quotes and a Chinese translation.
#: A rough figure is enough: the goal is to warn *before* the model runs, and the
#: real size is checked again on the finished bytes.
_SENTENCE_OVERHEAD = 64
_QUIZ_BYTES_PER_UNIT = 480
_GRAMMAR_BYTES_PER_UNIT = 320
_HINT_BYTES = 140


def estimate_sizes(chapters: list[dict], ranges: dict[str, list[list[int]]],
                   content_mode: str = "complete") -> dict:
    """Estimate the finished `book.json` before any model call."""
    per_unit = []
    readable = 0
    complete = 0
    for chapter in chapters:
        bounds = ranges.get(str(chapter["number"])) or []
        paragraphs = chapter["paragraphs"]
        for begin, end in bounds:
            texts = paragraphs[begin - 1:end]
            words = sum(word_count(text) for text in texts)
            # Skeleton JSON: id, text, chapter/unit wrappers.
            skeleton = 120 + sum(len(text.encode("utf-8")) + 80 for text in texts)
            # Full edition: one zh per sentence plus quiz/grammar/hints.
            translations = sum(
                len(text) * 2 + _SENTENCE_OVERHEAD for text in texts
            )
            full = skeleton + translations + _QUIZ_BYTES_PER_UNIT + _GRAMMAR_BYTES_PER_UNIT
            readable += skeleton
            complete += full
            per_unit.append({
                "chapter": chapter["number"],
                "start": begin,
                "end": end,
                "words": words,
                "estimatedReadableBytes": skeleton,
                "estimatedCompleteBytes": full,
            })
    largest = sorted(per_unit, key=lambda item: -item["estimatedCompleteBytes"])[:5]
    return {
        "contentMode": content_mode,
        "estimatedReadableBytes": readable,
        "estimatedCompleteBytes": complete,
        "entryLimitBytes": 6 * 1024 * 1024,
        "packageLimitBytes": 8 * 1024 * 1024,
        "overEntryLimit": (complete if content_mode == "complete" else readable) > 6 * 1024 * 1024,
        "largestUnits": largest,
    }
