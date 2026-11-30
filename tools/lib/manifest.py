"""Package manifest fields, shared by the built-in index and the packager.

Keeping this in `tools/lib` lets `content.py` (which builds
`content/books-index.json`) and `tools/bookgen` use one definition without an
import cycle.

The package format and the app version that can read it are one table, not two
hand-written numbers. `bookgen` and the built-in packer both call
[`min_app_version_code`], so a package can never be stamped with a floor that
does not match its format.
"""

from __future__ import annotations

PACKAGE_SCHEMA_VERSION = 2
BOOK_SCHEMA_VERSION = 3

#: First Android `versionCode` that reads each package format.
#:
#: Format 1 shipped up to `versionCode=2` (the public `v0.2.0` tag). Format 2
#: needs `versionCode=3`: the reader became stricter (exact, upper-case licence
#: entry names; `schemaVersion: 2` manifest). A format 2 package that claims
#: `minAppVersionCode: 1` would make an older APK accept it and then fail to
#: decode `book.json`, so the floor is derived from this table instead.
PACKAGE_FORMAT_MIN_APP_VERSION = {
    1: 1,
    2: 3,
}

#: App releases that read each format. Kept next to the floor so the delivery
#: notes and the compatibility table cannot drift apart.
PACKAGE_FORMAT_APP_VERSIONS = {
    1: {"versionCode": 2, "versionName": "0.2.0"},
    2: {"versionCode": 3, "versionName": "0.2.1"},
}

#: Minimum app that reads the current package format.
MIN_APP_VERSION_CODE = PACKAGE_FORMAT_MIN_APP_VERSION[PACKAGE_SCHEMA_VERSION]


def min_app_version_code(package_format: int = PACKAGE_SCHEMA_VERSION) -> int:
    if package_format not in PACKAGE_FORMAT_MIN_APP_VERSION:
        raise ValueError(f"unknown package format {package_format}")
    return PACKAGE_FORMAT_MIN_APP_VERSION[package_format]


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
        # One compatibility table decides the floor; `meta.json` only overrides
        # it when the project genuinely needs a newer app (never an older one).
        "minAppVersionCode": max(
            MIN_APP_VERSION_CODE,
            int(meta.get("minAppVersionCode") or 0),
        ),
        "updatedAt": meta["updatedAt"],
        "licenses": meta["licenses"],
    }
    for field in ("levelNote", "category", "tags", "note"):
        if meta.get(field):
            manifest[field] = meta[field]
    return manifest
