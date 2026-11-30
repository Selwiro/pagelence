"""One acceptance contract for a final `.pagelence` package.

`inspect-package`, `pack`, `validate`, `repair-package` and the WebUI all check
the finished ZIP bytes here, so a package that the CLI calls good is the same
package the Android reader accepts. The rules mirror
`core/.../BookPackageReader.kt` and `ContentValidator.kt`; when one side changes,
both change and the shared fixtures in `tests/fixtures` move with them.

Every failure carries a stable code, the file it came from, the field when it is
known, and a repair hint, so an agent can act on the report instead of printing
a traceback.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

from .paths import (
    BOOK_SCHEMA_VERSION,
    CEFR_LEVELS,
    sha256_of,
    split_sentences,
    word_count,
)

try:  # `manifest.py` lives in tools/lib; paths.py puts it on sys.path.
    from manifest import (
        MIN_APP_VERSION_CODE,
        PACKAGE_SCHEMA_VERSION,
        min_app_version_code,
    )
except ImportError:  # pragma: no cover - only when imported outside the repo
    PACKAGE_SCHEMA_VERSION = 2
    MIN_APP_VERSION_CODE = 3

    def min_app_version_code(_format: int = PACKAGE_SCHEMA_VERSION) -> int:
        return MIN_APP_VERSION_CODE


#: Package layout, shared by the writer and the checker.
ENTRY_NAMES = (
    "manifest.json",
    "book.json",
    "LICENSE-SOURCE.txt",
    "LICENSE-CREATOR.txt",
    "cover.jpg",
)
REQUIRED_ENTRIES = {"manifest.json", "book.json"}
OPTIONAL_ENTRIES = {"LICENSE-SOURCE.txt", "LICENSE-CREATOR.txt", "cover.jpg"}
CANONICAL_BY_LOWER = {name.lower(): name for name in ENTRY_NAMES}
LEGACY_ENTRIES = {
    "LICENSE": "LICENSE-SOURCE.txt",
    "LICENSE.txt": "LICENSE-SOURCE.txt",
    "README.txt": "LICENSE-SOURCE.txt",
    "license-source.txt": "LICENSE-SOURCE.txt",
    "license-creator.txt": "LICENSE-CREATOR.txt",
}

MAX_PACKAGE_BYTES = 8 * 1024 * 1024
MAX_ENTRY_BYTES = 6 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 12 * 1024 * 1024
MAX_ENTRIES = 8
MAX_COVER_BYTES = 512 * 1024

CONTENT_STATUSES = {"skeleton", "sample", "complete"}
CATEGORY_IDS = {"literature", "knowledge", "guides", "other"}
SOURCE_LICENCE_TYPES = {"public-domain", "permission", "original", "personal-use"}
SOURCE_NOTE_REQUIRED = {"permission", "personal-use"}
CREATOR_SPECIAL_TYPES = {"custom", "all-rights-reserved"}
HINT_KINDS = {"word", "phrase", "sentence"}
ANALYSIS_ROLES = {
    "subordinate",
    "relative",
    "nonfinite",
    "prepositional",
    "appositive",
    "parenthetical",
}

SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REGION = re.compile(r"^[A-Z]{2}$")
SPDX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+-]*$")
HTML = re.compile(r"<\s*/?\s*[a-zA-Z][^>]*>")
SAFE_NAME = re.compile(r"^[A-Za-z0-9._/-]+$")


class PackageError(ValueError):
    """A package failed the contract; `issues` carries the structured report."""

    def __init__(self, message: str, issues: list[dict] | None = None):
        super().__init__(message)
        self.issues = issues or []


def _issue(code: str, file: str, message: str, field: str = "", hint: str = "") -> dict:
    return {"code": code, "file": file, "field": field, "message": message, "hint": hint}


def _localised(value) -> dict | None:
    """Return `{zh, en?}` for a localized pair, also accepting a plain string.

    The book schema stores `grammar.focus`/`explain`/`form` as `{zh, en?}`, but
    drafts written for bookgen 0.3.3 and earlier used a bare string. Normalising
    here keeps old drafts working without letting the wrong type reach the app.
    """
    if isinstance(value, str):
        text = value.strip()
        return {"zh": text} if text else None
    if isinstance(value, dict):
        zh = str(value.get("zh") or "").strip()
        en = str(value.get("en") or "").strip()
        if not zh and not en:
            return None
        return {"zh": zh, **({"en": en} if en else {})}
    return None


def _localised_has_text(value) -> bool:
    return _localised(value) is not None


def _localised_object(value) -> bool:
    """The app decodes localized fields as `{zh, en?}`; a bare string fails."""
    return isinstance(value, dict) and any(
        isinstance(value.get(language), str) or value.get(language) is None
        for language in ("zh", "en")
    ) and any(str(value.get(language) or "").strip() for language in ("zh", "en"))


def _localised_text(value) -> str:
    pair = _localised(value) or {}
    return pair.get("zh") or pair.get("en") or ""


def parse_json_entry(name: str, data: bytes):
    """Parse a package JSON entry and raise a readable error with context."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{name} 不是 UTF-8：{error}") from error
    try:
        value = json.loads(text)
    except json.JSONDecodeError as error:
        context = text[max(0, error.pos - 40):error.pos + 40].replace("\n", "\\n")
        raise ValueError(
            f"{name} 不是合法 JSON（offset {error.pos}）：{error.msg}；附近内容：{context!r}"
        ) from error
    if not isinstance(value, dict):
        raise ValueError(f"{name} 顶层必须是对象")
    return value


