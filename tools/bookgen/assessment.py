"""Pre-flight facts for a book file: metadata, size, level estimate, copyright.

The level is a multi-signal judgement, not a single Lexile lookup: local
readability, Flesch reading ease, CEFR vocabulary profile, Lexile, ATOS,
publisher CEFR label and US grade level all contribute when present. Every
signal is reported so an agent can show the user why a level was suggested.
"""

from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

from .epub import extract_chapters
from .ingest import detect_chapters, prepare
from .paths import CEFR_LEVELS, data_file, split_sentences, word_count
from .readability import recommend

LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
INDEX = {level: index for index, level in enumerate(LEVELS)}
WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")

#: Rough Lexile → CEFR bands. Publisher labels often differ; this is a hint.
LEXILE_BANDS = ((300, "A1"), (500, "A2"), (700, "B1"), (900, "B2"), (1100, "C1"), (1300, "C2"))


def _round_index(value: float) -> int:
    return max(0, min(len(LEVELS) - 1, int(value + 0.5)))


def lexile_level(lexile: int | None) -> str | None:
    if lexile is None:
        return None
    for ceiling, level in LEXILE_BANDS:
        if lexile < ceiling:
            return level
    return "C2"


def atos_level(atos: float | None) -> str | None:
    if atos is None:
        return None
    if atos <= 2.0:
        return "A1"
    if atos <= 3.0:
        return "A2"
    if atos <= 4.5:
        return "B1"
    if atos <= 6.0:
        return "B2"
    if atos <= 8.0:
        return "C1"
    return "C2"


def grade_level(grade: float | None) -> str | None:
    if grade is None:
        return None
    if grade <= 2:
        return "A1"
    if grade <= 3:
        return "A2"
    if grade <= 5:
        return "B1"
    if grade <= 7:
        return "B2"
    if grade <= 9:
        return "C1"
    return "C2"


@lru_cache(maxsize=1)
def _word_levels() -> dict:
    path = data_file("third-party/word-levels.json")
    if not path:
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("levels") or {}


def vocab_profile(text: str) -> dict | None:
    levels = _word_levels()
    tokens = [word.lower() for word in WORD.findall(text)]
    if not tokens or not levels:
        return None
    counts = {level: 0 for level in LEVELS}
    known = 0
    for token in tokens:
        entry = levels.get(token)
        if not entry:
            continue
        known += 1
        level = min(entry.values(), key=lambda item: INDEX.get(item, 3))
        counts[level] = counts.get(level, 0) + 1
    coverage = known / len(tokens)
    if known == 0 or coverage < 0.2:
        return None
    mean = sum(INDEX[level] * count for level, count in counts.items()) / known
    total = max(1, known)
    return {
        "level": LEVELS[_round_index(mean)],
        "coverage": round(coverage, 3),
        "meanIndex": round(mean, 2),
        "distribution": {level: round(count / total, 3) for level, count in counts.items() if count},
    }


def _syllables(word: str) -> int:
    word = word.lower()
    groups = re.findall(r"[aeiouy]+", word)
    count = len(groups)
    if word.endswith("e") and count > 1:
        count -= 1
    return max(1, count)


def flesch(text: str) -> dict | None:
    words = WORD.findall(text)
    sentences = split_sentences(text)
    if len(words) < 50 or not sentences:
        return None
    syllables = sum(_syllables(word) for word in words)
    score = 206.835 - 1.015 * (len(words) / len(sentences)) - 84.6 * (syllables / len(words))
    if score >= 90:
        level = "A1"
    elif score >= 80:
        level = "A2"
    elif score >= 70:
        level = "B1"
    elif score >= 60:
        level = "B2"
    elif score >= 50:
        level = "C1"
    else:
        level = "C2"
    return {"level": level, "score": round(score, 1)}


