"""Build `book.json` + `manifest.json`, compute gaps and validate the result."""

from __future__ import annotations

import re
from datetime import date

from .draft import GrammarLibrary, unit_gaps
from .paths import BOOK_SCHEMA_VERSION, dump, split_sentences, word_count
from .project import Project, today

from content import licence_errors, meta_errors  # noqa: E402  (paths.py set sys.path)
from manifest import manifest_for  # noqa: E402

HTML = re.compile(r"<[a-zA-Z/][^>]*>")


def _inline_text(value) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return str(value.get("zh") or value.get("en") or "").strip()
    return ""


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return (slug or "hint")[:40]


def _normalise_payload(payload: dict) -> dict:
    """Accept overlays written by bookgen ≤0.3.3 and emit the app's shapes.

    Old drafts stored `grammar.focus`/`explain`/`form` as bare strings and
    `hint.example` as a string. The app decodes both as objects, so normalise at
    build time instead of rejecting a project that was written before the fix.
    """
    import copy

    payload = copy.deepcopy(payload or {})
    grammar = payload.get("grammar")
    if isinstance(grammar, dict):
        for field in ("focus", "explain", "form"):
            value = grammar.get(field)
            if isinstance(value, str) and value.strip():
                grammar[field] = {"zh": value.strip()}
    for hint in payload.get("hints") or []:
        if isinstance(hint, dict) and isinstance(hint.get("example"), str):
            hint["example"] = {"en": hint["example"]}
    return payload


def _payloads(project: Project) -> dict[str, dict]:
    return {unit_id: _normalise_payload(payload)
            for unit_id, payload in project.overlays().items()}


def build_book(project: Project, grammar: GrammarLibrary) -> dict:
    meta = project.load_meta()
    chapters = project.load_chapters()
    overlays = _payloads(project)
    unit_views = project.units()
    book_chapters = []

    for chapter in chapters:
        number = chapter["number"]
        book_units = []
        for unit in [u for u in unit_views if u.chapter_number == number]:
            payload = overlays.get(unit.id, {})
            book_unit = {"id": unit.id, "number": unit.number}
            if payload.get("title"):
                book_unit["title"] = payload["title"]
            if payload.get("introduction"):
                book_unit["introduction"] = payload["introduction"]

            translations = payload.get("sentences") or {}
            book_paragraphs = []
            hint_ids: dict[str, int] = {}
            for paragraph in unit.paragraphs:
                sentences = [
                    sentence for sentence in unit.sentences
                    if sentence.paragraph_id == paragraph["id"]
                ]
                book_paragraph = {"id": paragraph["id"], "text": paragraph["text"]}
                # Sentence anchors are frozen from the source, not from which
                # translations happen to exist. A hint or quiz can point at
                # sentence 12 of a unit where only sentence 3 has a translation;
                # dropping the other paragraphs would move every later index.
                if payload:
                    book_paragraph["sentences"] = [
                        {
                            "text": sentence.text,
                            **({"zh": translations[str(sentence.i)]} if str(translations.get(str(sentence.i)) or "").strip() else {}),
                        }
                        for sentence in sentences
                    ]
                for hint in payload.get("hints") or []:
                    if hint.get("paragraphId") != paragraph["id"]:
                        continue
                    base = f"{paragraph['id']}-{_slug(hint['target'])}"
                    count = hint_ids.get(base, 0) + 1
                    hint_ids[base] = count
                    hint_id = base if count == 1 else f"{base}-{count}"
                    entry = {
                        "id": hint_id,
                        "kind": hint["kind"],
                        "target": hint["target"],
                        "zh": hint["zh"],
                        "en": hint.get("en") or "",
                    }
                    for field in ("sentence", "context", "lemma", "ipa", "pos", "example"):
                        if hint.get(field) is not None and hint.get(field) != "":
                            entry[field] = hint[field]
                    book_paragraph.setdefault("hints", []).append(entry)
                book_paragraphs.append(book_paragraph)

            book_unit["paragraphs"] = book_paragraphs
            if payload.get("quiz"):
                book_unit["quiz"] = payload["quiz"]
            if payload.get("grammar"):
                book_unit["grammar"] = payload["grammar"]
            book_units.append(book_unit)

        book_chapter = {
            "id": f"chapter-{number:02d}",
            "number": number,
            "title": chapter["title"],
            "units": book_units,
        }
        if chapter.get("unnumbered"):
            book_chapter["unnumbered"] = True
        book_chapters.append(book_chapter)

    book = {
        "schemaVersion": BOOK_SCHEMA_VERSION,
        "id": meta["id"],
        "title": meta["title"],
        "author": meta["author"],
        "description": meta["description"],
        "source": meta["source"],
        "chapters": book_chapters,
    }
    if meta.get("edition"):
        book["edition"] = meta["edition"]

    stats = _book_stats(book)
    gaps = gap_report(project, grammar)
    status = "complete" if not any(unit["gaps"] for unit in gaps["units"]) else (
        "sample" if any(not unit["gaps"] for unit in gaps["units"]) else "skeleton"
    )

    meta["wordCount"] = stats["words"]
    meta["contentStatus"] = status
    # Content date is fixed at creation (or set explicitly); rebuilding the same
    # content on another day must produce the same package bytes.
    meta["updatedAt"] = meta.get("contentUpdatedAt") or meta["updatedAt"] or today()
    project.save_meta(meta)

    from .project import atomic_write_text

    atomic_write_text(project.book_path, dump(book))
    _record_build_provenance(project, meta, stats)
    project.reports_dir.mkdir(parents=True, exist_ok=True)
    (project.reports_dir / "gap.json").write_text(dump(gaps), encoding="utf-8")
    return book


