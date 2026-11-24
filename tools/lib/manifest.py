"""Package manifest fields, shared by the built-in index and the packager.

Keeping this in `tools/lib` lets `content.py` (which builds
`content/books-index.json`) and `tools/bookgen` use one definition without an
import cycle.
"""

from __future__ import annotations

PACKAGE_SCHEMA_VERSION = 2


def manifest_for(meta: dict, book: dict, words: int) -> dict:
    manifest = {
        "schemaVersion": PACKAGE_SCHEMA_VERSION,
        "bookId": book["id"],
        "title": book["title"],
        "author": book["author"],
        "creator": meta["creator"],
        "level": meta["level"],
        "language": meta["language"],
        "version": meta["version"],
        "wordCount": words,
        "contentStatus": meta["contentStatus"],
        "minAppVersionCode": meta.get("minAppVersionCode", 1),
        "updatedAt": meta["updatedAt"],
        "licenses": meta["licenses"],
    }
    for field in ("levelNote", "category", "tags", "note"):
        if meta.get(field):
            manifest[field] = meta[field]
    return manifest