def assess_level(text: str, *, lexile: int | None = None, atos: float | None = None,
                 cefr_label: str | None = None, grade: float | None = None) -> dict:
    local = recommend(text)
    signals = [{
        "name": "local",
        "label": "本地可读性（句长/词长/长词比例）",
        "level": local["level"],
        "weight": 1.0,
        "detail": local["reason"],
    }]

    ease = flesch(text)
    if ease:
        signals.append({
            "name": "flesch",
            "label": "Flesch 阅读易读度",
            "level": ease["level"],
            "weight": 1.0,
            "detail": f"score {ease['score']}",
        })

    vocab = vocab_profile(text)
    if vocab:
        signals.append({
            "name": "vocabulary",
            "label": "CEFR-J 词表覆盖",
            "level": vocab["level"],
            "weight": 1.5,
            "detail": f"覆盖 {round(vocab['coverage'] * 100)}%，均值 {vocab['meanIndex']}",
        })

    if lexile is not None:
        signals.append({
            "name": "lexile",
            "label": "Lexile",
            "level": lexile_level(lexile),
            "weight": 1.5,
            "detail": f"{lexile}L",
        })
    if atos is not None:
        signals.append({
            "name": "atos",
            "label": "ATOS",
            "level": atos_level(atos),
            "weight": 1.0,
            "detail": str(atos),
        })
    if cefr_label:
        label = cefr_label.upper()
        if label in INDEX:
            signals.append({
                "name": "publisher",
                "label": "出版社/分级标注",
                "level": label,
                "weight": 3.0,
                "detail": cefr_label,
            })
    if grade is not None:
        signals.append({
            "name": "grade",
            "label": "美国年级",
            "level": grade_level(grade),
            "weight": 1.0,
            "detail": f"grade {grade}",
        })

    total_weight = sum(signal["weight"] for signal in signals)
    score = sum(INDEX[signal["level"]] * signal["weight"] for signal in signals) / total_weight
    suggested = LEVELS[_round_index(score)]
    spread = max(INDEX[signal["level"]] for signal in signals) - min(INDEX[signal["level"]] for signal in signals)
    if len(signals) >= 3 and spread <= 1:
        confidence = "high"
    elif len(signals) >= 2 and spread <= 2:
        confidence = "medium"
    else:
        confidence = "low"

    conflicts = [
        f"{signal['label']} {signal['level']}"
        for signal in signals
        if INDEX[signal["level"]] != INDEX[suggested]
    ]
    note = "综合 " + str(len(signals)) + " 个信号：" + "、".join(
        f"{signal['label']} {signal['level']}" for signal in signals
    ) + f" → {suggested}。"
    if conflicts:
        note += " 不一致：" + "、".join(conflicts) + "；以用户确认为准。"
    if word_count(text) < 2000:
        note += " 正文较短，信号只作参考。"

    return {
        "suggested": suggested,
        "source": "multi-signal",
        "confidence": confidence,
        "score": round(score, 2),
        "signals": signals,
        "note": note,
        "lexile": lexile,
        "lexileLevel": lexile_level(lexile),
        "vocabulary": vocab,
        "stats": {"words": word_count(text), "sentences": len(split_sentences(text))},
    }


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
                regions: list[str] | None = None, lexile: int | None = None,
                atos: float | None = None, cefr_label: str | None = None,
                grade: float | None = None) -> dict:
    path = Path(path)
    regions = regions or ["CN", "US"]
    metadata: dict = {}
    if path.suffix.lower() == ".epub":
        chapters, metadata = extract_chapters(path)
        text = "\n\n".join(paragraph for chapter in chapters for paragraph in chapter["paragraphs"])
    else:
        text = prepare(path.read_text(encoding="utf-8", errors="replace"))
        chapters = detect_chapters(text)

    level = assess_level(text, lexile=lexile, atos=atos, cefr_label=cefr_label, grade=grade)
    return {
        "ok": True,
        "file": str(path),
        "title": title or metadata.get("title") or path.stem.replace("-", " ").replace("_", " "),
        "author": author or metadata.get("author") or "",
        "language": "en",
        "stats": {
            "chapters": len(chapters),
            "paragraphs": sum(len(chapter["paragraphs"]) for chapter in chapters),
            "sentences": sum(len(split_sentences(paragraph)) for chapter in chapters for paragraph in chapter["paragraphs"]),
            "words": word_count(text),
        },
        "level": level,
        "copyright": assess_copyright(published, author_death, regions),
        "needsConfirmation": ["title", "author", "level", "copyright"],
    }
