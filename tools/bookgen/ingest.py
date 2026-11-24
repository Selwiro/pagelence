"""Text cleanup, chapter detection and paragraph rebuilding.

Scope is intentionally narrow: English prose from a `.txt`/`.md` file or a
pasted block. EPUB, PDF and arbitrary HTML are out of scope for M1; a chapter
that cannot be detected becomes one unnumbered chapter and the report says so.
"""

from __future__ import annotations

import re

from .paths import word_count

_START = re.compile(r"^\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG.*$", re.I | re.M)
_END = re.compile(r"^\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG.*$", re.I | re.M)
_HEADING = re.compile(
    r"^(?:CHAPTER|Chapter|BOOK|Book|PART|Part)\s+"
    r"(?:[IVXLCDM]+|\d+|[A-Za-z]+)\b[.:]?\s*(.*)$"
)
_PAGE_NUMBER = re.compile(r"^\d{1,4}$")
_SEPARATOR = re.compile(r"^[*=_~—\-–\s]{3,}$")
_ILLUSTRATION = re.compile(r"^\[(?:Illustration|Image|插图)[^\]]*\]?.*$", re.I)


def clean_text(raw: str) -> str:
    """Normalise line endings and whitespace without touching spelling."""
    text = raw.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ").replace("\u3000", " ")
    text = text.replace("\t", " ")
    lines = []
    for line in text.split("\n"):
        line = re.sub(r"[ ]{2,}", " ", line).strip()
        lines.append(line)
    return "\n".join(lines)


def strip_gutenberg(text: str) -> str:
    start = _START.search(text)
    if start:
        text = text[start.end():]
    end = _END.search(text)
    if end:
        text = text[:end.start()]
    return text.strip("\n")


def _heading(line: str) -> tuple[bool, str]:
    if len(line) > 90 or word_count(line) > 16:
        return False, ""
    match = _HEADING.match(line)
    if not match:
        return False, ""
    return True, (match.group(1) or "").strip(" .:—-")


def _paragraph(lines: list[str]) -> str:
    kept = []
    for line in lines:
        if not line:
            continue
        if _ILLUSTRATION.match(line):
            continue
        if _PAGE_NUMBER.match(line) or _SEPARATOR.match(line):
            continue
        kept.append(line)
    return " ".join(kept).strip()


def _blocks(text: str) -> list[list[str]]:
    blocks = []
    for raw in re.split(r"\n\s*\n", text):
        lines = [line for line in raw.split("\n") if line.strip()]
        if lines:
            blocks.append(lines)
    return blocks


def _items(text: str) -> list[tuple[str, str]]:
    """Turn blocks into heading/paragraph items, splitting heading+title blocks."""
    items: list[tuple[str, str]] = []
    for block in _blocks(text):
        is_heading, title = _heading(block[0])
        if is_heading:
            rest = block[1:]
            if rest and len(rest) <= 2 and word_count(" ".join(rest)) <= 14 and not title:
                title = " ".join(rest).strip(" .:—-")
                rest = []
            items.append(("heading", title))
            body = _paragraph(rest)
            if body:
                items.append(("para", body))
            continue
        body = _paragraph(block)
        if body and word_count(body) >= 1:
            items.append(("para", body))
    return items


def detect_chapters(text: str) -> list[dict]:
    """Return chapters with English titles and rebuilt paragraphs.

    Raises ValueError when the text has no usable paragraph.
    """
    items = _items(text)
    if not items:
        raise ValueError("no readable paragraphs found")

    chapters: list[dict] = []
    current: dict | None = None
    leading: list[str] = []

    index = 0
    while index < len(items):
        kind, value = items[index]
        if kind == "heading":
            title = value
            if not title and index + 1 < len(items) and items[index + 1][0] == "para":
                candidate = items[index + 1][1]
                if word_count(candidate) <= 14 and len(candidate) <= 100:
                    title = candidate
                    index += 1
            current = {"titleEn": title, "paragraphs": []}
            chapters.append(current)
        else:
            if current is None:
                leading.append(value)
            else:
                current["paragraphs"].append(value)
        index += 1

    result: list[dict] = []
    if leading:
        words = sum(word_count(p) for p in leading)
        if words >= 60:
            result.append({
                "number": 1,
                "title": {"zh": "前言", "en": "Front Matter"},
                "unnumbered": True,
                "paragraphs": leading,
            })
        # Short front matter (title page, dedication) is dropped on purpose.

    for chapter in chapters:
        paragraphs = [p for p in chapter["paragraphs"] if p]
        if not paragraphs:
            continue
        number = len(result) + 1
        en = chapter["titleEn"] or f"Chapter {number}"
        result.append({
            "number": number,
            "title": {"zh": f"第 {number} 章", "en": en},
            "paragraphs": paragraphs,
        })

    if not result:
        result.append({
            "number": 1,
            "title": {"zh": "正文", "en": "Text"},
            "unnumbered": True,
            "paragraphs": [p for kind, p in items if kind == "para"],
        })

    # Chapters must carry at least one paragraph; drop empty detected headings.
    result = [chapter for chapter in result if chapter["paragraphs"]]
    for position, chapter in enumerate(result, start=1):
        chapter["number"] = position
        chapter["title"]["zh"] = f"第 {position} 章" if not chapter.get("unnumbered") else chapter["title"]["zh"]
    if not result:
        raise ValueError("no readable paragraphs found")
    return result


def prepare(raw: str) -> str:
    return strip_gutenberg(clean_text(raw))