def _read_entries(data: bytes, report: dict) -> dict[str, bytes] | None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as error:
        report["issues"].append(_issue(
            "ZIP_INVALID", "package",
            f"不是有效的 ZIP/书籍包：{error}",
            hint="确认文件没有截断；重新运行 bookgen pack 或 repair-package。",
        ))
        return None

    entries: dict[str, bytes] = {}
    seen: set[str] = set()
    canonical_seen: set[str] = set()
    total = 0
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ENTRIES:
            report["issues"].append(_issue(
                "ZIP_TOO_MANY_ENTRIES", "package",
                f"包内有 {len(infos)} 个条目，上限 {MAX_ENTRIES}",
                hint="只保留 manifest.json、book.json、两份许可与可选封面。",
            ))
        for info in infos:
            name = info.filename
            if info.is_dir():
                report["issues"].append(_issue(
                    "ZIP_DIRECTORY_ENTRY", name,
                    "包内不应包含目录条目", hint="重新打包即可去掉目录条目。",
                ))
                continue
            if not SAFE_NAME.match(name) or name.startswith("/") or ".." in name or "\\" in name:
                report["issues"].append(_issue(
                    "ZIP_UNSAFE_ENTRY", name,
                    "条目名不安全（绝对路径、反斜杠或 ..）",
                    hint="条目名只能是小写的相对文件名。",
                ))
                continue
            if name in seen:
                report["issues"].append(_issue(
                    "ZIP_DUPLICATE_ENTRY", name, "同名条目出现两次",
                    hint="删除重复条目后重新打包。",
                ))
                continue
            seen.add(name)
            canonical_name = name if name in ENTRY_NAMES else CANONICAL_BY_LOWER.get(name.lower())
            if canonical_name:
                if canonical_name in canonical_seen:
                    report["issues"].append(_issue(
                        "ENTRY_AMBIGUOUS", name,
                        f"{name} 与另一个条目都指向 {canonical_name}，无法判断哪一份有效",
                        hint="删掉多余的一份后重新打包。",
                    ))
                canonical_seen.add(canonical_name)
            if name not in ENTRY_NAMES:
                canonical = CANONICAL_BY_LOWER.get(name.lower())
                if canonical and canonical != name:
                    report["issues"].append(_issue(
                        "ENTRY_CASE", name,
                        f"条目名大小写不对，App 只接受 {canonical}",
                        hint="用 repair-package 会把大小写规范化为两份许可的标准名。",
                    ))
                else:
                    report["issues"].append(_issue(
                        "ENTRY_UNEXPECTED", name,
                        f"包内出现未知条目 {name}",
                        field=name,
                        hint="包格式 2 只接受 manifest.json、book.json、LICENSE-SOURCE.txt、"
                             "LICENSE-CREATOR.txt 和 cover.jpg。",
                    ))
                continue
            try:
                raw = archive.read(info)
            except (RuntimeError, zipfile.BadZipFile, OSError) as error:
                report["issues"].append(_issue(
                    "ZIP_READ_FAILED", name, f"读取条目失败：{error}",
                    hint="文件可能损坏，重新生成。",
                ))
                continue
            if len(raw) > MAX_ENTRY_BYTES:
                report["issues"].append(_issue(
                    "ENTRY_TOO_LARGE", name,
                    f"条目 {name} 解压后 {len(raw)} 字节，上限 {MAX_ENTRY_BYTES}",
                    hint="book.json 必须小于 6 MiB；拆书或压缩学习内容。",
                ))
            total += len(raw)
            entries[name] = raw
    if total > MAX_UNCOMPRESSED_BYTES:
        report["issues"].append(_issue(
            "PACKAGE_TOO_LARGE", "package",
            f"包解压后 {total} 字节，上限 {MAX_UNCOMPRESSED_BYTES}",
            hint="减少单元或学习内容后重新打包。",
        ))
    if len(data) > MAX_PACKAGE_BYTES:
        report["issues"].append(_issue(
            "PACKAGE_TOO_LARGE", "package",
            f"包文件 {len(data)} 字节，上限 {MAX_PACKAGE_BYTES}",
            hint="减少单元或学习内容后重新打包。",
        ))

    for name in REQUIRED_ENTRIES:
        if name not in entries:
            report["issues"].append(_issue(
                "MISSING_ENTRY", name, f"缺少 {name}",
                hint="包格式 2 必须有 manifest.json 与 book.json。",
            ))
    return entries


