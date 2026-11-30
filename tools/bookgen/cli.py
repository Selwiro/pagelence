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
from .contract import inspect_bytes
from .draft import apply_drafts, load_grammar
from .levels import UNIT_TARGET_WORDS, target_words
from .licenses import CREATOR_TYPES, creator_license, source_license
from .packager import package_entries, pack as pack_package, write_zip
from .paths import CEFR_LEVELS, data_file, sha256_of
from .creator import create_project
from .project import CATEGORIES, Project, today
from .refs import Dictionary
from .structure import preview, split_ranges
from .worksheet import make_worksheet

LICENSE_TYPES = ("public-domain", "permission", "original", "personal-use", "custom")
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
    source = source_license(
        args.license_type,
        regions=args.public_domain or "",
        note=args.license_note or "",
        url=args.source_url or "",
        custom_name=getattr(args, "source_custom_name", "") or "",
    )
    creator = creator_license(
        args.creator_license,
        name=args.creator_name or "",
        url=args.creator_url or "",
        text=args.creator_text or "",
    )
    return {"source": source, "creator": creator}


def cmd_init(args) -> int:
    chapters = None
    epub_meta: dict = {}
    input_sha = None
    source_path = Path(args.source_file).expanduser() if args.source_file else None
    if source_path and source_path.suffix.lower() == ".epub":
        from .epub import extract_chapters

        chapters, epub_meta = extract_chapters(source_path)
        raw = ""
        input_sha = sha256_of(source_path.read_bytes())
        input_name = str(source_path)
        title_en = args.title_en or epub_meta.get("title") or "Untitled"
        author = epub_meta.get("author") if args.author == "Unknown" else args.author
    else:
        raw = _read_source(args)
        input_name = args.source_file or ("pasted text" if args.text is not None else "stdin")
        title_en = args.title_en or "Untitled"
        author = args.author or "Unknown"

    licenses = _license_from_args(args)
    source = {
        "publisher": args.source_publisher or "用户自备文本",
        "note": args.source_note or "由 bookgen 从用户提供的文本生成。",
    }
    if args.source_url:
        source["url"] = args.source_url
    result = create_project(
        args.project,
        raw,
        title_en=title_en,
        title_zh=args.title_zh or "",
        author=author or "Unknown",
        creator=args.creator or "Pagelence user",
        level=args.level,
        licenses=licenses,
        target_words=args.target_words,
        category=args.category,
        source=source,
        description_zh=args.description_zh or "",
        description_en=args.description_en or "",
        input_name=input_name,
        book_id=args.book_id or "",
        chapters=chapters,
        input_sha256=input_sha,
        content_mode=args.content_mode,
        content_date=getattr(args, "content_date", None),
        level_note=getattr(args, "level_note", "") or "",
        force=args.force,
        source_format="epub" if source_path and source_path.suffix.lower() == ".epub" else "text",
    )
    result["next"] = "bookgen next"
    _print(result, args.json)
    return 0


def cmd_split(args) -> int:
    from datetime import datetime

    project = _project(args)
    meta = project.load_meta()
    chapters = project.load_chapters()
    target = target_words(meta["level"], meta.get("unitTargetWords"))
    backup = None
    if meta.get("unitRanges") and project.overlays():
        # Re-freezing the structure moves unit ids; the old translations belong
        # to the old ranges, so archive them instead of letting them point at
        # different paragraphs.
        backup = project.backup_previous(datetime.now().strftime("%Y%m%d-%H%M%S"))
    ranges, flat = split_ranges(chapters, target)
    meta["unitRanges"] = ranges
    meta["wordCount"] = max(1, sum(item["words"] for item in flat))
    project.save_meta(meta)
    _print({
        "ok": True,
        "unitRanges": ranges,
        "preview": preview(flat, target),
        **({"backup": str(backup)} if backup else {}),
    }, args.json)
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


def contract_report(project: Project, book: dict, manifest: dict) -> dict:
    """Run the same final-ZIP check `pack` will run, without writing a file."""
    meta = project.load_meta()
    entries = package_entries(meta, project.book_path.read_bytes(), manifest)
    return inspect_bytes(write_zip(entries), str(project.root))


