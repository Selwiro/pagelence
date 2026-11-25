"""Deterministic `.pagelence` packaging (package format 2)."""

from __future__ import annotations

import copy
import io
import json
import zipfile
from pathlib import Path

from .paths import sha256_of
from .project import Project, today

MAX_PACKAGE_BYTES = 8 * 1024 * 1024
MAX_ENTRY_BYTES = 6 * 1024 * 1024
MAX_ENTRIES = 8
ENTRY_NAMES = {
    "manifest.json",
    "book.json",
    "LICENSE-SOURCE.txt",
    "LICENSE-CREATOR.txt",
    "cover.jpg",
}


def license_texts(meta: dict) -> dict[str, bytes]:
    source = meta["licenses"]["source"]
    creator = meta["licenses"]["creator"]

    source_lines = [
        "Pagelence 书籍包 · 原书来源与权利声明",
        "",
        f"书名：{meta['title']['zh']} / {meta['title']['en']}",
        f"作者：{meta['author']}",
        f"类型：{source.get('type')}",
    ]
    if source.get("publicDomain"):
        source_lines.append("公版地区：" + ", ".join(source["publicDomain"]))
    if source.get("note"):
        source_lines.append(f"说明：{source['note']}")
    if source.get("url"):
        source_lines.append(f"链接：{source['url']}")
    if source.get("type") == "personal-use":
        source_lines += [
            "",
            "本包仅限制作者本人阅读，请勿复制、分享、上传至任何书源或用于分发。",
        ]
    source_lines += ["", f"生成日期：{today()}", ""]

    creator_lines = [
        "Pagelence 书籍包 · 本版内容许可",
        "",
        f"制作者：{meta.get('creator')}",
        f"类型：{creator.get('type')}",
    ]
    if creator.get("name"):
        creator_lines.append(f"名称：{creator['name']}")
    if creator.get("url"):
        creator_lines.append(f"链接：{creator['url']}")
    if creator.get("scope"):
        creator_lines.append(f"范围：{creator['scope']}")
    if creator.get("note"):
        creator_lines.append(f"说明：{creator['note']}")
    if creator.get("text"):
        creator_lines += ["", "条款：", str(creator["text"]).strip()]
    creator_lines += ["", f"生成日期：{today()}", ""]

    return {
        "LICENSE-SOURCE.txt": "\n".join(source_lines).encode("utf-8"),
        "LICENSE-CREATOR.txt": "\n".join(creator_lines).encode("utf-8"),
    }


def manifest_with_files(meta: dict, manifest: dict) -> dict:
    """Point both licences at the files the package always carries."""
    manifest = copy.deepcopy(manifest)
    for key, name in (("source", "LICENSE-SOURCE.txt"), ("creator", "LICENSE-CREATOR.txt")):
        licence = manifest["licenses"][key]
        if not licence.get("text"):
            licence["file"] = name
    return manifest


def write_zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, entries[name])
    return buffer.getvalue()


def parse_json_entry(name: str, data: bytes):
    """Parse a package JSON entry and raise a readable error with context."""
    import json as _json

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{name} 不是 UTF-8：{error}") from error
    try:
        value = _json.loads(text)
    except _json.JSONDecodeError as error:
        context = text[max(0, error.pos - 40):error.pos + 40].replace("\n", "\\n")
        raise ValueError(
            f"{name} 不是合法 JSON（offset {error.pos}）：{error.msg}；附近内容：{context!r}"
        ) from error
    if not isinstance(value, dict):
        raise ValueError(f"{name} 顶层必须是对象")
    return value


def inspect_package(path: Path | str) -> dict:
    import zipfile

    path = Path(path)
    if not path.is_file():
        raise ValueError(f"找不到包：{path}")
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        entries = {name: archive.read(name) for name in names}
    report = {
        "ok": True,
        "package": str(path),
        "sizeBytes": path.stat().st_size,
        "entries": [{"name": name, "sizeBytes": len(data)} for name, data in entries.items()],
        "json": {},
        "errors": [],
    }
    for name in ("manifest.json", "book.json"):
        if name not in entries:
            report["errors"].append(f"缺少 {name}")
            continue
        try:
            value = parse_json_entry(name, entries[name])
            report["json"][name] = {
                "schemaVersion": value.get("schemaVersion"),
                "id": value.get("bookId") or value.get("id"),
                "chapters": len(value.get("chapters") or []),
            }
        except ValueError as error:
            report["ok"] = False
            report["errors"].append(str(error))
    if report["errors"]:
        report["ok"] = False
    return report