def _check_cover(entries: dict[str, bytes], report: dict) -> None:
    data = entries.get("cover.jpg")
    if data is None:
        return
    if len(data) > MAX_COVER_BYTES:
        report["issues"].append(_issue(
            "COVER_TOO_LARGE", "cover.jpg", "封面超过 512 KB",
            hint="压缩到 512 KB 以内。",
        ))
    elif len(data) < 3 or data[0] != 0xFF or data[1] != 0xD8 or data[2] != 0xFF:
        report["issues"].append(_issue(
            "COVER_NOT_JPEG", "cover.jpg", "封面不是 JPEG",
            hint="只接受 JPEG 字节流。",
        ))


def _manifest_errors(manifest: dict, entries: dict[str, bytes], report: dict) -> None:
    def add(code: str, message: str, field: str = "", hint: str = "") -> None:
        report["issues"].append(_issue(code, "manifest.json", message, field, hint))

    if manifest.get("schemaVersion") != PACKAGE_SCHEMA_VERSION:
        declared = manifest.get("schemaVersion")
        hint = "用 bookgen pack 或 repair-package 重新生成格式 2 的包。"
        if isinstance(declared, int) and declared < PACKAGE_SCHEMA_VERSION:
            hint = f"格式 {declared} 已不再支持；重新打一个 schemaVersion {PACKAGE_SCHEMA_VERSION} 的包。"
        add("MANIFEST_FORMAT", f"manifest.schemaVersion 必须是 {PACKAGE_SCHEMA_VERSION}，"
            f"实际是 {declared!r}", "schemaVersion", hint)
        return

    if not str(manifest.get("bookId") or "").strip():
        add("FIELD_EMPTY", "manifest.bookId 不能为空", "bookId")
    if not _localised_object(manifest.get("title")):
        add("LOCALISED_TYPE", "manifest.title 必须是 {zh, en?} 对象", "title")
    elif not _localised_has_text(manifest.get("title")):
        add("FIELD_EMPTY", "manifest.title 需要 zh 或 en", "title")
    if not str(manifest.get("author") or "").strip():
        add("AUTHOR_EMPTY", "manifest.author 不能为空（App 会拒收空作者）", "author",
            hint="在 init 或 WebUI 填写作者；未知作者也要写一个明确值。")
    if not str(manifest.get("creator") or "").strip():
        add("FIELD_EMPTY", "manifest.creator 不能为空", "creator")
    if manifest.get("level") not in CEFR_LEVELS:
        add("LEVEL_INVALID", f"manifest.level 必须是 {sorted(CEFR_LEVELS)} 之一", "level")
    if manifest.get("language") != "en":
        add("LANGUAGE_UNSUPPORTED", "只支持英文书（language = en）", "language")
    if not SEMVER.fullmatch(str(manifest.get("version") or "")):
        add("VERSION_INVALID", "manifest.version 必须是 MAJOR.MINOR.PATCH", "version")
    if type(manifest.get("wordCount")) is not int or manifest["wordCount"] <= 0:
        add("WORDCOUNT_INVALID", "manifest.wordCount 必须是正整数", "wordCount")
    if manifest.get("contentStatus") not in CONTENT_STATUSES:
        add("STATUS_INVALID", "manifest.contentStatus 必须是 skeleton/sample/complete",
            "contentStatus")
    if not ISO_DATE.fullmatch(str(manifest.get("updatedAt") or "")):
        add("DATE_INVALID", "manifest.updatedAt 必须是 YYYY-MM-DD", "updatedAt")

    minimum = manifest.get("minAppVersionCode")
    required = min_app_version_code(PACKAGE_SCHEMA_VERSION)
    if type(minimum) is not int or minimum < 1:
        add("MIN_APP_INVALID", "manifest.minAppVersionCode 必须是正整数", "minAppVersionCode")
    elif minimum < required:
        add(
            "MIN_APP_TOO_LOW",
            f"包格式 {PACKAGE_SCHEMA_VERSION} 要求 minAppVersionCode ≥ {required}，"
            f"manifest 写的是 {minimum}",
            "minAppVersionCode",
            hint="旧 App 会先接受包、再在解码时失败；用 bookgen pack 重新生成。",
        )

    category = manifest.get("category")
    if category is not None:
        if not isinstance(category, dict) or category.get("id") not in CATEGORY_IDS:
            add("CATEGORY_INVALID", "category.id 必须是 literature/knowledge/guides/other",
                "category")

    _licence_errors(manifest.get("licenses"), entries, add)
    _book_licence_links(manifest.get("licenses"), entries, add)