def _record_build_provenance(project: Project, meta: dict, stats: dict) -> None:
    """Keep the numbers a package hash depends on next to the source hashes."""
    from . import __version__

    provenance = project.load_provenance()
    provenance["build"] = {
        "bookgenVersion": __version__,
        "level": meta.get("level"),
        "targetWords": meta.get("unitTargetWords"),
        "contentMode": meta.get("contentMode") or "complete",
        "chapters": stats.get("chapters"),
        "units": stats.get("units"),
        "words": stats.get("words"),
        "contentUpdatedAt": meta.get("contentUpdatedAt"),
    }
    project.save_provenance(provenance)


def build_manifest(project: Project, book: dict) -> dict:
    meta = project.load_meta()
    manifest = manifest_for(meta, book, _book_stats(book)["words"])
    from .project import atomic_write_text

    atomic_write_text(project.manifest_path, dump(manifest))
    return manifest


def _book_stats(book: dict) -> dict:
    words = units = paragraphs = sentences = translated = 0
    for chapter in book.get("chapters", []):
        for unit in chapter.get("units", []):
            units += 1
            for paragraph in unit.get("paragraphs", []):
                paragraphs += 1
                words += word_count(paragraph["text"])
                for sentence in paragraph.get("sentences", []):
                    sentences += 1
                    if str(sentence.get("zh") or "").strip():
                        translated += 1
    return {"words": words, "units": units, "paragraphs": paragraphs, "sentences": sentences, "translated": translated}


def gap_report(project: Project, grammar: GrammarLibrary) -> dict:
    overlays = _payloads(project)
    units = []
    for unit in project.units():
        payload = overlays.get(unit.id, {})
        units.append({"id": unit.id, "gaps": unit_gaps(unit, payload, grammar)})
    missing = sum(len(unit["gaps"]) for unit in units)
    return {
        "bookId": project.load_meta()["id"],
        "generatedAt": date.today().isoformat(),
        "units": units,
        "completeUnits": sum(1 for unit in units if not unit["gaps"]),
        "totalUnits": len(units),
        "missingFields": missing,
    }


