"""Create a book project from text. Shared by the CLI and the WebUI."""

from __future__ import annotations

from pathlib import Path

from .ingest import detect_chapters, prepare
from .levels import target_words as level_target
from .paths import sha256_of

from content import licence_errors
from .project import CATEGORIES, Project, new_meta, slug, today
from .structure import preview, split_ranges


def create_project(
    root: Path | str,
    raw_text: str,
    *,
    title_en: str,
    title_zh: str = "",
    author: str = "Unknown",
    creator: str = "Pagelence user",
    level: str = "B1",
    licenses: dict,
    target_words: int | None = None,
    category: str = "other",
    source: dict | None = None,
    description_zh: str = "",
    description_en: str = "",
    input_name: str = "pasted text",
    book_id: str = "",
    chapters: list[dict] | None = None,
    input_sha256: str | None = None,
    content_mode: str = "complete",
    force: bool = False,
) -> dict:
    errors = licence_errors(licenses)
    if errors:
        raise ValueError("许可信息不完整：" + "；".join(errors))

    project = Project(root)
    if project.meta_path.exists() and not force:
        raise ValueError(f"{project.root} already has meta.json; use --force or another directory")

    if chapters is None:
        cleaned = prepare(raw_text)
        chapters = detect_chapters(cleaned)
        source_hash = sha256_of(cleaned.encode("utf-8"))
    else:
        source_hash = input_sha256 or sha256_of(raw_text.encode("utf-8"))
    title_en = (title_en or "").strip() or "Untitled"
    title_zh = (title_zh or "").strip() or title_en
    target = level_target(level, target_words)
    book_id = (book_id or "").strip() or slug(title_en)

    project.scaffold()
    project.save_chapters(chapters)
    project.save_provenance({
        "input": input_name,
        "sha256": source_hash,
        "chaptersSha256": sha256_of(project.chapters_path.read_bytes()),
        "preparedAt": today(),
        "license": licenses["source"],
    })
    meta = new_meta(
        book_id=book_id,
        title_zh=title_zh,
        title_en=title_en,
        author=author,
        creator=creator,
        level=level,
        target=target,
        licenses=licenses,
        description_zh=description_zh or f"《{title_zh}》的英文原文。",
        description_en=description_en or f"The English text of {title_en}.",
        source=source or {
            "publisher": "用户自备文本",
            "note": "由 bookgen 从用户提供的文本生成。",
        },
        category=CATEGORIES.get(category) or CATEGORIES["other"],
        content_mode=content_mode,
    )
    project.save_meta(meta)

    ranges, flat = split_ranges(chapters, target)
    meta["unitRanges"] = ranges
    meta["wordCount"] = max(1, sum(item["words"] for item in flat))
    project.save_meta(meta)

    return {
        "ok": True,
        "project": str(project.root),
        "bookId": book_id,
        "level": level,
        "targetWords": target,
        "chapters": len(chapters),
        "units": len(flat),
        "words": meta["wordCount"],
        "unitWords": preview(flat, target),
    }