def _licence_errors(licenses, entries: dict[str, bytes], add) -> None:
    if not isinstance(licenses, dict):
        add("LICENSES_MISSING", "manifest.licenses 必须包含 source 与 creator", "licenses")
        return
    source = licenses.get("source")
    creator = licenses.get("creator")
    if not isinstance(source, dict):
        add("LICENSE_SOURCE_MISSING", "licenses.source 是必填", "licenses.source")
    else:
        kind = str(source.get("type") or "")
        if not kind:
            add("LICENSE_SOURCE_TYPE", "licenses.source.type 是必填", "licenses.source.type")
        elif kind not in SOURCE_LICENCE_TYPES and not SPDX.fullmatch(kind):
            add("LICENSE_SOURCE_TYPE", f"licenses.source.type {kind!r} 不是许可 id",
                "licenses.source.type")
        if kind == "public-domain":
            regions = source.get("publicDomain")
            if not isinstance(regions, list) or not regions:
                add("LICENSE_REGIONS", "public-domain 必须写公版地区列表",
                    "licenses.source.publicDomain")
            else:
                bad = [region for region in regions
                       if not isinstance(region, str) or not REGION.fullmatch(region)]
                if bad:
                    add("LICENSE_REGIONS", f"公版地区不是 ISO 3166-1 alpha-2：{bad}",
                        "licenses.source.publicDomain")
        if kind == "personal-use" and "publicDomain" in source:
            add("LICENSE_CONFLICT", "personal-use 不能同时声明 publicDomain",
                "licenses.source")
        if kind in SOURCE_NOTE_REQUIRED and not str(source.get("note") or "").strip():
            add("LICENSE_NOTE", f"{kind} 必须写 licenses.source.note", "licenses.source.note")
        for field in ("url", "text", "file"):
            if field in source and not str(source[field] or "").strip():
                add("LICENSE_EMPTY", f"licenses.source.{field} 存在但为空",
                    f"licenses.source.{field}")
        if not any(str(source.get(field) or "").strip() for field in ("url", "text", "file")):
            add("LICENSE_SOURCE_EVIDENCE",
                "licenses.source 需要 url、text 或 file 之一（App 要能展示来源）",
                "licenses.source")

    if not isinstance(creator, dict):
        add("LICENSE_CREATOR_MISSING", "licenses.creator 是必填", "licenses.creator")
    else:
        kind = str(creator.get("type") or "")
        if not kind:
            add("LICENSE_CREATOR_TYPE", "licenses.creator.type 是必填",
                "licenses.creator.type")
        elif kind not in CREATOR_SPECIAL_TYPES and not SPDX.fullmatch(kind):
            add("LICENSE_CREATOR_TYPE", f"licenses.creator.type {kind!r} 不是许可 id",
                "licenses.creator.type")
        if kind in CREATOR_SPECIAL_TYPES and not str(creator.get("name") or "").strip():
            add("LICENSE_CREATOR_NAME", f"{kind} 必须写 licenses.creator.name",
                "licenses.creator.name")
        if not any(str(creator.get(field) or "").strip() for field in ("url", "text", "file")):
            add("LICENSE_CREATOR_EVIDENCE",
                "licenses.creator 需要 url、text 或 file 之一", "licenses.creator")
        for field in ("url", "text", "file", "scope", "name", "note"):
            if field in creator and not str(creator[field] or "").strip():
                add("LICENSE_EMPTY", f"licenses.creator.{field} 存在但为空",
                    f"licenses.creator.{field}")


def _book_licence_links(licenses, entries: dict[str, bytes], add) -> None:
    if not isinstance(licenses, dict):
        return
    for side, canonical in (("source", "LICENSE-SOURCE.txt"),
                            ("creator", "LICENSE-CREATOR.txt")):
        licence = licenses.get(side)
        if not isinstance(licence, dict):
            continue
        name = licence.get("file")
        if name:
            if name not in entries:
                add("LICENSE_FILE_MISSING",
                    f"licenses.{side}.file 指向 {name}，但包里没有同名条目",
                    f"licenses.{side}.file",
                    hint="条目名区分大小写；用 repair-package 规范化。")
        elif canonical in entries and not str(licence.get("text") or "").strip():
            add("LICENSE_FILE_UNREFERENCED",
                f"包里带了 {canonical}，但 licenses.{side} 既没有 file 也没有 text",
                f"licenses.{side}",
                hint=f"把 licenses.{side}.file 设为 {canonical}，否则 App 读不到许可全文。")
        if side == "creator" and name and name in entries:
            if not str(licence.get("url") or "").strip() and not str(licence.get("name") or "").strip():
                add("LICENSE_CREATOR_NAME",
                    "creator 用文件承载条款时仍需 name 或 url 供阅读器展示",
                    "licenses.creator")


