"""One book = one directory of plain JSON files."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .paths import dump, sha256_of, split_sentences, word_count


CATEGORIES = {
    "literature": {"id": "literature", "zh": "文学作品", "en": "Literature"},
    "knowledge": {"id": "knowledge", "zh": "知识读物", "en": "Knowledge"},
    "guides": {"id": "guides", "zh": "实用指南", "en": "Guides"},
    "other": {"id": "other", "zh": "其他读物", "en": "Other"},
}


def slug(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value or "book"


@dataclass
class SentenceRef:
    i: int
    paragraph_id: str
    paragraph_index: int
    text: str


@dataclass
class UnitView:
    id: str
    chapter_number: int
    number: int
    paragraphs: list[dict] = field(default_factory=list)
    sentences: list[SentenceRef] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(paragraph["text"] for paragraph in self.paragraphs)

    @property
    def words(self) -> int:
        return sum(word_count(paragraph["text"]) for paragraph in self.paragraphs)


class Project:
    def __init__(self, root: Path | str):
        self.root = Path(root).expanduser().resolve()
        self.meta_path = self.root / "meta.json"
        self.provenance_path = self.root / "source" / "provenance.json"
        self.chapters_path = self.root / "source" / "chapters.json"
        self.overlays_dir = self.root / "overlays"
        self.drafts_dir = self.root / "drafts"
        self.reports_dir = self.root / "reports"
        self.book_path = self.root / "book.json"
        self.manifest_path = self.root / "manifest.json"
        self.dist_dir = self.root / "dist"

    # ---- lifecycle -----------------------------------------------------

    def scaffold(self) -> None:
        for path in (self.root, self.overlays_dir, self.drafts_dir, self.reports_dir, self.dist_dir):
            path.mkdir(parents=True, exist_ok=True)
        (self.root / "source").mkdir(parents=True, exist_ok=True)

    @property
    def exists(self) -> bool:
        return self.meta_path.is_file()

    def load_meta(self) -> dict:
        return json.loads(self.meta_path.read_text(encoding="utf-8"))

    def save_meta(self, meta: dict) -> None:
        self.meta_path.write_text(dump(meta), encoding="utf-8")

    def load_chapters(self) -> list[dict]:
        data = self.chapters_path.read_bytes()
        expected = self.load_provenance().get("chaptersSha256")
        if expected and sha256_of(data) != expected:
            raise ValueError(
                "source/chapters.json changed after init; re-run init or pass --allow-source-edit"
            )
        return json.loads(data.decode("utf-8"))

    def save_chapters(self, chapters: list[dict]) -> None:
        self.chapters_path.write_text(dump(chapters), encoding="utf-8")

    def load_provenance(self) -> dict:
        if not self.provenance_path.is_file():
            return {}
        return json.loads(self.provenance_path.read_text(encoding="utf-8"))

    def save_provenance(self, provenance: dict) -> None:
        self.provenance_path.write_text(dump(provenance), encoding="utf-8")

    # ---- units ---------------------------------------------------------

    def unit_ranges(self) -> dict[str, list[list[int]]]:
        ranges = self.load_meta().get("unitRanges")
        if not ranges:
            raise ValueError("unitRanges is missing; run `bookgen split` first")
        return ranges

    def units(self) -> list[UnitView]:
        chapters = self.load_chapters()
        ranges = self.unit_ranges()
        units: list[UnitView] = []
        for chapter in chapters:
            bounds = ranges.get(str(chapter["number"]))
            if not bounds:
                continue
            paragraphs = chapter["paragraphs"]
            for unit_number, (start, end) in enumerate(bounds, start=1):
                view = UnitView(
                    id=f"chapter-{chapter['number']:02d}-u{unit_number:02d}",
                    chapter_number=chapter["number"],
                    number=unit_number,
                )
                for paragraph_index in range(start - 1, end):
                    text = paragraphs[paragraph_index]
                    paragraph_id = f"chapter-{chapter['number']:02d}-p{paragraph_index + 1:03d}"
                    view.paragraphs.append({"id": paragraph_id, "text": text})
                    for sentence in split_sentences(text):
                        view.sentences.append(SentenceRef(
                            i=len(view.sentences) + 1,
                            paragraph_id=paragraph_id,
                            paragraph_index=paragraph_index,
                            text=sentence,
                        ))
                units.append(view)
        return units

    def unit(self, unit_id: str) -> UnitView:
        for unit in self.units():
            if unit.id == unit_id:
                return unit
        raise KeyError(unit_id)

    # ---- overlays ------------------------------------------------------

    def overlays(self) -> dict[str, dict]:
        merged: dict[str, dict] = {}
        if not self.overlays_dir.is_dir():
            return merged
        for path in sorted(self.overlays_dir.glob("chapter-*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            merged.update(data.get("units") or {})
        return merged

    def overlay_path(self, chapter_number: int) -> Path:
        return self.overlays_dir / f"chapter-{chapter_number:02d}.json"

    def save_unit(self, unit_id: str, payload: dict) -> None:
        chapter = int(unit_id.split("-")[1])
        path = self.overlay_path(chapter)
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
        else:
            data = {"schemaVersion": 1, "units": {}}
        data.setdefault("units", {})[unit_id] = payload
        path.write_text(dump(data), encoding="utf-8")

    # ---- drafts --------------------------------------------------------

    def draft_files(self) -> list[Path]:
        if not self.drafts_dir.is_dir():
            return []
        return sorted(self.drafts_dir.glob("*.json"))

    def read_drafts(self) -> list[dict]:
        drafts: list[dict] = []
        for path in self.draft_files():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                drafts.extend(data)
            elif isinstance(data, dict) and isinstance(data.get("drafts"), list):
                drafts.extend(data["drafts"])
            elif isinstance(data, dict):
                drafts.append(data)
            else:
                raise ValueError(f"{path.name}: draft must be an object or a list")
        return drafts

    # ---- stats ---------------------------------------------------------

    def stats(self) -> dict:
        chapters = self.load_chapters()
        units = self.units()
        paragraphs = sum(len(chapter["paragraphs"]) for chapter in chapters)
        words = sum(word_count(p) for chapter in chapters for p in chapter["paragraphs"])
        sentences = sum(len(unit.sentences) for unit in units)
        return {
            "chapters": len(chapters),
            "units": len(units),
            "paragraphs": paragraphs,
            "sentences": sentences,
            "words": words,
            "unitWords": [unit.words for unit in units],
        }


def today() -> str:
    return date.today().isoformat()


def new_meta(
    book_id: str,
    title_zh: str,
    title_en: str,
    author: str,
    creator: str,
    level: str,
    target: int,
    licenses: dict,
    description_zh: str,
    description_en: str,
    source: dict,
    category: dict | None = None,
    content_mode: str = "complete",
) -> dict:
    return {
        "schemaVersion": 2,
        "id": book_id,
        "title": {"zh": title_zh, "en": title_en},
        "author": author,
        "creator": creator,
        "level": level,
        "language": "en",
        "version": "0.1.0",
        "minAppVersionCode": 1,
        "contentStatus": "skeleton",
        "wordCount": 1,
        "updatedAt": today(),
        "description": {"zh": description_zh, "en": description_en},
        "source": source,
        "licenses": licenses,
        "unitTargetWords": target,
        "unitRanges": None,
        "category": category or CATEGORIES["other"],
        "contentMode": content_mode if content_mode in {"complete", "readable"} else "complete",
    }
