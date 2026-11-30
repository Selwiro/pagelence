"""Package the shipped books with the same manifest/pack code as user books.

This closes the loop T172 asked for: built-in and self-made packages no longer
have two packers. It reads the editorial `content-src/<book>/meta.json` and the
built `content/books/<dir>/book.json`, and never writes into `content/`.
"""

from __future__ import annotations

import json
import tempfile
import zipfile
from pathlib import Path

from content import book_stats, meta_errors  # noqa: E402

from .builder import manifest_for
from .contract import inspect_bytes, require_valid
from .packager import (
    MAX_PACKAGE_BYTES,
    check_entries,
    package_entries,
    write_zip,
)
from .paths import ANDROID, sha256_of


def builtin_books() -> list[dict]:
    metas: dict[str, tuple[Path, dict]] = {}
    for path in sorted((ANDROID / "content-src").glob("*/meta.json")):
        meta = json.loads(path.read_text(encoding="utf-8"))
        if meta.get("id"):
            metas[meta["id"]] = (path, meta)

    books = []
    for path in sorted((ANDROID / "content" / "books").glob("*/book.json")):
        book = json.loads(path.read_text(encoding="utf-8"))
        entry = metas.get(book.get("id"))
        if not entry:
            continue
        books.append({
            "id": book["id"],
            "metaPath": entry[0],
            "meta": entry[1],
            "bookPath": path,
        })
    return books


def pack_builtin(book_id: str, out_dir: Path | str) -> dict:
    match = next((item for item in builtin_books() if item["id"] == book_id), None)
    if not match:
        raise ValueError(f"unknown built-in book {book_id!r}")

    meta = match["meta"]
    book_bytes = match["bookPath"].read_bytes()
    book = json.loads(book_bytes)
    errors = meta_errors(meta)
    if errors:
        raise ValueError("; ".join(errors))
    if book.get("id") != meta.get("id"):
        raise ValueError("meta.id and book.id differ")

    stats = book_stats(book)
    manifest = manifest_for(meta, book, stats["words"])
    entries = package_entries(meta, book_bytes, manifest)
    errors = check_entries(entries)
    if errors:
        raise ValueError("; ".join(errors))
    if sum(len(value) for value in entries.values()) > 12 * 1024 * 1024:
        raise ValueError("uncompressed package exceeds 12 MiB")

    data = write_zip(entries)
    if len(data) > MAX_PACKAGE_BYTES:
        raise ValueError(f"package exceeds {MAX_PACKAGE_BYTES} bytes")
    report = require_valid(data, book_id)

    out_dir = Path(out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{book_id}.pagelence"
    path.write_bytes(data)
    return {
        "ok": True,
        "id": book_id,
        "package": str(path),
        "sha256": sha256_of(data),
        "sizeBytes": len(data),
        "entries": sorted(entries),
        "wordCount": stats["words"],
        "level": meta["level"],
        "format": report["format"],
    }


def check_builtin() -> dict:
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for item in builtin_books():
            result = pack_builtin(item["id"], tmp)
            report = inspect_bytes(Path(result["package"]).read_bytes(), item["id"])
            results.append({
                "id": item["id"],
                "ok": report["ok"],
                "errors": report["errors"][:5],
                "sizeBytes": result["sizeBytes"],
                "sha256": result["sha256"],
                "entries": result["entries"],
                "format": result["format"],
            })
    return {"ok": all(item["ok"] for item in results), "books": results}
