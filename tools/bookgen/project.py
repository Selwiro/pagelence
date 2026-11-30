"""One book = one directory of plain JSON files."""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .paths import dump, sha256_of, split_sentences, word_count

from manifest import MIN_APP_VERSION_CODE


CATEGORIES = {
    "literature": {"id": "literature", "zh": "文学作品", "en": "Literature"},
    "knowledge": {"id": "knowledge", "zh": "知识读物", "en": "Knowledge"},
    "guides": {"id": "guides", "zh": "实用指南", "en": "Guides"},
    "other": {"id": "other", "zh": "其他读物", "en": "Other"},
}

WRITE_MODES = ("merge", "replace", "regenerate")

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(root: Path) -> threading.RLock:
    key = str(root)
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write through a temp file in the same directory, then `os.replace`.

    A generator and a WebUI save can run at the same time; a reader must see
    either the old file or the new one, never a half-written one.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "wb", dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp", delete=False,
    )
    try:
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(handle.name, path)
    except BaseException:
        Path(handle.name).unlink(missing_ok=True)
        raise


def merge_payload(existing: dict, incoming: dict) -> dict:
    """Merge a partial draft into the unit that is already on disk.

    - `title` / `introduction`: only the provided language keys change;
    - `sentences`: only the provided indexes change, and an empty string is an
      explicit clear of that one translation;
    - everything else (`hints`, `quiz`, `grammar`) is replaced as a whole,
      because those fields are only meaningful complete.
    """
    result = copy.deepcopy(existing or {})
    for key, value in (incoming or {}).items():
        if key in {"title", "introduction"} and isinstance(value, dict):
            merged = dict(result.get(key) or {})
            for language, text in value.items():
                text = str(text or "").strip()
                if text:
                    merged[language] = text
                else:
                    merged.pop(language, None)
            if merged:
                result[key] = merged
            else:
                result.pop(key, None)
        elif key == "sentences" and isinstance(value, dict):
            merged = dict(result.get(key) or {})
            for index, text in value.items():
                text = str(text or "").strip()
                if text:
                    merged[str(index)] = text
                else:
                    merged.pop(str(index), None)
            if merged:
                result[key] = merged
            else:
                result.pop(key, None)
        else:
            result[key] = copy.deepcopy(value)
    return result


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
        self._units_cache: tuple | None = None
        self._units: list[UnitView] = []
        self.lock = _lock_for(self.root)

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
        with self.lock:
            atomic_write_text(self.meta_path, dump(meta))
            self._units_cache = None

    def load_chapters(self) -> list[dict]:
        data = self.chapters_path.read_bytes()
        expected = self.load_provenance().get("chaptersSha256")
        if expected and sha256_of(data) != expected:
            raise ValueError(
                "source/chapters.json changed after init; re-run init or pass --allow-source-edit"
            )
        return json.loads(data.decode("utf-8"))

    def save_chapters(self, chapters: list[dict]) -> None:
        with self.lock:
            atomic_write_text(self.chapters_path, dump(chapters))
            self._units_cache = None

    def load_provenance(self) -> dict:
        if not self.provenance_path.is_file():
            return {}
        return json.loads(self.provenance_path.read_text(encoding="utf-8"))

    def save_provenance(self, provenance: dict) -> None:
        with self.lock:
            atomic_write_text(self.provenance_path, dump(provenance))

    # ---- identity ------------------------------------------------------

    def identity(self) -> dict:
        meta = self.load_meta() if self.exists else {}
        provenance = self.load_provenance()
        ranges = meta.get("unitRanges")
        ranges_sha = (
            sha256_of(json.dumps(ranges, sort_keys=True, ensure_ascii=False).encode("utf-8"))
            if ranges else None
        )
        return {
            "project": self.root.name,
            "bookId": meta.get("id"),
            "chaptersSha256": provenance.get("chaptersSha256"),
            "unitRangesSha256": ranges_sha,
            "contentUpdatedAt": meta.get("contentUpdatedAt"),
        }

    def assert_identity(self, *, book_id: str | None = None,
                        chapters_sha256: str | None = None,
                        unit_ranges_sha256: str | None = None) -> None:
        """Refuse a write aimed at a different book or a rebuilt source."""
        actual = self.identity()
        if book_id and actual["bookId"] != book_id:
            raise ValueError(
                f"工程已不是 {book_id!r}（现在是 {actual['bookId']!r}）；"
                "请重新载入工程后再保存"
            )
        if chapters_sha256 and actual["chaptersSha256"] != chapters_sha256:
            raise ValueError(
                "底本已重建（source/chapters.json 变了）；请重新载入工程，"
                "旧译注已归档，不要按旧单元号覆盖"
            )
        if unit_ranges_sha256 and actual["unitRangesSha256"] != unit_ranges_sha256:
            raise ValueError(
                "单元分段已重新冻结（unitRanges 变了）；请重新载入工程后再保存，"
                "旧单元号可能已指向另一段正文"
            )

    def backup_previous(self, stamp: str) -> Path | None:
        """Move the old content aside before `init --force` replaces the source."""
        movable = ["overlays", "drafts", "reports", "dist", "book.json", "manifest.json"]
        present = [name for name in movable if (self.root / name).exists()]
        if not present:
            return None
        target = self.root / "backup" / stamp
        index = 2
        while target.exists():
            target = self.root / "backup" / f"{stamp}-{index}"
            index += 1
        target.mkdir(parents=True, exist_ok=True)
        for name in present:
            shutil.move(str(self.root / name), str(target / name))
        self._units_cache = None
        return target

    # ---- units ---------------------------------------------------------

    def unit_ranges(self) -> dict[str, list[list[int]]]:
        ranges = self.load_meta().get("unitRanges")
        if not ranges:
            raise ValueError("unitRanges is missing; run `bookgen split` first")
        return ranges

    def units(self) -> list[UnitView]:
        chapters_data = self.chapters_path.read_bytes()
        expected = self.load_provenance().get("chaptersSha256")
        if expected and sha256_of(chapters_data) != expected:
            raise ValueError(
                "source/chapters.json changed after init; re-run init or pass --allow-source-edit"
            )
        ranges = self.unit_ranges()
        key = (len(chapters_data), hash(chapters_data), json.dumps(ranges, sort_keys=True))
        if self._units_cache == key:
            return self._units

        chapters = json.loads(chapters_data.decode("utf-8"))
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
        self._units_cache = key
        self._units = units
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

    def archive_unit(self, unit_id: str, payload: dict) -> Path | None:
        if not payload:
            return None
        folder = self.reports_dir / "unit-history"
        folder.mkdir(parents=True, exist_ok=True)
        index = 1
        while (folder / f"{unit_id}-{index}.json").exists():
            index += 1
        path = folder / f"{unit_id}-{index}.json"
        atomic_write_text(path, dump(payload))
        return path

    def save_unit(self, unit_id: str, payload: dict, mode: str = "replace") -> dict:
        """Write one unit.

        `merge` keeps every field the incoming payload does not mention,
        `replace` overwrites the unit, and `regenerate` archives the old version
        first. The unit must belong to the current source: a stale editor or a
        generator working on a rebuilt book cannot write into a reused id.
        """
        if mode not in WRITE_MODES:
            raise ValueError(f"write mode must be one of {WRITE_MODES}")
        if not self.exists:
            raise ValueError("meta.json is missing; run bookgen init first")
        unit = self.unit(unit_id)  # raises KeyError for an unknown id
        payload = copy.deepcopy(payload or {})
        with self.lock:
            existing = self.overlays().get(unit_id, {})
            if mode == "merge":
                payload = merge_payload(existing, payload)
            elif mode in {"replace", "regenerate"} and existing:
                # A manual whole-unit save or a regeneration keeps the previous
                # version under reports/unit-history/ so it can be compared or
                # restored; `merge` never needs it.
                self.archive_unit(unit_id, existing)
            if isinstance(payload.get("sentences"), dict):
                # An empty translation is the absence of one, never a stored
                # blank: in `merge` it has already removed the index, and in
                # `replace` it is an explicit clear. Neither stores "".
                payload["sentences"] = {
                    str(index): str(text)
                    for index, text in payload["sentences"].items()
                    if str(text or "").strip()
                }
                if not payload["sentences"]:
                    payload.pop("sentences")
            chapter = unit.chapter_number
            path = self.overlay_path(chapter)
            if path.is_file():
                data = json.loads(path.read_text(encoding="utf-8"))
            else:
                data = {"schemaVersion": 1, "units": {}}
            data.setdefault("units", {})[unit_id] = payload
            atomic_write_text(path, dump(data))
        return payload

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
    content_updated_at: str | None = None,
    level_note: str = "",
) -> dict:
    date = content_updated_at or today()
    return {
        "schemaVersion": 2,
        "id": book_id,
        "title": {"zh": title_zh, "en": title_en},
        "author": author,
        "creator": creator,
        "level": level,
        **({"levelNote": level_note.strip()} if level_note.strip() else {}),
        "language": "en",
        "version": "0.1.0",
        "minAppVersionCode": MIN_APP_VERSION_CODE,
        "contentStatus": "skeleton",
        "wordCount": 1,
        "updatedAt": date,
        "contentUpdatedAt": date,
        "description": {"zh": description_zh, "en": description_en},
        "source": source,
        "licenses": licenses,
        "unitTargetWords": target,
        "unitRanges": None,
        "category": category or CATEGORIES["other"],
        "contentMode": content_mode if content_mode in {"complete", "readable"} else "complete",
    }