def validate_book(book: dict, manifest: dict, meta: dict, grammar: GrammarLibrary) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    errors.extend(f"meta.json: {message}" for message in meta_errors(meta))
    errors.extend(f"meta.json: {message}" for message in licence_errors(meta.get("licenses")))

    if book.get("schemaVersion") != BOOK_SCHEMA_VERSION:
        errors.append(f"book.schemaVersion must be {BOOK_SCHEMA_VERSION}")
    if book.get("id") != meta.get("id"):
        errors.append("book.id does not match meta.id")
    for field in ("title", "author"):
        if book.get(field) != meta.get(field):
            errors.append(f"book.{field} does not match meta.{field}")
    for language in ("zh", "en"):
        if not str((book.get("description") or {}).get(language) or "").strip():
            errors.append(f"book.description.{language} is empty")
    source = book.get("source") or {}
    for field in ("publisher", "note"):
        if not str(source.get(field) or "").strip():
            errors.append(f"book.source.{field} is empty")
    for field in ("title", "author"):
        if manifest.get(field) != book.get(field):
            errors.append(f"manifest.{field} does not match book.{field}")
    if manifest.get("bookId") != book.get("id"):
        errors.append("manifest.bookId does not match book.id")

    chapters = book.get("chapters") or []
    if not chapters:
        errors.append("book has no chapters")
    chapter_ids: set[str] = set()
    paragraph_ids: set[str] = set()
    unit_ids: set[str] = set()
    for expected, chapter in enumerate(chapters, start=1):
        if chapter.get("number") != expected:
            errors.append(f"chapter {chapter.get('id')} number must be {expected}")
        if chapter.get("id") in chapter_ids:
            errors.append(f"duplicate chapter id {chapter.get('id')}")
        chapter_ids.add(chapter.get("id"))
        if not str((chapter.get("title") or {}).get("zh") or "").strip() or not str((chapter.get("title") or {}).get("en") or "").strip():
            errors.append(f"chapter {chapter.get('id')} title needs zh and en")
        units = chapter.get("units") or []
        if not units:
            errors.append(f"chapter {chapter.get('id')} has no units")
        for unit_number, unit in enumerate(units, start=1):
            if unit.get("number") != unit_number:
                errors.append(f"unit {unit.get('id')} number must be {unit_number}")
            if unit.get("id") in unit_ids:
                errors.append(f"duplicate unit id {unit.get('id')}")
            unit_ids.add(unit.get("id"))
            if not unit.get("paragraphs"):
                errors.append(f"unit {unit.get('id')} has no paragraphs")
            unit_text = "\n\n".join(paragraph.get("text", "") for paragraph in unit.get("paragraphs", []))
            unit_sentences = [
                sentence
                for paragraph in unit.get("paragraphs", [])
                for sentence in paragraph.get("sentences", [])
            ]
            for paragraph in unit.get("paragraphs") or []:
                pid = paragraph.get("id")
                if pid in paragraph_ids:
                    errors.append(f"duplicate paragraph id {pid}")
                paragraph_ids.add(pid)
                text = paragraph.get("text") or ""
                if not text.strip():
                    errors.append(f"paragraph {pid} is empty")
                if HTML.search(text):
                    errors.append(f"paragraph {pid} contains HTML")
                if "sentences" in paragraph:
                    stored = [sentence.get("text") for sentence in paragraph["sentences"]]
                    if stored != split_sentences(text):
                        errors.append(f"paragraph {pid} sentences do not match the frozen splitter")
                hint_ids = set()
                for hint in paragraph.get("hints") or []:
                    if hint.get("id") in hint_ids:
                        errors.append(f"duplicate hint id {hint.get('id')}")
                    hint_ids.add(hint.get("id"))
                    if hint.get("kind") not in {"word", "phrase", "sentence"}:
                        errors.append(f"hint {hint.get('id')} has a bad kind")
                    if not str(hint.get("zh") or "").strip():
                        errors.append(f"hint {hint.get('id')} has an empty zh")
                    if str(hint.get("target") or "").lower() not in text.lower():
                        errors.append(f"hint {hint.get('id')} target is not in its paragraph")
                    if hint.get("sentence") is not None:
                        index = hint["sentence"]
                        if not isinstance(index, int) or not 1 <= index <= len(unit_sentences):
                            errors.append(f"hint {hint.get('id')} sentence is out of range")
                        elif str(hint.get("target") or "").lower() not in unit_sentences[index - 1].get("text", "").lower():
                            errors.append(f"hint {hint.get('id')} target is not in the sentence it points at")
            for index, item in enumerate(unit.get("quiz") or [], start=1):
                options = item.get("options") or []
                if len(options) < 2:
                    errors.append(f"quiz {index} in {unit.get('id')} needs at least two options")
                if not isinstance(item.get("answer"), int) or not 0 <= item["answer"] < len(options):
                    errors.append(f"quiz {index} in {unit.get('id')} answer is out of range")
                if item.get("sentence") is not None:
                    sentence_index = item["sentence"]
                    if not isinstance(sentence_index, int) or not 1 <= sentence_index <= len(unit_sentences):
                        errors.append(f"quiz {index} in {unit.get('id')} sentence is out of range")
                if not str((item.get("feedback") or {}).get("zh") or "").strip():
                    errors.append(f"quiz {index} in {unit.get('id')} feedback.zh is empty")
            grammar_entry = unit.get("grammar") or {}
            if grammar_entry:
                excerpt = str(grammar_entry.get("excerpt") or "")
                if not excerpt or excerpt not in unit_text:
                    errors.append(f"grammar excerpt in {unit.get('id')} is not in the unit text")
                if not _inline_text(grammar_entry.get("focus")):
                    errors.append(f"grammar in {unit.get('id')} has no focus")
                primary = (grammar_entry.get("pointIds") or [None])[0]
                if primary and not grammar.known(primary):
                    if not (grammar_entry.get("explain") and grammar_entry.get("form")):
                        errors.append(f"grammar point {primary} in {unit.get('id')} is unknown and has no explain + form")
                    else:
                        warnings.append(f"grammar point {primary} in {unit.get('id')} is unknown; using explain + form")

    computed = _status_from_book(book, grammar)
    if meta.get("contentStatus") != computed:
        errors.append(f"meta.contentStatus is {meta.get('contentStatus')!r}, expected {computed!r}")
    if manifest.get("contentStatus") != meta.get("contentStatus"):
        errors.append("manifest.contentStatus does not match meta.contentStatus")
    if manifest.get("wordCount") != _book_stats(book)["words"]:
        errors.append("manifest.wordCount does not match the rebuilt book")
    return errors, warnings