def _looks_like_book(value) -> bool:
    return (
        isinstance(value, dict)
        and value.get("schemaVersion") == 3
        and isinstance(value.get("id"), str)
        and isinstance(value.get("chapters"), list)
    )


def repair_package(path: Path | str, out: Path | str | None = None) -> dict:
    """Repair a book.json surrounded by Gutenberg header/footer text."""
    import json as _json
    import re
    import zipfile

    path = Path(path)
    with zipfile.ZipFile(path) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    if "book.json" not in entries:
        raise ValueError("包里没有 book.json")
    if "manifest.json" not in entries:
        raise ValueError("包里没有 manifest.json")
    parse_json_entry("manifest.json", entries["manifest.json"])

    text = entries["book.json"].decode("utf-8", "replace")
    decoder = _json.JSONDecoder()
    starts = [0] + [match.start() for match in re.finditer(r"\{", text)]
    value = None
    prefix = suffix = ""
    for start in starts:
        try:
            candidate, end = decoder.raw_decode(text[start:])
        except _json.JSONDecodeError:
            continue
        if not _looks_like_book(candidate):
            continue
        before = text[:start]
        after = text[start + end:]
        if not before.strip() and not after.strip():
            return {"ok": True, "repaired": False, "message": "book.json 已经是合法 JSON，不需要修复"}
        markers = (before + after).upper()
        if "***" in markers or "PROJECT GUTENBERG" in markers:
            value, prefix, suffix = candidate, before, after
            break
    if value is None:
        raise ValueError(
            "book.json 里找不到「合法 Book 对象 + Gutenberg 标记」的结构；无法自动修复，请用 build/pack 重新生成"
        )

    fixed = _json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    entries["book.json"] = fixed
    data = write_zip(entries)
    out = Path(out) if out else path.with_name(path.stem + "-fixed.pagelence")
    out.write_bytes(data)
    return {
        "ok": True,
        "repaired": True,
        "package": str(out),
        "sizeBytes": len(data),
        "removedBytes": len(text.encode("utf-8")) - len(fixed),
        "removedSnippet": (prefix + suffix).strip()[:120],
        "sha256": sha256_of(data),
    }


def check_entries(entries: dict[str, bytes]) -> list[str]:
    errors = []
    if len(entries) > MAX_ENTRIES:
        errors.append(f"package has {len(entries)} entries, the limit is {MAX_ENTRIES}")
    for name, data in entries.items():
        if name not in ENTRY_NAMES:
            errors.append(f"unexpected entry {name}")
        if len(data) > MAX_ENTRY_BYTES:
            errors.append(f"entry {name} is {len(data)} bytes, the limit is {MAX_ENTRY_BYTES}")
    for required in ("manifest.json", "book.json"):
        if required not in entries:
            errors.append(f"missing {required}")
    return errors


def package_entries(meta: dict, book_bytes: bytes, manifest: dict) -> dict[str, bytes]:
    entries = {"book.json": book_bytes}
    entries.update(license_texts(meta))
    manifest = manifest_with_files(meta, manifest)
    entries["manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    return entries


def pack(project: Project, book: dict, manifest: dict) -> dict:
    meta = project.load_meta()
    entries = package_entries(meta, project.book_path.read_bytes(), manifest)
    project.manifest_path.write_bytes(entries["manifest.json"])
    parse_json_entry("book.json", entries["book.json"])
    parse_json_entry("manifest.json", entries["manifest.json"])
    errors = check_entries(entries)
    if errors:
        raise ValueError("; ".join(errors))
    uncompressed = sum(len(data) for data in entries.values())
    if uncompressed > 12 * 1024 * 1024:
        raise ValueError(f"uncompressed package is {uncompressed} bytes, the limit is 12 MiB")

    data = write_zip(entries)
    if len(data) > MAX_PACKAGE_BYTES:
        raise ValueError(f"package is {len(data)} bytes, the limit is {MAX_PACKAGE_BYTES}")

    project.dist_dir.mkdir(parents=True, exist_ok=True)
    path = project.dist_dir / f"{book['id']}.pagelence"
    path.write_bytes(data)
    return {
        "package": str(path),
        "sha256": sha256_of(data),
        "sizeBytes": len(data),
        "entries": sorted(entries),
    }


def read_entries(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}