def cmd_build(args) -> int:
    project = _project(args)
    grammar = _grammar()
    book, manifest, errors, warnings = _build(project, grammar)
    contract = None
    if book and manifest and not errors:
        contract = contract_report(project, book, manifest)
        errors = list(errors) + list(contract["errors"])
    result = {
        "ok": not errors,
        "book": str(project.book_path),
        "manifest": str(project.manifest_path),
        "contentStatus": manifest["contentStatus"],
        "units": sum(len(chapter["units"]) for chapter in book["chapters"]),
        "wordCount": manifest["wordCount"],
        "errors": errors,
        "warnings": warnings,
        "format": contract["format"] if contract else None,
        "issues": contract["issues"] if contract else [],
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
        "contentMode": meta.get("contentMode") or "complete",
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
    result = apply_drafts(project, drafts, grammar, mode=args.mode)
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

    mode = args.mode
    if mode == "complete" and meta.get("contentMode") == "readable":
        mode = "readable"
    report = gap_report(project, grammar)
    pending = [unit for unit in report["units"] if unit["gaps"]]
    progress = {"completeUnits": report["completeUnits"], "totalUnits": report["totalUnits"]}

    if mode == "readable" or not pending:
        book, manifest, errors, warnings = _build(project, grammar)
        if errors:
            _print({"action": "error", "errors": errors, "warnings": warnings}, True)
            return 1
        minimum = args.min_status or ("readable" if mode == "readable" else "complete")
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
            "contentMode": meta.get("contentMode") or "complete",
            "packageKind": "readable" if mode == "readable" else "complete",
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


def cmd_builtin(args) -> int:
    from .builtin import builtin_books, check_builtin, pack_builtin

    if args.check:
        result = check_builtin()
    elif args.id == "all":
        result = {"ok": True, "books": [pack_builtin(item["id"], args.out) for item in builtin_books()]}
    else:
        result = pack_builtin(args.id, args.out)
    _print(result, True)
    return 0 if result.get("ok") else 1


def cmd_lint(args) -> int:
    from .lint import lint_project

    project = _project(args)
    report = lint_project(project)
    if args.json:
        _print(report, True)
    else:
        print(f"{report['completeUnits']}/{report['units']} units complete; {len(report['issues'])} issue(s)")
        for issue in report["issues"]:
            print(f"  [{issue['severity']}] {issue['unitId']} {issue['code']}: {issue['message']}")
    return 0


def cmd_share(args) -> int:
    from .share import share

    if not args.url_base and not args.local:
        raise ValueError("share 需要明确二选一：发布书源给 --url-base https://…，只导出本地包加 --local")
    project = _project(args)
    result = share(
        project,
        args.out,
        url_base=args.url_base,
        allow_permission=args.allow_permission,
        min_status=args.min_status,
        local_only=True if args.local else None,
    )
    _print(result, True)
    return 0


def cmd_inspect_package(args) -> int:
    from .packager import inspect_package

    result = inspect_package(args.package)
    _print(result, True)
    return 0 if result["ok"] else 1


def cmd_repair_package(args) -> int:
    from .packager import PackageError, repair_package

    try:
        result = repair_package(args.package, args.out)
    except PackageError as error:
        _print({"ok": False, "error": str(error), "issues": error.issues}, True)
        return 1
    _print(result, True)
    return 0 if result.get("ok") else 1


def cmd_info(args) -> int:
    from .assessment import assess_file

    regions = [region.strip().upper() for region in args.region.split(",") if region.strip()]
    result = assess_file(
        args.source_file,
        title=args.title or "",
        author=args.author or "",
        author_death=args.author_death,
        published=args.published,
        regions=regions,
        lexile=args.lexile,
        atos=args.atos,
        cefr_label=args.cefr,
        grade=args.grade,
    )
    _print(result, True)
    return 0


def cmd_lookup(args) -> int:
    from .lookup import search_metadata, search_public_domain

    if args.metadata:
        results = search_metadata(args.query)
        source = results[0]["source"] if results else "openlibrary"
        _print({"ok": True, "source": source, "results": results}, True)
        return 0
    results = search_public_domain(args.query)
    _print({
        "ok": True,
        "source": "gutenberg",
        "results": results,
        "message": "只有公版书能直接取正文；非公版请让用户提供文本或授权。",
    }, True)
    return 0


def cmd_fetch(args) -> int:
    from .lookup import fetch_public_domain

    result = fetch_public_domain(args.gutenberg_id, args.out)
    _print({"ok": True, **result}, True)
    return 0


def cmd_portable(args) -> int:
    from .portable import build_portable

    _print(build_portable(Path(args.out)), True)
    return 0


def cmd_serve(args) -> int:
    from .webui import serve

    return serve(
        args.workspace,
        host=args.host,
        port=args.port,
        open_browser=not args.no_open,
    )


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
    init.add_argument("--creator", default="Pagelence user", help="制作者署名")
    init.add_argument("--creator-license", choices=CREATOR_TYPES, default="CC-BY-SA-4.0",
                      help="书籍包内容许可（与 WebUI 同一套参数）")
    init.add_argument("--creator-name", help="许可名称（自定义/保留所有权利时必填）")
    init.add_argument("--creator-url")
    init.add_argument("--creator-text", help="自定义许可条款")
    init.add_argument("--level", required=True, choices=sorted(CEFR_LEVELS))
    init.add_argument("--target-words", type=int)
    init.add_argument("--license-type", required=True, choices=LICENSE_TYPES)
    init.add_argument("--license-note")
    init.add_argument("--public-domain")
    init.add_argument("--source-custom-name", help="自定义原书许可名称")
    init.add_argument("--source-url")
    init.add_argument("--source-publisher")
    init.add_argument("--source-note")
    init.add_argument("--description-zh")
    init.add_argument("--description-en")
    init.add_argument("--category", default="other", choices=sorted(CATEGORIES))
    init.add_argument("--content-mode", choices=("complete", "readable"), default="complete",
                      help="complete generates study content; readable only structures the text")
    init.add_argument("--force", action="store_true")
    init.add_argument("--content-date", help="内容日期 YYYY-MM-DD（默认今天；固定后同一内容可复建同一包）")
    init.add_argument("--level-note", help="等级依据，例如 Lexile 860L / ATOS 5.1；写进 manifest")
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
    apply_cmd.add_argument("--mode", choices=("merge", "replace", "regenerate"), default="merge",
                           help="merge keeps fields the draft omits; replace overwrites; regenerate archives first")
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

    builtin = sub.add_parser("builtin", help="package the shipped books")
    builtin.add_argument("--id", default="all")
    builtin.add_argument("--out", default="dist/builtin")
    builtin.add_argument("--check", action="store_true")
    builtin.set_defaults(func=cmd_builtin)

    lint = sub.add_parser("lint", help="style report for a project")
    project_arg(lint)
    lint.set_defaults(func=cmd_lint)

    share = sub.add_parser("share", help="write a package and catalog entry")
    project_arg(share)
    share.add_argument("--out", default="dist/share")
    share.add_argument("--url-base", default="", help="public base URL for package files")
    share.add_argument("--allow-permission", action="store_true")
    share.add_argument("--min-status", choices=("readable", "sample", "complete"), default="complete")
    share.add_argument("--local", action="store_true",
                       help="只导出本地包与相对 catalog；发布书源必须给 HTTPS --url-base")
    share.set_defaults(func=cmd_share)

    inspect = sub.add_parser("inspect-package", help="diagnose a .pagelence package")
    inspect.add_argument("package")
    inspect.set_defaults(func=cmd_inspect_package)

    repair = sub.add_parser("repair-package", help="remove Gutenberg text appended to book.json")
    repair.add_argument("package")
    repair.add_argument("--out")
    repair.set_defaults(func=cmd_repair_package)

    info = sub.add_parser("info", help="pre-flight facts for a local book file")
    info.add_argument("--from", dest="source_file", required=True)
    info.add_argument("--title")
    info.add_argument("--author")
    info.add_argument("--author-death", type=int)
    info.add_argument("--published", type=int)
    info.add_argument("--region", default="CN,US")
    info.add_argument("--lexile", type=int)
    info.add_argument("--atos", type=float)
    info.add_argument("--cefr", help="publisher/graded label, e.g. B1")
    info.add_argument("--grade", type=float, help="US grade level")
    info.add_argument("--json", action="store_true")
    info.set_defaults(func=cmd_info)

    lookup = sub.add_parser("lookup", help="search public-domain titles")
    lookup.add_argument("query")
    lookup.add_argument("--metadata", action="store_true", help="search OpenLibrary metadata instead")
    lookup.set_defaults(func=cmd_lookup)

    fetch = sub.add_parser("fetch", help="download a Gutenberg text into input/")
    fetch.add_argument("gutenberg_id", type=int)
    fetch.add_argument("--out", default="input/book.txt")
    fetch.set_defaults(func=cmd_fetch)

    portable = sub.add_parser("portable", help="build a self-contained kit zip")
    portable.add_argument("--out", default="dist/bookgen-kit.zip")
    portable.set_defaults(func=cmd_portable)

    serve = sub.add_parser("serve", help="local WebUI")
    serve.add_argument("workspace", nargs="?", default="books", help="directory holding book projects")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--no-open", action="store_true", help="do not open a browser")
    serve.set_defaults(func=cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    from .config import load_config
    from .lookup import set_proxy

    set_proxy(load_config().proxy)
    try:
        return args.func(args)
    except (ValueError, KeyError, OSError, RuntimeError) as error:
        _print({"ok": False, "error": str(error)}, True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