def _status_from_book(book: dict, grammar: GrammarLibrary) -> str:
    units = gap_report_units(book, grammar)
    if units and all(not unit["gaps"] for unit in units):
        return "complete"
    if any(not unit["gaps"] for unit in units):
        return "sample"
    return "skeleton"


def gap_report_units(book: dict, grammar: GrammarLibrary) -> list[dict]:
    """Recompute gaps from the built book (used for the status cross-check)."""
    units = []
    for chapter in book.get("chapters", []):
        for unit in chapter.get("units", []):
            gaps = []
            if not (unit.get("title") or {}).get("zh") or not (unit.get("title") or {}).get("en"):
                gaps.append("标题")
            if not (unit.get("introduction") or {}).get("zh") or not (unit.get("introduction") or {}).get("en"):
                gaps.append("导读")
            sentences_complete = all(
                paragraph.get("sentences")
                and all(str(sentence.get("zh") or "").strip() for sentence in paragraph["sentences"])
                for paragraph in unit.get("paragraphs", [])
            )
            if not sentences_complete:
                gaps.append("句译")
            if not unit.get("quiz"):
                gaps.append("测验")
            grammar_entry = unit.get("grammar") or {}
            primary = (grammar_entry.get("pointIds") or [None])[0]
            fallback = bool(_inline_text(grammar_entry.get("explain")) and _inline_text(grammar_entry.get("form")))
            if not _inline_text(grammar_entry.get("focus")) or not ((primary and grammar.known(primary)) or fallback):
                gaps.append("语法")
            units.append({"id": unit.get("id"), "gaps": gaps})
    return units