def _book_errors(book: dict, report: dict) -> None:
    def add(code: str, message: str, path: str = "/", hint: str = "") -> None:
        report["issues"].append(_issue(code, "book.json", message, path, hint))

    if book.get("schemaVersion") != BOOK_SCHEMA_VERSION:
        add("BOOK_FORMAT", f"book.schemaVersion 必须是 {BOOK_SCHEMA_VERSION}，"
            f"实际是 {book.get('schemaVersion')!r}", "schemaVersion")
        return
    if not str(book.get("id") or "").strip():
        add("FIELD_EMPTY", "book.id 不能为空", "id")
    if not _localised_object(book.get("title")):
        add("LOCALISED_TYPE", "book.title 必须是 {zh, en?} 对象", "title")
    if not _localised_object(book.get("description")):
        add("LOCALISED_TYPE", "book.description 必须是 {zh, en?} 对象", "description")
    chapters = book.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        add("NO_CHAPTERS", "book 没有章节", "chapters")
        return

    seen: set[str] = set()

    def claim(value, kind: str, path: str) -> None:
        if not isinstance(value, str) or not value.strip():
            add("ID_EMPTY", f"{kind} id 为空", path)
            return
        if value in seen:
            add("ID_DUPLICATE", f"id {value} 重复（{kind}）", path)
        seen.add(value)

    for chapter_index, chapter in enumerate(chapters, start=1):
        if not isinstance(chapter, dict):
            add("BAD_CHAPTER", f"第 {chapter_index} 章不是对象", f"/chapters/{chapter_index}")
            continue
        chapter_path = f"/{chapter.get('id') or chapter_index}"
        claim(chapter.get("id"), "chapter", chapter_path)
        if chapter.get("number") != chapter_index:
            add("CHAPTER_NUMBER", f"chapter.number 应为 {chapter_index}", chapter_path)
        if chapter.get("title") is not None and not _localised_object(chapter.get("title")):
            add("LOCALISED_TYPE", "章节标题必须是 {zh, en?} 对象", f"{chapter_path}/title")
        units = chapter.get("units")
        if not isinstance(units, list) or not units:
            add("NO_UNITS", "章节没有单元", f"{chapter_path}/units")
            continue
        for unit_index, unit in enumerate(units, start=1):
            if not isinstance(unit, dict):
                add("BAD_UNIT", f"单元 {unit_index} 不是对象",
                    f"{chapter_path}/units/{unit_index}")
                continue
            unit_path = f"{chapter_path}/{unit.get('id') or unit_index}"
            claim(unit.get("id"), "unit", unit_path)
            if unit.get("title") is not None and not _localised_object(unit.get("title")):
                add("LOCALISED_TYPE", "单元标题必须是 {zh, en?} 对象", f"{unit_path}/title")
            if unit.get("number") != unit_index:
                add("UNIT_NUMBER", f"unit.number 应为章内序号 {unit_index}", unit_path)
            paragraphs = unit.get("paragraphs")
            if not isinstance(paragraphs, list) or not paragraphs:
                add("NO_PARAGRAPHS", "单元没有段落", f"{unit_path}/paragraphs")
                continue
            unit_text = "\n\n".join(str(item.get("text") or "") for item in paragraphs
                                    if isinstance(item, dict))
            unit_sentences: list[str] = []
            for paragraph in paragraphs:
                if isinstance(paragraph, dict):
                    unit_sentences.extend(
                        str(sentence.get("text") or "")
                        for sentence in paragraph.get("sentences") or []
                        if isinstance(sentence, dict)
                    )
            _unit_errors(unit, unit_path, unit_text, unit_sentences, add, claim)


