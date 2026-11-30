"""Create a book project from text. Shared by the CLI and the WebUI."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from .ingest import detect_chapters, prepare_report
from .levels import target_words as level_target
from .paths import sha256_of

from content import licence_errors
from .project import CATEGORIES, Project, new_meta, slug, today
from .structure import estimate_sizes, preview, split_ranges

SUPPORTED_FORMATS = {"epub": "EPUB", "text": "TXT / Markdown"}


def _require(value: str, field: str, hint: str = "") -> str:
    text = (value or "").strip()
    if not text:
        raise ValueError(f"{field} 不能为空" + (f"：{hint}" if hint else ""))
    return text


def create_project(
    root: Path | str,
    raw_text: str,
    *,
    title_en: str,
    title_zh: str = "",
    author: str = "Unknown",
    creator: str = "Pagelence user",
    level: str,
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
    content_date: str | None = None,
    level_note: str = "",
    force: bool = False,
    source_format: str = "text",
) -> dict:
    errors = licence_errors(licenses)
    if errors:
        raise ValueError("许可信息不完整：" + "；".join(errors))

    project = Project(root)
    backup = None
    if project.meta_path.exists():
        if not force:
            raise ValueError(f"{project.root} already has meta.json; use --force or another directory")
        # A new source in the same directory must not inherit the old Chinese
        # translations by unit id: unit numbering is almost always the same.
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = project.backup_previous(stamp)
        if backup is not None:
            (project.root / "meta.json").replace(backup / "meta.json")

    if chapters is None:
        cleaned, prep = prepare_report(raw_text)
        chapters = detect_chapters(cleaned)
        text_hash = sha256_of(cleaned.encode("utf-8"))
    else:
        prep = {"sourceFormat": source_format, "steps": [], "excluded": []}
        text_hash = sha256_of(
            "\n\n".join(paragraph for chapter in chapters
                        for paragraph in chapter["paragraphs"]).encode("utf-8")
        )

    title_en = _require(title_en, "英文书名", "init --title-en 或 WebUI 书名")
    title_zh = (title_zh or "").strip() or title_en
    author = _require(author, "作者", "未知作者也要写一个明确值；App 会拒收空作者")
    creator = _require(creator, "制作者署名", "init --creator 或 WebUI 制作者")
    target = level_target(level, target_words)
    book_id = (book_id or "").strip() or slug(title_en)
    date_value = (content_date or today()).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_value):
        raise ValueError("内容日期必须是 YYYY-MM-DD，例如 2026-11-25")
    if not date_value:
        date_value = today()

    project.scaffold()
    project.save_chapters(chapters)
    project.save_provenance({
        "input": input_name,
        # Two hashes: the bytes the user supplied, and the cleaned text the
        # chapters were built from. Both are recorded so a package can be traced
        # back even when the cleaner or the chapter splitter changes.
        "inputSha256": input_sha256 or sha256_of(raw_text.encode("utf-8")),
        "textSha256": text_hash,
        "sha256": text_hash,
        "chaptersSha256": sha256_of(project.chapters_path.read_bytes()),
        "preparedAt": date_value,
        "contentUpdatedAt": date_value,
        "sourceFormat": source_format,
        "preparation": prep,
        "license": licenses["source"],
        **({"replacedBackup": str(backup.relative_to(project.root))} if backup else {}),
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
        content_updated_at=date_value,
        level_note=level_note,
    )
    project.save_meta(meta)

    ranges, flat = split_ranges(chapters, target)
    meta["unitRanges"] = ranges
    meta["wordCount"] = max(1, sum(item["words"] for item in flat))
    meta["estimatedBytes"] = estimate_sizes(chapters, ranges, content_mode)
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
        "contentUpdatedAt": date_value,
        "unitWords": preview(flat, target),
        "sizeEstimate": meta["estimatedBytes"],
        "preparation": prep,
        "chaptersPreview": [
            {
                "number": chapter["number"],
                "title": chapter["title"],
                "paragraphs": len(chapter["paragraphs"]),
                "words": sum(len(paragraph.split()) for paragraph in chapter["paragraphs"]),
                "first": chapter["paragraphs"][0][:160],
                "last": chapter["paragraphs"][-1][:160],
                **({"unnumbered": True} if chapter.get("unnumbered") else {}),
            }
            for chapter in chapters
        ],
        **({"backup": str(backup)} if backup else {}),
    }
