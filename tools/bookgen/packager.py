"""Deterministic `.pagelence` packaging (package format 2).

The last step asks the shared acceptance contract in `contract.py` to read the
finished ZIP bytes. `pack`, `inspect-package` and `repair-package` therefore
answer the same question the Android reader asks, instead of three partial
checks that can disagree.
"""

from __future__ import annotations

import copy
import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path

from . import contract
from .contract import (
    ENTRY_NAMES,
    MAX_ENTRY_BYTES,
    MAX_PACKAGE_BYTES,
    MAX_UNCOMPRESSED_BYTES,
    PackageError,
    inspect_bytes,
    parse_json_entry,
)
from .paths import sha256_of
from .project import Project, atomic_write_bytes

__all__ = [
    "ENTRY_NAMES",
    "MAX_ENTRY_BYTES",
    "MAX_PACKAGE_BYTES",
    "MAX_UNCOMPRESSED_BYTES",
    "PackageError",
    "check_entries",
    "inspect_bytes",
    "inspect_package",
    "license_texts",
    "manifest_with_files",
    "pack",
    "package_entries",
    "parse_json_entry",
    "read_entries",
    "repair_package",
    "write_zip",
]


def _content_date(meta: dict) -> str:
    """The date stored in the licences and the manifest.

    It is fixed when the project is created (or when `contentUpdatedAt` is set
    explicitly), not "today", so the same input rebuilds byte-identical output
    on another day.
    """
    return str(meta.get("contentUpdatedAt") or meta.get("updatedAt") or "").strip()


def _atomic_write(path: Path, data: bytes) -> None:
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


def license_texts(meta: dict) -> dict[str, bytes]:
    source = meta["licenses"]["source"]
    creator = meta["licenses"]["creator"]
    date = _content_date(meta)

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
    source_lines += ["", f"内容日期：{date}", ""]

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
    creator_lines += ["", f"内容日期：{date}", ""]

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


def inspect_package(path: Path | str) -> dict:
    return contract.inspect_package(path)


def _looks_like_book(value) -> bool:
    return (
        isinstance(value, dict)
        and value.get("schemaVersion") == 3
        and isinstance(value.get("id"), str)
        and isinstance(value.get("chapters"), list)
    )


def _read_zip(path: Path) -> dict[str, bytes]:
    try:
        with zipfile.ZipFile(path) as archive:
            return {info.filename: archive.read(info) for info in archive.infolist()
                    if not info.is_dir()}
    except (zipfile.BadZipFile, OSError) as error:
        raise PackageError(
            f"{path} 不是有效的 ZIP/书籍包：{error}",
            [{"code": "ZIP_INVALID", "file": "package", "field": "",
              "message": str(error), "hint": "确认文件完整；必要时重新 pack。"}],
        ) from error


