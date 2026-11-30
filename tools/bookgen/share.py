"""Share a package through a static catalog.

Two different jobs live here:

* **local export** (`local_only=True`) writes a package and a catalog with a
  relative URL, for handing the file to a device yourself;
* **publishing** requires an HTTPS `--url-base` and validates every entry the
  way the Android `CatalogRules` does before the catalog is written.

The licence gate is deliberately conservative: `personal-use` never leaves the
machine, `permission` needs an explicit opt-in, and only public-domain/original
packages are published by default.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from .builder import build_book, build_manifest, validate_book
from .draft import load_grammar
from .packager import pack as pack_package
from .project import Project, atomic_write_text

STATUS_ORDER = {"readable": 0, "skeleton": 0, "sample": 1, "complete": 2}
CATALOG_SCHEMA_VERSION = 2
CEFR_LEVELS = {"A1", "A2", "B1", "B2", "C1", "C2"}
SOURCE_SHAREABLE = {"public-domain", "original", "permission"}
SPDX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+-]*$")
REGION = re.compile(r"^[A-Z]{2}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


class ShareBlocked(ValueError):
    pass


def _has_text(value) -> bool:
    if isinstance(value, dict):
        return bool(str(value.get("zh") or value.get("en") or "").strip())
    return bool(str(value or "").strip())


def gate(meta: dict, allow_permission: bool = False) -> None:
    licenses = meta.get("licenses") or {}
    source = licenses.get("source") or {}
    creator = licenses.get("creator") or {}
    kind = source.get("type")
    if kind == "personal-use":
        raise ShareBlocked("personal-use 的包只允许本机使用，不能分享或上传书源")
    if kind == "permission" and not allow_permission:
        raise ShareBlocked("permission 的包需要显式确认授权范围允许再分发（--allow-permission）")
    if kind not in SOURCE_SHAREABLE:
        raise ShareBlocked(f"许可类型 {kind!r} 不允许分享")
    if not creator.get("type"):
        raise ShareBlocked("licenses.creator 缺少许可类型，不能发布")
    if creator.get("type") in {"custom", "all-rights-reserved"} and not str(creator.get("name") or "").strip():
        raise ShareBlocked(
            f"{creator['type']} 需要 licenses.creator.name；Android 书源会拒收没有 creatorName 的条目"
        )
    if not _has_text(creator) and not str(creator.get("url") or "").strip():
        raise ShareBlocked("licenses.creator 需要 url、text 或 file 之一")


def _is_https(url: str) -> bool:
    parsed = urlparse(url or "")
    return parsed.scheme == "https" and bool(parsed.netloc)


def catalog_entry(book: dict, manifest: dict, package: dict, url: str) -> dict:
    licences = manifest["licenses"]
    source = licences["source"]
    creator = licences["creator"]
    entry = {
        "id": book["id"],
        "title": book["title"],
        "author": book["author"],
        "level": manifest["level"],
        "language": manifest["language"],
        "description": book["description"],
        "sizeBytes": package["sizeBytes"],
        "sha256": package["sha256"],
        "url": url,
        "sourceType": source["type"],
        "publicDomain": source.get("publicDomain") or [],
        "creatorType": creator["type"],
        "creatorName": creator.get("name") or "",
        "creatorUrl": creator.get("url") or "",
        "minAppVersionCode": manifest["minAppVersionCode"],
        "updatedAt": manifest["updatedAt"],
    }
    for field in ("category", "tags"):
        if manifest.get(field):
            entry[field] = manifest[field]
    return entry


def catalog_errors(entry: dict, *, require_https: bool = True) -> list[str]:
    """Mirror `CatalogRules.validate` for one entry, with a readable prefix."""
    where = f"book {entry.get('id') or '<no id>'}"
    errors: list[str] = []
    if not str(entry.get("id") or "").strip():
        errors.append(f"{where}: id is empty")
    if not _has_text(entry.get("title")):
        errors.append(f"{where}: title is empty")
    if not str(entry.get("author") or "").strip():
        errors.append(f"{where}: author is required")
    if entry.get("level") not in CEFR_LEVELS:
        errors.append(f"{where}: level must be A1–C2")
    if entry.get("language") != "en":
        errors.append(f"{where}: only English books are supported")
    if not _has_text(entry.get("description")):
        errors.append(f"{where}: description is required")
    url = str(entry.get("url") or "")
    if not url:
        errors.append(f"{where}: url is empty")
    elif require_https and not _is_https(url):
        errors.append(f"{where}: url must be HTTPS")
    if not SHA256.fullmatch(str(entry.get("sha256") or "")):
        errors.append(f"{where}: sha256 must be 64 hex chars")
    size = entry.get("sizeBytes")
    if type(size) is not int or size <= 0:
        errors.append(f"{where}: sizeBytes must be positive")
    minimum = entry.get("minAppVersionCode")
    if type(minimum) is not int or minimum < 1:
        errors.append(f"{where}: minAppVersionCode must be a positive integer")
    source_type = str(entry.get("sourceType") or "")
    if not source_type:
        errors.append(f"{where}: sourceType is required")
    elif source_type == "personal-use":
        errors.append(f"{where}: personal-use books are local-only and cannot be published")
    elif source_type == "public-domain":
        regions = entry.get("publicDomain") or []
        if not regions:
            errors.append(f"{where}: public-domain needs a non-empty publicDomain list")
        for region in regions:
            if not REGION.fullmatch(str(region)):
                errors.append(f"{where}: publicDomain {region!r} must be ISO 3166-1 alpha-2")
    elif source_type not in {"permission", "original"} and not SPDX.fullmatch(source_type):
        errors.append(f"{where}: sourceType {source_type!r} is not a licence id")
    creator_type = str(entry.get("creatorType") or "")
    if not creator_type:
        errors.append(f"{where}: creatorType is required")
    elif creator_type not in {"custom", "all-rights-reserved"} and not SPDX.fullmatch(creator_type):
        errors.append(f"{where}: creatorType {creator_type!r} is not a licence id")
    if creator_type in {"custom", "all-rights-reserved"} and not str(entry.get("creatorName") or "").strip():
        errors.append(f"{where}: creatorName is required for {creator_type}")
    creator_url = str(entry.get("creatorUrl") or "")
    if creator_url and not _is_https(creator_url):
        errors.append(f"{where}: creatorUrl must be HTTPS")
    return errors


def share(
    project: Project,
    out_dir: Path | str,
    *,
    url_base: str = "",
    allow_permission: bool = False,
    min_status: str = "complete",
    local_only: bool | None = None,
) -> dict:
    if local_only is None:
        # Backwards-compatible default: a share without a URL is a local export.
        local_only = not url_base
    meta = project.load_meta()
    gate(meta, allow_permission)
    if not local_only and not url_base:
        raise ShareBlocked(
            "发布书源需要 --url-base https://…；只导出本地包用 --local（或 bookgen pack）"
        )
    if url_base and not _is_https(url_base):
        raise ShareBlocked("--url-base 必须是 HTTPS 地址，Android 书源不会加载 http:// 或相对路径")

    grammar = load_grammar()
    try:
        book = build_book(project, grammar)
    except ValueError as error:
        raise ShareBlocked(str(error)) from error
    manifest = build_manifest(project, book)
    errors, warnings = validate_book(book, manifest, project.load_meta(), grammar)
    if errors:
        raise ShareBlocked("包未通过校验：" + "；".join(errors[:5]))

    if STATUS_ORDER.get(manifest["contentStatus"], 0) < STATUS_ORDER.get(min_status, 2):
        raise ShareBlocked(f"contentStatus {manifest['contentStatus']} 低于 {min_status}")

    package = pack_package(project, book, manifest)
    out_dir = Path(out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{book['id']}.pagelence"
    shutil.copyfile(package["package"], out_dir / filename)

    url = f"{url_base.rstrip('/')}/{filename}" if url_base else filename
    entry = catalog_entry(book, manifest, package, url)
    entry_errors = catalog_errors(entry, require_https=not local_only)
    if entry_errors and not local_only:
        raise ShareBlocked("书源条目未通过 Android catalog 校验：" + "；".join(entry_errors))

    catalog_path = out_dir / "catalog.json"
    if catalog_path.is_file():
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    else:
        catalog = {
            "schemaVersion": CATALOG_SCHEMA_VERSION,
            "catalogVersion": date.today().isoformat(),
            "updatedAt": date.today().isoformat(),
            "books": [],
        }
    books = [item for item in catalog.get("books", []) if item.get("id") != entry["id"]]
    books.append(entry)
    books.sort(key=lambda item: item["id"])
    catalog["schemaVersion"] = CATALOG_SCHEMA_VERSION
    catalog["books"] = books
    catalog["catalogVersion"] = date.today().isoformat()
    catalog["updatedAt"] = date.today().isoformat()
    catalog["mode"] = "local" if local_only else "publish"

    # Publishing validates the whole catalog, not only the entry just added:
    # an older relative URL or a missing creatorName would break the source for
    # every book, and the app rejects the catalog as a whole.
    all_errors = [message for item in books
                  for message in catalog_errors(item, require_https=not local_only)]
    if all_errors and not local_only:
        raise ShareBlocked("catalog 校验失败：" + "；".join(all_errors[:8]))
    if local_only:
        warnings = list(warnings) + [
            "这是本地导出：catalog 用的是相对文件名，Android 书源不能直接加载；"
            "发布请加 --url-base https://…"
        ]

    atomic_write_text(catalog_path, json.dumps(catalog, ensure_ascii=False, indent=2) + "\n")

    return {
        "ok": True,
        "mode": "local" if local_only else "publish",
        "package": str(out_dir / filename),
        "catalog": str(catalog_path),
        "entry": entry,
        "warnings": warnings,
        "catalogIssues": all_errors,
    }
