"""Minimal EPUB 3/2 text extraction: container → OPF → spine XHTML → paragraphs.

Scope is deliberately narrow: words only. Images, CSS, fonts and nav pages are
ignored; DRM-protected EPUBs cannot be opened. One spine document becomes one
chapter unless it contains `h1`/`h2` headings, in which case each heading starts
a chapter.
"""

from __future__ import annotations

import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from pathlib import Path

from .paths import word_count


class EpubError(ValueError):
    pass


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\u00a0", " ").replace("\u3000", " ")
    return re.sub(r"\s+", " ", text).strip()


class _Blocks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items: list[tuple[str, str]] = []
        self._kind: str | None = None
        self._buffer: list[str] = []
        self._skip = 0
        self._title = ""
        self._in_title = False
        self._body = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in {"script", "style", "nav"}:
            self._skip += 1
        elif tag == "body":
            self._body += 1
        elif tag == "title":
            self._in_title = True
        elif tag in {"h1", "h2", "h3"}:
            self._flush()
            self._kind = tag
        elif tag in {"p", "blockquote", "li"}:
            self._flush()
            self._kind = "p"
        elif tag == "br":
            self._buffer.append(" ")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in {"script", "style", "nav"}:
            self._skip = max(0, self._skip - 1)
        elif tag == "body":
            self._body = max(0, self._body - 1)
        elif tag == "title":
            self._in_title = False
        elif tag in {"h1", "h2", "h3", "p", "blockquote", "li"}:
            self._flush()

    def handle_data(self, data):
        if self._in_title:
            self._title += data
        if self._skip or not self._body:
            return
        if self._kind is None:
            self._kind = "p"
        self._buffer.append(data)

    def _flush(self):
        if self._kind is None:
            self._buffer = []
            return
        text = _normalise("".join(self._buffer))
        if text:
            self.items.append((self._kind, text))
        self._kind = None
        self._buffer = []

    @property
    def title(self) -> str:
        return _normalise(self._title)

    def close(self):
        super().close()
        self._flush()


def _read(zip_file: zipfile.ZipFile, name: str) -> bytes:
    try:
        return zip_file.read(name)
    except KeyError as error:
        raise EpubError(f"EPUB 缺少条目 {name}") from error


def _opf_path(zip_file: zipfile.ZipFile) -> str:
    try:
        container = ET.fromstring(_read(zip_file, "META-INF/container.xml"))
        rootfile = container.find(".//{*}rootfile")
        if rootfile is not None and rootfile.get("full-path"):
            return rootfile.get("full-path")
    except ET.ParseError:
        pass
    candidates = [name for name in zip_file.namelist() if name.lower().endswith(".opf")]
    if not candidates:
        raise EpubError("找不到 OPF 文件，可能不是有效的 EPUB")
    return candidates[0]


def _resolve(base: str, href: str) -> str:
    """Resolve an OPF href against the OPF's own directory.

    `base` is the OPF path (`OEBPS/content.opf`, or `content.opf` when the OPF
    sits at the ZIP root). The old `rsplit("/", 1)[0]` turned the root case into
    `content.opf/chapter1.xhtml`, so every linked document looked missing.
    """
    if not base:
        return href
    from posixpath import dirname, join, normpath
    from urllib.parse import unquote

    href = unquote(href.split("#", 1)[0])
    folder = dirname(base)
    return normpath(join(folder, href)) if folder else normpath(href)


def _spine(zip_file: zipfile.ZipFile) -> tuple[list[str], dict]:
    opf_path = _opf_path(zip_file)
    try:
        opf = ET.fromstring(_read(zip_file, opf_path))
    except ET.ParseError as error:
        raise EpubError(f"OPF 无法解析：{error}") from error

    metadata = {}
    title = opf.find(".//{http://purl.org/dc/elements/1.1/}title")
    creator = opf.find(".//{http://purl.org/dc/elements/1.1/}creator")
    if title is not None and title.text:
        metadata["title"] = _normalise(title.text)
    if creator is not None and creator.text:
        metadata["author"] = _normalise(creator.text)

    items = {}
    for item in opf.findall(".//{*}manifest/{*}item"):
        if item.get("id") and item.get("href"):
            items[item.get("id")] = _resolve(opf_path, item.get("href"))

    documents = []
    for itemref in opf.findall(".//{*}spine/{*}itemref"):
        href = items.get(itemref.get("idref"))
        if href:
            documents.append(href)
    if not documents:
        documents = sorted(name for name in zip_file.namelist() if name.lower().endswith((".xhtml", ".html", ".htm")))
    return documents, metadata


def _document_items(data: bytes) -> tuple[list[tuple[str, str]], str]:
    parser = _Blocks()
    try:
        parser.feed(data.decode("utf-8", "replace"))
        parser.close()
    except Exception as error:  # html.parser is forgiving; this is a last resort
        raise EpubError(f"XHTML 解析失败：{error}") from error
    return parser.items, parser.title


def extract_chapters(path: Path | str) -> tuple[list[dict], dict]:
    path = Path(path)
    if not zipfile.is_zipfile(path):
        raise EpubError("不是 ZIP/EPUB 文件")
    chapters: list[dict] = []
    metadata: dict = {}

    with zipfile.ZipFile(path) as archive:
        documents, metadata = _spine(archive)
        read: list[str] = []
        skipped: list[dict] = []
        front: list[str] = []
        for document in documents:
            try:
                data = archive.read(document)
            except KeyError:
                skipped.append({"document": document, "reason": "missing from the ZIP"})
                continue
            items, title = _document_items(data)
            if not items:
                skipped.append({"document": document, "reason": "no readable text"})
                continue
            read.append(document)
            headings = [(index, text) for index, (kind, text) in enumerate(items) if kind in {"h1", "h2"}]
            if not headings:
                paragraphs = [text for kind, text in items if kind in {"p", "h3"}]
                if paragraphs:
                    chapters.append({"titleEn": title, "paragraphs": paragraphs})
                continue

            current: dict | None = None
            for index, (kind, text) in enumerate(items):
                if kind in {"h1", "h2"}:
                    current = {"titleEn": text, "paragraphs": []}
                    chapters.append(current)
                elif kind == "p":
                    if current is None:
                        front.append(text)
                    else:
                        current["paragraphs"].append(text)

    metadata["spineDocuments"] = len(documents)
    metadata["readDocuments"] = read
    if skipped:
        metadata["skipped"] = skipped

    result: list[dict] = []
    if front and sum(word_count(item) for item in front) >= 60:
        result.append({
            "number": 1,
            "title": {"zh": "前言", "en": metadata.get("title") or "Front Matter"},
            "unnumbered": True,
            "paragraphs": front,
        })

    for chapter in chapters:
        paragraphs = [item for item in chapter["paragraphs"] if item]
        if not paragraphs:
            continue
        number = len(result) + 1
        en = chapter.get("titleEn") or f"Chapter {number}"
        result.append({"number": number, "title": {"zh": f"第 {number} 章", "en": en}, "paragraphs": paragraphs})

    if not result:
        detail = ""
        if skipped:
            detail = "；未读取：" + "、".join(item["document"] for item in skipped[:5])
        raise EpubError(f"EPUB 里没有可提取的正文段落{detail}")
    for index, chapter in enumerate(result, start=1):
        chapter["number"] = index
        if not chapter.get("unnumbered"):
            chapter["title"]["zh"] = f"第 {index} 章"
    return result, metadata