def _unit_errors(unit: dict, unit_path: str, unit_text: str,
                 unit_sentences: list[str], add, claim) -> None:
    for paragraph in unit.get("paragraphs") or []:
        if not isinstance(paragraph, dict):
            add("BAD_PARAGRAPH", "段落不是对象", unit_path)
            continue
        paragraph_path = f"{unit_path}/{paragraph.get('id') or '?'}"
        claim(paragraph.get("id"), "paragraph", paragraph_path)
        text = str(paragraph.get("text") or "")
        if not text.strip():
            add("FIELD_EMPTY", "段落正文为空", paragraph_path)
        if HTML.search(text):
            add("HTML_IN_TEXT", "段落正文含 HTML", paragraph_path)
        sentences = paragraph.get("sentences")
        if sentences is not None:
            if not isinstance(sentences, list):
                add("SENTENCES_TYPE", "sentences 必须是数组", f"{paragraph_path}/sentences")
            else:
                stored = [str(item.get("text") or "") for item in sentences
                          if isinstance(item, dict)]
                expected = split_sentences(text)
                if stored != expected:
                    add("SENTENCE_SPLIT",
                        f"句子切分与冻结规则不一致（存 {len(stored)} 句，应为 {len(expected)} 句）",
                        f"{paragraph_path}/sentences",
                        hint="不要手改切句；回到工程重新 build/pack。")
                for index, sentence in enumerate(sentences, start=1):
                    if not isinstance(sentence, dict):
                        add("BAD_SENTENCE", f"第 {index} 句不是对象",
                            f"{paragraph_path}/sentences/{index}")
                        continue
                    if not str(sentence.get("text") or "").strip():
                        add("FIELD_EMPTY", f"第 {index} 句原文为空",
                            f"{paragraph_path}/sentences/{index}")
                    zh = sentence.get("zh")
                    if zh is not None:
                        if not str(zh).strip():
                            add("FIELD_EMPTY", f"第 {index} 句 zh 为空",
                                f"{paragraph_path}/sentences/{index}")
                        elif HTML.search(str(zh)):
                            add("HTML_IN_TRANSLATION", f"第 {index} 句译注含 HTML",
                                f"{paragraph_path}/sentences/{index}",
                                hint="译注只写纯文本。")
                    analysis = sentence.get("analysis")
                    if analysis is not None:
                        _analysis_errors(analysis, str(sentence.get("text") or ""),
                                         f"{paragraph_path}/sentences/{index}", add)

        hint_ids: set[str] = set()
        hint_keys: set[tuple[str, int]] = set()
        for hint in paragraph.get("hints") or []:
            if not isinstance(hint, dict):
                add("BAD_HINT", "提示不是对象", paragraph_path)
                continue
            hint_id = str(hint.get("id") or "")
            hint_path = f"{paragraph_path}/hint:{hint_id or '?'}"
            if hint_id in hint_ids:
                add("ID_DUPLICATE", f"提示 id {hint_id} 重复", hint_path)
            hint_ids.add(hint_id)
            if not hint_id:
                add("ID_EMPTY", "提示 id 为空", hint_path)
            if hint.get("kind") not in HINT_KINDS:
                add("HINT_KIND", f"提示 kind {hint.get('kind')!r} 不合法", hint_path)
            target = str(hint.get("target") or "")
            if not target.strip():
                add("FIELD_EMPTY", "提示 target 为空", hint_path)
            elif target.lower() not in text.lower():
                add("HINT_TARGET", f"提示 target {target!r} 不在所属段落里", hint_path)
            if not str(hint.get("zh") or "").strip():
                add("FIELD_EMPTY", "提示 zh 为空", hint_path)
            if not str(hint.get("en") or "").strip():
                add("FIELD_EMPTY", "提示 en 为空", hint_path)
            index = hint.get("sentence")
            if index is not None:
                if not isinstance(index, int) or not 1 <= index <= len(unit_sentences):
                    add("SENTENCE_RANGE", f"提示 sentence {index} 超出 1..{len(unit_sentences)}",
                        hint_path)
                elif target and target.lower() not in unit_sentences[index - 1].lower():
                    add("HINT_SENTENCE_TARGET",
                        f"提示 target {target!r} 不在它指向的第 {index} 句里", hint_path)
                key = (target.lower(), index)
                if key in hint_keys:
                    add("HINT_DUPLICATE", f"同一句里提示 {target!r} 重复", hint_path)
                hint_keys.add(key)
            example = hint.get("example")
            if example is not None:
                if not isinstance(example, dict) or not str(example.get("en") or "").strip():
                    add("HINT_EXAMPLE",
                        "提示 example 必须是 {en, zh?} 对象，且 en 非空（旧版 bookgen 写成字符串）",
                        hint_path, hint="用 bookgen 0.3.4 重新生成或重新 build。")
            context = hint.get("context")
            if context is not None and (
                not isinstance(context, dict) or not str(context.get("zh") or "").strip()
            ):
                add("LOCALISED_TYPE", "提示 context 必须是 {zh, en?} 且 zh 非空", hint_path)

    for index, item in enumerate(unit.get("quiz") or [], start=1):
        quiz_path = f"{unit_path}/quiz{index}"
        if not isinstance(item, dict):
            add("BAD_QUIZ", f"测验 {index} 不是对象", quiz_path)
            continue
        if not str(item.get("question") or "").strip():
            add("FIELD_EMPTY", f"测验 {index} 题干为空", quiz_path)
        options = item.get("options")
        if not isinstance(options, list) or len(options) < 2:
            add("QUIZ_OPTIONS", f"测验 {index} 至少需要两个选项", quiz_path)
        elif any(not str(option).strip() for option in options):
            add("FIELD_EMPTY", f"测验 {index} 有空选项", quiz_path)
        answer = item.get("answer")
        if not isinstance(answer, int) or not isinstance(options, list) \
                or not 0 <= answer < len(options):
            add("QUIZ_ANSWER", f"测验 {index} 答案越界", quiz_path)
        feedback = item.get("feedback")
        if not isinstance(feedback, dict):
            add("LOCALISED_TYPE", f"测验 {index} feedback 必须是 {{zh, en?}} 对象", quiz_path)
        elif not str(feedback.get("zh") or "").strip():
            add("FIELD_EMPTY", f"测验 {index} 缺少 feedback.zh", quiz_path)
        sentence = item.get("sentence")
        if sentence is not None:
            if not isinstance(sentence, int) or not 1 <= sentence <= len(unit_sentences):
                add("SENTENCE_RANGE",
                    f"测验 {index} sentence {sentence} 超出 1..{len(unit_sentences)}",
                    quiz_path)

    grammar = unit.get("grammar")
    if grammar is not None:
        grammar_path = f"{unit_path}/grammar"
        if not isinstance(grammar, dict):
            add("BAD_GRAMMAR", "grammar 不是对象", grammar_path)
            return
        excerpt = str(grammar.get("excerpt") or "")
        if not excerpt.strip():
            add("FIELD_EMPTY", "grammar.excerpt 为空", grammar_path)
        elif excerpt not in unit_text:
            add("GRAMMAR_EXCERPT", "grammar.excerpt 不是本单元原文", grammar_path)
        if not _localised_object(grammar.get("focus")):
            add("LOCALISED_TYPE", "grammar.focus 必须是 {zh, en?} 对象", grammar_path)
        point_ids = grammar.get("pointIds") or []
        if not isinstance(point_ids, list) or any(not isinstance(pid, str) for pid in point_ids):
            add("GRAMMAR_POINT_IDS", "grammar.pointIds 必须是字符串数组", grammar_path)
        elif len(set(point_ids)) != len(point_ids):
            add("GRAMMAR_POINT_IDS", "grammar.pointIds 有重复", grammar_path)
        elif not point_ids and not (
            _localised_has_text(grammar.get("explain"))
            and _localised_has_text(grammar.get("form"))
        ):
            add("GRAMMAR_INLINE", "pointIds 为空时必须写 explain + form", grammar_path)
        for field in ("explain", "form"):
            value = grammar.get(field)
            if value is not None and not _localised_object(value):
                add("LOCALISED_TYPE", f"grammar.{field} 必须是 {{zh, en?}} 对象", grammar_path)


