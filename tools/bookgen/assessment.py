"""Pre-flight facts for a book file: metadata, size, level estimate, copyright.

Used by the CLI `info` command so an agent can gather title/author/level/rights,
show them to the user, and only then call `init`. Nothing here writes a project.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from .epub import extract_chapters
from .ingest import detect_chapters, prepare
from .paths import split_sentences, word_count
from .readability import recommend

#: Rough Lexile → CEFR bands. Publisher labels often differ; this is a hint,
#: not a grade, and the agent must present it for confirmation.
LEXILE_BANDS = (
    (200, "A1"),
    (400, "A2"),
    (600, "B1"),
    (800, "B2"),
    (1000, "C1"),
    (1200, "C2"),
)


def lexile_level(lexile: int | None) -> str | None:
    if lexile is None:
        return None
    for ceiling, level in LEXILE_BANDS:
        if lexile < ceiling:
            return level
    return "C2"


def copyright_status(region: str, published: int | None, author_death: int | None,
                     current_year: int | None = None) -> dict:
    year = current_year or date.today().year
    region = region.upper()
    if region == "CN":
        if author_death is None:
            return {"status": "unknown", "reason": "缺作者卒年，无法判断中国大陆公版"}
        if author_death + 50 < year:
            return {"status": "public-domain", "reason": f"作者 {author_death} 年去世，已满 50 年"}
        return {"status": "in-copyright", "reason": f"作者 {author_death} 年去世，未满 50 年"}
    if region == "US":
        if published is None:
            return {"status": "unknown", "reason": "缺首版年，无法判断美国公版"}
        cutoff = year - 96
        if published <= cutoff:
            return {"status": "public-domain", "reason": f"{published} 年出版，早于 {cutoff + 1} 年"}
        return {"status": "in-copyright", "reason": f"{published} 年出版，晚于 {cutoff} 年"}
    return {"status": "unknown", "reason": f"未内置 {region} 的判定规则"}


def assess_copyright(published: int | None, author_death: int | None, regions: list[str]) -> dict:
    per_region = {region: copyright_status(region, published, author_death) for region in regions}
    statuses = {item["status"] for item in per_region.values()}
    if statuses == {"public-domain"}:
        recommended = {
            "type": "public-domain",
            "publicDomain": list(per_region),
            "note": "；".join(f"{region}：{item['reason']}" for region, item in per_region.items()),
        }
    elif "in-copyright" in statuses:
        recommended = {
            "type": "personal-use",
            "note": "至少一个地区仍在版权期；自备文件仅限个人使用，不要分享。",
        }
    else:
        recommended = {
            "type": None,
            "note": "版权状态无法确认，请补作者卒年与首版年，或按自备/授权处理。",
        }
    return {
        "published": published,
        "authorDeath": author_death,
        "regions": per_region,
        "recommended": recommended,
        "needsConfirmation": True,
    }


def assess_file(path: Path | str, *, title: str = "", author: str = "",
                author_death: int | None = None, published: int | None = None,
                regions: list[str] | None = None, lexile: int | None = None) -> dict:
    path = Path(path)
    regions = regions or ["CN", "US"]
    metadata: dict = {}
    if path.suffix.lower() == ".epub":
        chapters, metadata = extract_chapters(path)
        text = "\n\n".join(paragraph for chapter in chapters for paragraph in chapter["paragraphs"])
    else:
        text = prepare(path.read_text(encoding="utf-8", errors="replace"))
        chapters = detect_chapters(text)

    words = word_count(text)
    sentences = sum(len(split_sentences(paragraph)) for chapter in chapters for paragraph in chapter["paragraphs"])
    local = recommend(text)
    lexile_score = lexile_level(lexile)
    note = ""
    if lexile_score and lexile_score != local["level"]:
        note = f"本地评估 {local['level']} 与 Lexile 提示 {lexile_score} 不一致，以用户确认为准。"
    elif words < 2000:
        note = "正文较短，本地等级只作参考。"
    return {
        "ok": True,
        "file": str(path),
        "title": title or metadata.get("title") or path.stem.replace("-", " ").replace("_", " "),
        "author": author or metadata.get("author") or "",
        "language": "en",
        "stats": {
            "chapters": len(chapters),
            "paragraphs": sum(len(chapter["paragraphs"]) for chapter in chapters),
            "sentences": sentences,
            "words": words,
        },
        "level": {
            "suggested": local["level"],
            "source": "local-readability",
            "reason": local["reason"],
            "lexile": lexile,
            "lexileLevel": lexile_score,
            "confidence": "low" if words < 2000 else "medium",
            "note": note,
        },
        "copyright": assess_copyright(published, author_death, regions),
        "needsConfirmation": ["title", "author", "level", "copyright"],
    }
