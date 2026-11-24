"""Share a package through a static catalog.

The gate is deliberately conservative: `personal-use` never leaves the machine,
`permission` needs an explicit opt-in, and only public-domain/original packages
are shared by default. The catalog shape follows App content spec §3.6.3.
"""

from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path

from .builder import build_book, build_manifest, validate_book
from .draft import load_grammar
from .packager import pack as pack_package
from .project import Project

STATUS_ORDER = {"readable": 0, "skeleton": 0, "sample": 1, "complete": 2}


class ShareBlocked(ValueError):
    pass


def gate(meta: dict, allow_permission: bool = False) -> None:
    source = meta["licenses"]["source"]
    kind = source.get("type")
    if kind == "personal-use":
        raise ShareBlocked("personal-use 的包只允许本机使用，不能分享或上传书源")
    if kind == "permission" and not allow_permission:
        raise ShareBlocked("permission 的包需要显式确认授权范围允许再分发（--allow-permission）")
    if kind not in {"public-domain", "original", "permission"}:
        raise ShareBlocked(f"许可类型 {kind!r} 不允许分享")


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
        "creatorUrl": creator.get("url") or "",
        "minAppVersionCode": manifest["minAppVersionCode"],
        "updatedAt": manifest["updatedAt"],
    }
    for field in ("category", "tags"):
        if manifest.get(field):
            entry[field] = manifest[field]
    return entry


def share(
    project: Project,
    out_dir: Path | str,
    *,
    url_base: str = "",
    allow_permission: bool = False,
    min_status: str = "complete",
) -> dict:
    meta = project.load_meta()
    gate(meta, allow_permission)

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

    catalog_path = out_dir / "catalog.json"
    if catalog_path.is_file():
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    else:
        catalog = {"schemaVersion": 2, "catalogVersion": date.today().isoformat(), "updatedAt": date.today().isoformat(), "books": []}
    books = [item for item in catalog.get("books", []) if item.get("id") != entry["id"]]
    books.append(entry)
    books.sort(key=lambda item: item["id"])
    catalog["books"] = books
    catalog["catalogVersion"] = date.today().isoformat()
    catalog["updatedAt"] = date.today().isoformat()
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "package": str(out_dir / filename),
        "catalog": str(catalog_path),
        "entry": entry,
        "warnings": warnings,
    }