def _analysis_errors(analysis, sentence_text: str, path: str, add) -> None:
    if not isinstance(analysis, dict):
        add("BAD_ANALYSIS", "analysis 不是对象", path)
        return
    if analysis.get("level") not in CEFR_LEVELS:
        add("ANALYSIS_LEVEL", "analysis.level 必须是 A1–C2", path)
    if not str(analysis.get("core") or "").strip():
        add("FIELD_EMPTY", "analysis.core 是必填", path)
    parts = analysis.get("parts")
    if not isinstance(parts, list) or not 1 <= len(parts) <= 4:
        add("ANALYSIS_PARTS", "analysis.parts 必须有 1–4 项", path)
    else:
        for index, part in enumerate(parts, start=1):
            if not isinstance(part, dict):
                add("BAD_ANALYSIS", f"analysis part {index} 不是对象", path)
                continue
            text = str(part.get("text") or "")
            if not text or text not in sentence_text:
                add("ANALYSIS_PART_TEXT", f"analysis part {index} 不是本句原文", path)
            if part.get("role") not in ANALYSIS_ROLES:
                add("ANALYSIS_ROLE", f"analysis part {index} role 不合法", path)
            if not str(part.get("zh") or "").strip():
                add("FIELD_EMPTY", f"analysis part {index} 缺少 zh", path)


def _cross_errors(manifest: dict, book: dict, entries: dict[str, bytes], report: dict) -> None:
    def add(code: str, message: str, file: str, field: str = "") -> None:
        report["issues"].append(_issue(code, file, message, field))

    if book.get("id") != manifest.get("bookId"):
        add("BOOK_ID_MISMATCH",
            f"book.id {book.get('id')!r} 与 manifest.bookId {manifest.get('bookId')!r} 不一致",
            "book.json", "id")
    for language in ("zh", "en"):
        manifest_title = _localised(manifest.get("title")) or {}
        book_title = _localised(book.get("title")) or {}
        if manifest_title.get(language) and book_title.get(language) \
                and manifest_title[language] != book_title[language]:
            add("TITLE_MISMATCH",
                f"book.title.{language} 与 manifest.title.{language} 不一致",
                "book.json", f"title.{language}")
    author = str(book.get("author") or "").strip()
    if author and author != str(manifest.get("author") or "").strip():
        add("AUTHOR_MISMATCH", "book.author 与 manifest.author 不一致",
            "book.json", "author")

    words = sum(word_count(str(paragraph.get("text") or ""))
                for chapter in book.get("chapters") or []
                for unit in chapter.get("units") or []
                for paragraph in unit.get("paragraphs") or [])
    if isinstance(manifest.get("wordCount"), int) and manifest["wordCount"] != words:
        add("WORDCOUNT_MISMATCH",
            f"manifest.wordCount {manifest['wordCount']} 与正文 {words} 不一致",
            "manifest.json", "wordCount")

    computed = _content_status(book)
    if manifest.get("contentStatus") in CONTENT_STATUSES \
            and computed in CONTENT_STATUSES and manifest["contentStatus"] != computed:
        report["warnings"].append(
            f"manifest.contentStatus={manifest['contentStatus']}，按内容应为 {computed}"
        )


def _unit_gaps(unit: dict) -> list[str]:
    gaps: list[str] = []
    if not _localised_has_text(unit.get("title")):
        gaps.append("标题")
    if not _localised_has_text(unit.get("introduction")):
        gaps.append("导读")
    complete = bool(unit.get("paragraphs")) and all(
        paragraph.get("sentences")
        and all(str(sentence.get("zh") or "").strip()
                for sentence in paragraph.get("sentences") or [])
        for paragraph in unit.get("paragraphs") or []
    )
    if not complete:
        gaps.append("句译")
    if not unit.get("quiz"):
        gaps.append("测验")
    grammar = unit.get("grammar") or {}
    primary = (grammar.get("pointIds") or [None])[0]
    if not _localised_has_text(grammar.get("focus")) or not (
        primary or (_localised_has_text(grammar.get("explain"))
                    and _localised_has_text(grammar.get("form")))
    ):
        gaps.append("语法")
    return gaps


def _content_status(book: dict) -> str:
    units = [unit for chapter in book.get("chapters") or []
             for unit in chapter.get("units") or []]
    gaps = [_unit_gaps(unit) for unit in units]
    if gaps and all(not item for item in gaps):
        return "complete"
    if any(not item for item in gaps):
        return "sample"
    return "skeleton"


