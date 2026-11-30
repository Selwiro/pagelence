"""The two package licences, built the same way by the CLI and the WebUI.

The report found that the CLI hard-coded a CC BY-SA creator licence while the
WebUI let the maker choose one, so the same book could get different package
metadata depending on the entry point. Both now call these helpers.
"""

from __future__ import annotations

CC_LICENSES = {
    "CC-BY-4.0": ("Creative Commons Attribution 4.0", "https://creativecommons.org/licenses/by/4.0/"),
    "CC-BY-SA-4.0": (
        "Creative Commons Attribution-ShareAlike 4.0",
        "https://creativecommons.org/licenses/by-sa/4.0/",
    ),
    "CC-BY-NC-SA-4.0": (
        "Creative Commons Attribution-NonCommercial-ShareAlike 4.0",
        "https://creativecommons.org/licenses/by-nc-sa/4.0/",
    ),
}
SCOPE = "句译、导读、测验、提示、语法解析、长难句解析与版面"
CREATOR_TYPES = tuple(CC_LICENSES) + ("all-rights-reserved", "custom")
SOURCE_TYPES = ("public-domain", "permission", "original", "personal-use", "custom")


def creator_license(kind: str = "CC-BY-SA-4.0", *, name: str = "", url: str = "",
                    text: str = "", scope: str = SCOPE) -> dict:
    if kind in CC_LICENSES:
        canonical, canonical_url = CC_LICENSES[kind]
        return {"type": kind, "name": name or canonical, "url": url or canonical_url, "scope": scope}
    if kind == "all-rights-reserved":
        result = {
            "type": kind,
            "name": name or "保留所有权利",
            "text": text or "保留所有权利。除法律允许的情形外，未经制作者许可不得复制、分发或改编。",
            "scope": scope,
        }
        if url.strip():
            result["url"] = url.strip()
        return result
    if kind == "custom":
        if not name.strip() or not text.strip():
            raise ValueError("自定义书籍包许可要填写名称与条款")
        result = {"type": "custom", "name": name.strip(), "text": text.strip(), "scope": scope}
        if url.strip():
            result["url"] = url.strip()
        return result
    raise ValueError(f"unknown creator licence {kind!r}")


def source_license(kind: str, *, regions: str | list[str] = "", note: str = "",
                   url: str = "", custom_name: str = "") -> dict:
    if kind not in SOURCE_TYPES:
        raise ValueError(f"unknown source licence {kind!r}")
    if kind == "custom":
        if not note.strip():
            raise ValueError("自定义原书许可必须写一段说明")
        source = {"type": "custom", "name": custom_name.strip() or "自定义", "note": note.strip()}
        if url.strip():
            source["url"] = url.strip()
        return source

    source = {"type": kind}
    if kind == "public-domain":
        if isinstance(regions, str):
            regions = [region.strip().upper() for region in regions.split(",") if region.strip()]
        else:
            regions = [str(region).strip().upper() for region in regions if str(region).strip()]
        if not regions:
            raise ValueError("公版书要填写公版地区，例如 CN,US")
        source["publicDomain"] = regions
    if kind in {"permission", "personal-use"}:
        if not note.strip():
            raise ValueError("permission / personal-use 必须填写许可说明")
        source["note"] = note.strip()
    elif note.strip():
        source["note"] = note.strip()
    if url.strip():
        source["url"] = url.strip()
    return source
