"""Text cleanup, chapter detection and paragraph rebuilding.

The pipeline is split into named steps so the report can say what was kept and
what was dropped:

1. `clean_text` normalises line endings and whitespace without touching words;
2. `strip_gutenberg` removes the Project Gutenberg header/footer;
3. `strip_table_of_contents` removes a contents list that is not body text;
4. `detect_chapters` turns headings and paragraph blocks into chapters.

Scope is still deliberately narrow: English prose from `.txt`/`.md` or a pasted
block, plus EPUB through `epub.py`. A short paragraph right after a heading is
kept as body unless it really looks like a title, and Markdown `#` headings are
chapter headings, not prose.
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
_MARKDOWN_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_PAGE_NUMBER = re.compile(r"^\d{1,4}$")
_SEPARATOR = re.compile(r"^[*=_~—\-–\s]{3,}$")
_ILLUSTRATION = re.compile(r"^\[(?:Illustration|Image|插图)[^\]]*\]?.*$", re.I)
_TOC_MARKER = re.compile(
    r"^(?:contents|table of contents|contents page|目录|目錄)\s*[:：]?$", re.I
)
_TOC_ENTRY = re.compile(
    r"^(?:(?:chapter|book|part)\s+)?(?:[IVXLCDM]+|\d+|[A-Za-z]+)\b[.:)\-—]\s*\S", re.I
)
_TOC_NUMBERED = re.compile(r"^\d{1,3}[.)]\s+\S")
_PAGE_TAIL = re.compile(r"(?:[.\s·…]{2,}|\s{2,})\d{1,4}\s*$")
_APPENDIX = re.compile(
    r"^(?:appendix|appendices|notes|endnotes|afterword|postscript|glossary|index)\b", re.I
)
_SENTENCE_END = ".!?…\"”’"
_TITLE_FUNCTION_WORDS = {
    "the", "a", "an", "of", "in", "on", "at", "to", "for", "and", "or", "but",
    "nor", "by", "with", "from", "as", "is", "was", "were", "be", "been",
    "being", "it", "its", "he", "she", "they", "his", "her", "their", "this",
    "that", "these", "those", "you", "i", "we", "not", "no", "had", "has",
    "have", "do", "does", "did", "will", "would", "can", "could", "shall",
    "should", "may", "might", "must", "there", "when", "after", "before",
}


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
    match = _MARKDOWN_HEADING.match(line)
    if match:
        title = match.group(2).strip()
        return bool(title), title
    if len(line) > 90 or word_count(line) > 16:
        return False, ""
    match = _HEADING.match(line)
    if not match:
        return False, ""
    return True, (match.group(1) or "").strip(" .:—-")


def _looks_like_title(line: str) -> bool:
    """A short title-cased line, not the first sentence of the body.

    Capitalisation is judged on content words: in "The Statement of the Case"
    every content word is capitalised even though four of five words start the
    line, while "The harbour was dark" capitalises none. A trailing sentence
    mark always means body text, so a short first sentence is never eaten as the
    chapter title.
    """
    value = line.strip()
    if not value or len(value) > 90:
        return False
    if value[-1] in _SENTENCE_END:
        return False
    words = value.split()
    if not 1 <= len(words) <= 10:
        return False
    content = [word for word in words if word.lower().strip(".,:;!?\"“”’'") not in _TITLE_FUNCTION_WORDS]
    if not content:
        return False
    capitalised = sum(1 for word in content if word[:1].isupper() or word[:1].isdigit())
    return capitalised / len(content) >= 0.5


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
    """Blank-line blocks, with Markdown headings promoted to their own block."""
    blocks: list[list[str]] = []
    current: list[str] = []

    def close() -> None:
        if current:
            blocks.append(list(current))
            current.clear()

    for line in text.split("\n"):
        if _MARKDOWN_HEADING.match(line):
            close()
            blocks.append([line])
        elif not line.strip():
            close()
        else:
            current.append(line)
    close()
    return blocks


def _is_toc_marker(line: str) -> bool:
    return bool(_TOC_MARKER.match(line.strip()))


def _is_toc_entry(line: str) -> bool:
    value = line.strip()
    if not value or len(value) > 100 or word_count(value) > 14:
        return False
    stripped = _PAGE_TAIL.sub("", value)
    if _TOC_NUMBERED.match(stripped):
        return True
    if "..." in stripped or "……" in stripped:
        return True
    if _TOC_ENTRY.match(stripped):
        # A contents line normally names the chapter and nothing else; a body
        # sentence that happens to start with "Chapter I" ends in punctuation.
        return stripped[-1:] not in _SENTENCE_END or _PAGE_TAIL.search(value) is not None
    return False


def _is_toc_block(block: list[str]) -> bool:
    lines = [line for line in block if line.strip()]
    if not lines:
        return False
    if len(lines) >= 2:
        return all(_is_toc_entry(line) for line in lines)
    # A lone entry is only treated as a TOC when it carries a page number or
    # dot leaders; otherwise it could be the real "Chapter I" heading.
    return bool(_PAGE_TAIL.search(lines[0])) and _is_toc_entry(lines[0])


def strip_table_of_contents(text: str) -> tuple[str, list[dict]]:
    """Remove a `Contents` list; return the kept text and what was dropped."""
    blocks = _blocks(text)
    kept: list[list[str]] = []
    removed: list[dict] = []
    in_toc = False
    for block in blocks:
        first = block[0].strip()
        if _is_toc_marker(first):
            in_toc = True
            removed.append({"reason": "contents-marker", "lines": len(block),
                            "snippet": _snippet(block)})
            continue
        if in_toc:
            if _is_toc_block(block):
                removed.append({"reason": "contents-entry", "lines": len(block),
                                "snippet": _snippet(block)})
                continue
            in_toc = False
        kept.append(block)
    return "\n\n".join("\n".join(block) for block in kept), removed


def _snippet(block: list[str]) -> str:
    return " / ".join(line.strip() for line in block[:2])[:120]


def _items(text: str) -> list[tuple[str, str]]:
    """Turn blocks into heading/paragraph items, splitting heading+title blocks."""
    items: list[tuple[str, str]] = []
    for block in _blocks(text):
        is_heading, title = _heading(block[0])
        if is_heading:
            rest = block[1:]
            if rest and len(rest) <= 2 and not title and _looks_like_title(rest[0]):
                title = rest[0].strip(" .:—-")
                rest = rest[1:]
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
    """Return chapters with English titles and rebuilt paragraphs."""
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
                # Keep a short first paragraph as body; only a real title line
                # is promoted, so "Chapter I" + "It was raining." loses nothing.
                if _looks_like_title(candidate):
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
        entry = {
            "number": number,
            "title": {"zh": f"第 {number} 章", "en": en},
            "paragraphs": paragraphs,
        }
        if _APPENDIX.match(en):
            entry["unnumbered"] = True
            entry["title"]["zh"] = "附录"
        result.append(entry)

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
    text, _report = prepare_report(raw)
    return text


def prepare_report(raw: str, *, source_format: str = "text") -> tuple[str, dict]:
    """Run the cleanup pipeline and describe what each step kept or dropped."""
    raw = raw or ""
    text = clean_text(raw)
    steps = [{"step": "normalise", "keptChars": len(text)}]
    before = len(text)
    text = strip_gutenberg(text)
    steps.append({
        "step": "strip-ebook-license",
        "removedChars": before - len(text),
        "keptChars": len(text),
    })
    before = len(text)
    text, removed = strip_table_of_contents(text)
    steps.append({
        "step": "strip-table-of-contents",
        "removedBlocks": len(removed),
        "removedChars": before - len(text),
        "keptChars": len(text),
    })
    return text, {
        "sourceFormat": source_format,
        "steps": steps,
        "excluded": removed,
        "keptChars": len(text),
    }
