"""bookgen command line.

Every command is non-interactive and idempotent: a GUI agent needs to be able to
run it, read JSON, and decide what next. `next` and `apply` are the two commands
an agent actually has to know.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .builder import build_book, build_manifest, gap_report, validate_book
from .draft import apply_drafts, load_grammar
from .ingest import detect_chapters, prepare
from .levels import UNIT_TARGET_WORDS, target_words
from .packager import pack as pack_package
from .paths import CEFR_LEVELS, data_file, sha256_of
from .project import CATEGORIES, Project, new_meta, slug, today
from .refs import Dictionary
from .structure import preview, split_ranges
from .worksheet import make_worksheet

LICENSE_TYPES = ("public-domain", "permission", "original", "personal-use")
STATUS_ORDER = {"readable": 0, "skeleton": 0, "sample": 1, "complete": 2}


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _print(value, as_json: bool = True) -> None:
    print(_json(value) if as_json else value)


def _project(args) -> Project:
    return Project(args.project)


def _grammar():
    return load_grammar()


def _read_source(args) -> str:
    if args.source_file:
        return Path(args.source_file).expanduser().read_text(encoding="utf-8", errors="replace")
    if args.text is not None:
        return args.text
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise SystemExit("provide --from <file>, --text <string>, or pipe the text on stdin")


def _license_from_args(args) -> dict:
    kind = args.license_type
    source = {"type": kind}
    if kind == "public-domain":
        regions = [region.strip().upper() for region in (args.public_domain or "").split(",") if region.strip()]
        if not regions:
            raise SystemExit("--public-domain CN,US is required for public-domain text")
        source["publicDomain"] = regions
    if kind in ("permission", "personal-use"):
        note = (args.license_note or "").strip()
        if not note:
            raise SystemExit(f"--license-note is required for {kind}")
        source["note"] = note
    elif args.license_note:
        source["note"] = args.license_note.strip()
    if args.source_url:
        source["url"] = args.source_url
    creator = {
        "type": "CC-BY-SA-4.0",
        "name": "Creative Commons Attribution-ShareAlike 4.0",
        "url": "https://creativecommons.org/licenses/by-sa/4.0/",
        "scope": "句译、导读、测验、提示、语法解析、长难句解析与版面",
    }
    return {"source": source, "creator": creator}


def cmd_init(args) -> int:
    project = _project(args)
    if project.meta_path.exists() and not args.force:
        raise SystemExit(f"{project.root} already has meta.json; use --force or another directory")

    raw = _read_source(args)
    cleaned = prepare(raw)
    chapters = detect_chapters(cleaned)
    title_en = (args.title_en or "").strip() or "Untitled"
    title_zh = (args.title_zh or "").strip() or title_en
    book_id = (args.book_id or "").strip() or slug(title_en)
    level = args.level
    target = target_words(level, args.target_words)
    licenses = _license_from_args(args)

    project.scaffold()
    project.save_chapters(chapters)
    project.save_provenance({
        "input": args.source_file or ("pasted text" if args.text is not None else "stdin"),
        "sha256": sha256_of(cleaned.encode("utf-8")),
        "chaptersSha256": sha256_of(project.chapters_path.read_bytes()),
        "preparedAt": today(),
        "license": licenses["source"],
    })
    source = {
        "publisher": args.source_publisher or "用户自备文本",
        "note": args.source_note or "由 bookgen 从用户提供的文本生成。",
    }
    if args.source_url:
        source["url"] = args.source_url
    meta = new_meta(
        book_id=book_id,
        title_zh=title_zh,
        title_en=title_en,
        author=args.author or "Unknown",
        creator=args.creator or "Pagelence user",
        level=level,
        target=target,
        licenses=licenses,
        description_zh=args.description_zh or f"《{title_zh}》的英文原文。",
        description_en=args.description_en or f"The English text of {title_en}.",
        source=source,
        category=CATEGORIES[args.category],
    )
    project.save_meta(meta)

    ranges, flat = split_ranges(chapters, target)
    meta["unitRanges"] = ranges
    meta["wordCount"] = max(1, sum(item["words"] for item in flat))
    project.save_meta(meta)
    stats = preview(flat, target)

    _print({
        "ok": True,
        "project": str(project.root),
        "bookId": book_id,
        "level": level,
        "targetWords": target,
        "chapters": len(chapters),
        "units": stats["units"],
        "words": meta["wordCount"],
        "unitWords": stats,
        "next": "bookgen next",
    }, args.json)
    return 0


def cmd_split(args) -> int:
    project = _project(args)
    meta = project.load_meta()
    chapters = project.load_chapters()
    target = target_words(meta["level"], meta.get("unitTargetWords"))
    ranges, flat = split_ranges(chapters, target)
    meta["unitRanges"] = ranges
    meta["wordCount"] = max(1, sum(item["words"] for item in flat))
    project.save_meta(meta)
    _print({"ok": True, "unitRanges": ranges, "preview": preview(flat, target)}, args.json)
    return 0


def _build(project: Project, grammar):
    try:
        book = build_book(project, grammar)
    except ValueError as error:
        return None, None, [str(error)], []
    manifest = build_manifest(project, book)
    meta = project.load_meta()
    errors, warnings = validate_book(book, manifest, meta, grammar)
    return book, manifest, errors, warnings


def cmd_build(args) -> int:
    project = _project(args)
    grammar = _grammar()
    book, manifest, errors, warnings = _build(project, grammar)
    result = {
        "ok": not errors,
        "book": str(project.book_path),
        "manifest": str(project.manifest_path),
        "contentStatus": manifest["contentStatus"],
        "units": sum(len(chapter["units"]) for chapter in book["chapters"]),
        "wordCount": manifest["wordCount"],
        "errors": errors,
        "warnings": warnings,
    }
    _print(result, args.json)
    return 0 if not errors else 1


def cmd_validate(args) -> int:
    return cmd_build(args)


def cmd_gaps(args) -> int:
    project = _project(args)
    grammar = _grammar()
    report = gap_report(project, grammar)
    if args.json:
        _print(report, True)
    else:
        print(f"{report['completeUnits']}/{report['totalUnits']} units complete")
        for unit in report["units"]:
            if unit["gaps"]:
                print(f"  {unit['id']}: {', '.join(unit['gaps'])}")
    return 0


def cmd_status(args) -> int:
    project = _project(args)
    if not project.exists:
        _print({"ok": False, "message": "no meta.json; run bookgen init"}, True)
        return 1
    meta = project.load_meta()
    result = {
        "ok": True,
        "bookId": meta["id"],
        "level": meta["level"],
        "contentStatus": meta.get("contentStatus"),
        "wordCount": meta.get("wordCount"),
        "unitTargetWords": meta.get("unitTargetWords"),
        "hasRanges": bool(meta.get("unitRanges")),
        "drafts": [path.name for path in project.draft_files()],
        "package": None,
    }
    if project.meta_path.exists() and meta.get("unitRanges"):
        report = gap_report(project, _grammar())
        result["completeUnits"] = report["completeUnits"]
        result["totalUnits"] = report["totalUnits"]
        result["missingFields"] = report["missingFields"]
    package = project.dist_dir / f"{meta['id']}.pagelence"
    if package.is_file():
        result["package"] = {
            "path": str(package),
            "sha256": sha256_of(package.read_bytes()),
            "sizeBytes": package.stat().st_size,
        }
    _print(result, True)
    return 0


def cmd_worksheet(args) -> int:
    project = _project(args)
    grammar = _grammar()
    unit = project.unit(args.unit)
    dictionary = None if args.no_dictionary else Dictionary()
    sheet = make_worksheet(project, unit, grammar, dictionary)
    if args.json:
        _print(sheet, True)
    else:
        print(sheet["prompt"])
    return 0


def cmd_apply(args) -> int:
    project = _project(args)
    grammar = _grammar()
    drafts = project.read_drafts()
    if not drafts:
        _print({"ok": False, "applied": [], "errors": [{"code": "NO_DRAFTS", "message": "drafts/ has no JSON files"}]}, True)
        return 1
    result = apply_drafts(project, drafts, grammar)
    report = gap_report(project, grammar)
    result["ok"] = not result["errors"]
    result["completeUnits"] = report["completeUnits"]
    result["totalUnits"] = report["totalUnits"]
    if result["ok"]:
        archive = project.drafts_dir / "applied"
        archive.mkdir(parents=True, exist_ok=True)
        stamp = today()
        for path in project.draft_files():
            target = archive / f"{stamp}-{path.name}"
            index = 2
            while target.exists():
                target = archive / f"{stamp}-{path.stem}-{index}{path.suffix}"
                index += 1
            path.replace(target)
    _print(result, True)
    return 0 if result["ok"] else 1


def _complete_units(project: Project, grammar) -> list[str]:
    report = gap_report(project, grammar)
    return [unit["id"] for unit in report["units"] if not unit["gaps"]]


def cmd_next(args) -> int:
    project = _project(args)
    if not project.exists:
        _print({
            "action": "intake",
            "message": "先补齐三个问题，再运行 bookgen init。",
            "questions": [
                {"id": "level", "question": "这本书按哪个 CEFR 等级做？", "options": list(UNIT_TARGET_WORDS)},
                {"id": "license", "question": "正文的权利状态？", "options": list(LICENSE_TYPES)},
                {"id": "creator", "question": "制作者署名写什么？"},
            ],
        }, True)
        return 0

    meta = project.load_meta()
    grammar = _grammar()
    if not meta.get("unitRanges"):
        chapters = project.load_chapters()
        target = target_words(meta["level"], meta.get("unitTargetWords"))
        ranges, flat = split_ranges(chapters, target)
        meta["unitRanges"] = ranges
        meta["wordCount"] = max(1, sum(item["words"] for item in flat))
        project.save_meta(meta)

    if project.draft_files():
        _print({
            "action": "apply",
            "drafts": [path.name for path in project.draft_files()],
            "message": "drafts/ 有未合并的草稿，先运行 bookgen apply。",
        }, True)
        return 0

    report = gap_report(project, grammar)
    pending = [unit for unit in report["units"] if unit["gaps"]]
    progress = {"completeUnits": report["completeUnits"], "totalUnits": report["totalUnits"]}

    if args.mode == "readable" or not pending:
        book, manifest, errors, warnings = _build(project, grammar)
        if errors:
            _print({"action": "error", "errors": errors, "warnings": warnings}, True)
            return 1
        minimum = args.min_status or ("readable" if args.mode == "readable" else "complete")
        if STATUS_ORDER[manifest["contentStatus"]] < STATUS_ORDER[minimum]:
            _print({
                "action": "review",
                "message": f"contentStatus {manifest['contentStatus']} is below --min-status {minimum}",
                "issues": report,
            }, True)
            return 0
        package = pack_package(project, book, manifest)
        _print({
            "action": "done",
            "package": package["package"],
            "sha256": package["sha256"],
            "sizeBytes": package["sizeBytes"],
            "contentStatus": manifest["contentStatus"],
            "wordCount": manifest["wordCount"],
            "units": progress["totalUnits"],
            "complete": f"{progress['completeUnits']}/{progress['totalUnits']}",
        }, True)
        return 0

    unit = project.unit(pending[0]["id"])
    dictionary = None if args.no_dictionary else Dictionary()
    sheet = make_worksheet(project, unit, grammar, dictionary)
    sheet["progress"] = progress
    sheet["remaining"] = len(pending)
    sheet["message"] = "把 prompt 交给模型，写 drafts/<unitId>.json，再运行 bookgen apply。"
    _print(sheet, True)
    return 0


def cmd_pack(args) -> int:
    project = _project(args)
    grammar = _grammar()
    book, manifest, errors, warnings = _build(project, grammar)
    if errors:
        _print({"ok": False, "errors": errors, "warnings": warnings}, True)
        return 1
    minimum = args.min_status
    if STATUS_ORDER[manifest["contentStatus"]] < STATUS_ORDER[minimum]:
        _print({
            "ok": False,
            "message": f"contentStatus {manifest['contentStatus']} is below --min-status {minimum}",
            "gaps": gap_report(project, grammar),
        }, True)
        return 1
    result = pack_package(project, book, manifest)
    result.update({"ok": True, "contentStatus": manifest["contentStatus"], "warnings": warnings})
    _print(result, True)
    return 0


def cmd_doctor(args) -> int:
    grammar = _grammar()
    dictionary_path = data_file("third-party/dictionaries/ecdict.json")
    dictionary = Dictionary(dictionary_path) if dictionary_path else None
    _print({
        "ok": True,
        "version": __version__,
        "python": sys.version.split()[0],
        "grammarPoints": len(grammar.points),
        "dictionaryEntries": len(dictionary.entries) if dictionary else 0,
        "data": {
            "grammar": str(data_file("grammar/grammar-library.json") or ""),
            "dictionary": str(dictionary_path or ""),
        },
        "levels": UNIT_TARGET_WORDS,
    }, True)
    return 0


def cmd_serve(args) -> int:
    _print({"ok": False, "message": "WebUI 在 M2 实现；现在请用 bookgen next / apply。"}, True)
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bookgen", description="Make a Pagelence book package from plain text.")
    parser.add_argument("--version", action="version", version=f"bookgen {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def project_arg(command):
        command.add_argument("project", nargs="?", default=".", help="book project directory")
        command.add_argument("--json", action="store_true", help="machine-readable output")

    init = sub.add_parser("init", help="create a project from text")
    project_arg(init)
    init.add_argument("--from", dest="source_file", help="read the text from this file")
    init.add_argument("--text", help="the text itself")
    init.add_argument("--book-id")
    init.add_argument("--title-zh")
    init.add_argument("--title-en")
    init.add_argument("--author", default="Unknown")
    init.add_argument("--creator", default="Pagelence user")
    init.add_argument("--level", default="B1", choices=sorted(CEFR_LEVELS))
    init.add_argument("--target-words", type=int)
    init.add_argument("--license-type", required=True, choices=LICENSE_TYPES)
    init.add_argument("--license-note")
    init.add_argument("--public-domain")
    init.add_argument("--source-url")
    init.add_argument("--source-publisher")
    init.add_argument("--source-note")
    init.add_argument("--description-zh")
    init.add_argument("--description-en")
    init.add_argument("--category", default="other", choices=sorted(CATEGORIES))
    init.add_argument("--force", action="store_true")
    init.set_defaults(func=cmd_init)

    split = sub.add_parser("split", help="freeze unit ranges")
    project_arg(split)
    split.set_defaults(func=cmd_split)

    nxt = sub.add_parser("next", help="advance the state machine")
    project_arg(nxt)
    nxt.add_argument("--mode", choices=("complete", "readable"), default="complete")
    nxt.add_argument("--min-status", choices=("readable", "sample", "complete"))
    nxt.add_argument("--no-dictionary", action="store_true")
    nxt.set_defaults(func=cmd_next)

    sheet = sub.add_parser("worksheet", help="print one unit's prompt")
    project_arg(sheet)
    sheet.add_argument("unit")
    sheet.add_argument("--no-dictionary", action="store_true")
    sheet.set_defaults(func=cmd_worksheet)

    apply_cmd = sub.add_parser("apply", help="validate and merge drafts")
    project_arg(apply_cmd)
    apply_cmd.set_defaults(func=cmd_apply)

    build = sub.add_parser("build", help="write book.json and manifest.json")
    project_arg(build)
    build.set_defaults(func=cmd_build)

    validate = sub.add_parser("validate", help="rebuild and validate")
    project_arg(validate)
    validate.set_defaults(func=cmd_validate)

    gaps = sub.add_parser("gaps", help="per-unit missing content")
    project_arg(gaps)
    gaps.set_defaults(func=cmd_gaps)

    packing = sub.add_parser("pack", help="write the .pagelence package")
    project_arg(packing)
    packing.add_argument("--min-status", choices=("readable", "sample", "complete"), default="readable")
    packing.set_defaults(func=cmd_pack)

    status = sub.add_parser("status", help="project status")
    project_arg(status)
    status.set_defaults(func=cmd_status)

    doctor = sub.add_parser("doctor", help="check environment and data")
    project_arg(doctor)
    doctor.set_defaults(func=cmd_doctor)

    serve = sub.add_parser("serve", help="local WebUI (M2)")
    project_arg(serve)
    serve.set_defaults(func=cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, KeyError, OSError) as error:
        _print({"ok": False, "error": str(error)}, True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