def repair_package(path: Path | str, out: Path | str | None = None) -> dict:
    """Repair a package that has a recoverable, unambiguous defect.

    Two repairs are attempted, in order:

    1. licence entry names that are the wrong case or a legacy name, when the
       mapping is unique — both manifest references are rewritten to match;
    2. `book.json` wrapped in Project Gutenberg header/footer text.

    The repaired copy is only written when the full acceptance contract passes
    afterwards; otherwise the report lists what is still wrong.
    """
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"找不到包：{path}")
    entries = _read_zip(path)
    notes: list[str] = []
    renamed: dict[str, str] = {}

    fixed_entries, rename_notes = contract.normalize_repaired_entries(entries)
    if rename_notes:
        for note in rename_notes:
            old, _, new = note.partition(" → ")
            renamed[old] = new
        notes.extend(rename_notes)
    entries = fixed_entries

    if "manifest.json" not in entries:
        raise PackageError(
            "包里没有 manifest.json",
            [{"code": "MISSING_ENTRY", "file": "manifest.json", "field": "",
              "message": "包里没有 manifest.json", "hint": "重新 pack。"}],
        )
    manifest = parse_json_entry("manifest.json", entries["manifest.json"])

    if "book.json" not in entries:
        raise PackageError(
            "包里没有 book.json",
            [{"code": "MISSING_ENTRY", "file": "book.json", "field": "",
              "message": "包里没有 book.json", "hint": "重新 pack。"}],
        )

    text = entries["book.json"].decode("utf-8", "replace")
    decoder = json.JSONDecoder()
    starts = [0] + [match.start() for match in re.finditer(r"\{", text)]
    value = None
    prefix = suffix = ""
    for start in starts:
        try:
            candidate, end = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            continue
        if not _looks_like_book(candidate):
            continue
        before = text[:start]
        after = text[start + end:]
        if not before.strip() and not after.strip():
            value = candidate
            break
        markers = (before + after).upper()
        if "***" in markers or "PROJECT GUTENBERG" in markers:
            value, prefix, suffix = candidate, before, after
            break
    if value is None:
        raise PackageError(
            "book.json 里找不到「合法 Book 对象 + Gutenberg 标记」的结构，无法自动修复",
            [{"code": "BOOK_UNREPAIRABLE", "file": "book.json", "field": "",
              "message": "book.json 不是合法 JSON，且没有可识别的混入文本",
              "hint": "回到工程目录重新 build / pack。"}],
        )

    fixed = json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    if prefix.strip() or suffix.strip():
        notes.append("去掉 book.json 前后的混入文本")
    entries["book.json"] = fixed

    if renamed:
        manifest = contract.rewrite_licence_refs(manifest, renamed)
        entries["manifest.json"] = (
            json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
        )
        notes.append("同步 manifest 的两份许可引用")

    data = write_zip(entries)
    report = inspect_bytes(data, str(path))
    if not report["ok"]:
        raise PackageError(
            "修复后仍未通过验收：" + "；".join(
                f"[{item['code']}] {item['message']}" for item in report["issues"][:6]
            ),
            report["issues"],
        )
    out = Path(out) if out else path.with_name(path.stem + "-fixed.pagelence")
    _atomic_write(out, data)
    return {
        "ok": True,
        "repaired": bool(notes),
        "message": "；".join(notes) if notes else "包已经通过验收，不需要修复",
        "package": str(out),
        "sizeBytes": len(data),
        "sha256": sha256_of(data),
        "removedBytes": len(text.encode("utf-8")) - len(fixed),
        "removedSnippet": (prefix + suffix).strip()[:120],
        "issues": report["issues"],
    }


def check_entries(entries: dict[str, bytes]) -> list[str]:
    """Legacy pre-flight used by the built-in packer; the contract is final."""
    errors = []
    if len(entries) > contract.MAX_ENTRIES:
        errors.append(f"package has {len(entries)} entries, the limit is {contract.MAX_ENTRIES}")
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
    # One project, one writer: a manual pack cannot interleave with a
    # generation job's atomic book/manifest writes.
    with project.lock:
        return _pack_locked(project, book, manifest)


def _pack_locked(project: Project, book: dict, manifest: dict) -> dict:
    meta = project.load_meta()
    entries = package_entries(meta, project.book_path.read_bytes(), manifest)
    atomic_write_bytes(project.manifest_path, entries["manifest.json"])
    parse_json_entry("book.json", entries["book.json"])
    parse_json_entry("manifest.json", entries["manifest.json"])
    errors = check_entries(entries)
    if errors:
        raise ValueError("; ".join(errors))
    uncompressed = sum(len(data) for data in entries.values())
    if uncompressed > MAX_UNCOMPRESSED_BYTES:
        raise ValueError(f"uncompressed package is {uncompressed} bytes, the limit is 12 MiB")

    data = write_zip(entries)
    report = contract.require_valid(data, str(project.root))
    if len(data) > MAX_PACKAGE_BYTES:
        raise ValueError(f"package is {len(data)} bytes, the limit is {MAX_PACKAGE_BYTES}")

    project.dist_dir.mkdir(parents=True, exist_ok=True)
    path = project.dist_dir / f"{book['id']}.pagelence"
    _atomic_write(path, data)
    return {
        "package": str(path),
        "sha256": sha256_of(data),
        "sizeBytes": len(data),
        "entries": sorted(entries),
        "format": report["format"],
    }


def read_entries(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}