def inspect_bytes(data: bytes, package: str = "") -> dict:
    """Check final package bytes and return the structured report."""
    report: dict = {
        "ok": False,
        "package": package,
        "sizeBytes": len(data),
        "sha256": sha256_of(data),
        "entries": [],
        "format": {
            "package": None,
            "book": None,
            "minAppVersionCode": None,
            "requiredMinAppVersionCode": MIN_APP_VERSION_CODE,
        },
        "json": {},
        "errors": [],
        "issues": [],
        "warnings": [],
    }
    entries = _read_entries(data, report)
    if entries is None:
        report["ok"] = False
        report["errors"] = [item["message"] for item in report["issues"]]
        return report
    report["entries"] = [{"name": name, "sizeBytes": len(value)}
                         for name, value in entries.items()]
    report["json"] = {}

    manifest = book = None
    for name in ("manifest.json", "book.json"):
        if name not in entries:
            continue
        try:
            value = parse_json_entry(name, entries[name])
        except ValueError as error:
            report["issues"].append(_issue(
                "JSON_INVALID", name, str(error),
                hint="重新运行 bookgen pack；若是 Gutenberg 文本混进 book.json，用 repair-package。",
            ))
            continue
        report["json"][name] = {
            "schemaVersion": value.get("schemaVersion"),
            "id": value.get("bookId") or value.get("id"),
            "chapters": len(value.get("chapters") or []),
        }
        if name == "manifest.json":
            manifest = value
        else:
            book = value

    if manifest is not None:
        report["format"]["package"] = manifest.get("schemaVersion")
        report["format"]["minAppVersionCode"] = manifest.get("minAppVersionCode")
        _manifest_errors(manifest, entries, report)
    if book is not None:
        report["format"]["book"] = book.get("schemaVersion")
        _book_errors(book, report)
    # Cross-checks only make sense once the manifest is a format 2 manifest;
    # otherwise a single version error would cascade into id/author noise.
    if manifest is not None and book is not None \
            and manifest.get("schemaVersion") == PACKAGE_SCHEMA_VERSION \
            and book.get("schemaVersion") == BOOK_SCHEMA_VERSION:
        _cross_errors(manifest, book, entries, report)
    _check_cover(entries, report)

    report["errors"] = [item["message"] for item in report["issues"]]
    report["ok"] = not report["issues"]
    return report


def inspect_package(path: Path | str) -> dict:
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"找不到包：{path}")
    try:
        data = path.read_bytes()
    except OSError as error:
        raise ValueError(f"读不了包 {path}：{error}") from error
    return inspect_bytes(data, str(path))


def require_valid(data: bytes, package: str = "") -> dict:
    """Return the report or raise [PackageError] with every issue attached."""
    report = inspect_bytes(data, package)
    if not report["ok"]:
        messages = [f"[{item['code']}] {item['message']}" for item in report["issues"][:8]]
        raise PackageError("包未通过验收：" + "；".join(messages), report["issues"])
    return report


def normalize_repaired_entries(entries: dict[str, bytes]) -> tuple[dict[str, bytes], list[str]]:
    """Map legacy / wrong-case licence entry names onto the two canonical names."""
    notes: list[str] = []
    fixed: dict[str, bytes] = {}
    seen_lower: dict[str, str] = {}
    for name, data in entries.items():
        canonical = name if name in ENTRY_NAMES else None
        if canonical is None:
            canonical = LEGACY_ENTRIES.get(name)
        if canonical is None and name.lower() in {item.lower() for item in ENTRY_NAMES}:
            canonical = next(item for item in ENTRY_NAMES if item.lower() == name.lower())
        if canonical is None:
            fixed[name] = data
            continue
        if canonical in fixed or seen_lower.get(canonical.lower()):
            raise PackageError(
                f"包内同时存在 {name} 与 {seen_lower.get(canonical.lower(), canonical)}，"
                "无法判断哪一份是有效许可",
                [_issue("ENTRY_AMBIGUOUS", name,
                         f"{name} 与 {canonical} 指向同一个标准条目",
                         hint="删掉多余的一份再修复。")],
            )
        seen_lower[canonical.lower()] = name
        fixed[canonical] = data
        if canonical != name:
            notes.append(f"{name} → {canonical}")
    return fixed, notes


def rewrite_licence_refs(manifest: dict, renamed: dict[str, str]) -> dict:
    """Point manifest licences at the canonical file after a rename."""
    if not renamed:
        return manifest
    manifest = json.loads(json.dumps(manifest))
    for side, canonical in (("source", "LICENSE-SOURCE.txt"),
                            ("creator", "LICENSE-CREATOR.txt")):
        licence = (manifest.get("licenses") or {}).get(side)
        if not isinstance(licence, dict):
            continue
        name = licence.get("file")
        if name in renamed:
            licence["file"] = renamed[name]
        elif name is None and canonical in renamed.values():
            # The entry existed but was never referenced; point at it now.
            licence["file"] = canonical
    return manifest
