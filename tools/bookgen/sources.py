"""Public-domain source adapters: Gutenberg, Standard Ebooks, Wikisource.

Gutenberg comes as plain text, Standard Ebooks as EPUB, Wikisource as a rendered
page. Each adapter returns the same result shape so the wizard can mix them:

    {source, id, title, authors, pageUrl, downloadUrl, format, license, note}
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from urllib.parse import quote

from . import lookup

STANDARD_EBOOKS = "https://standardebooks.org/ebooks"
WIKISOURCE_API = "https://en.wikisource.org/w/api.php"
INTERNET_ARCHIVE = "https://archive.org"
SOURCES = ("all", "gutenberg", "internetarchive", "standardebooks", "wikisource")

_ITEM = re.compile(r'<li typeof="schema:Book" about="([^"]+)">(.*?)</li>', re.S)
_TITLE = re.compile(r'<span property="schema:name">([^<]+)</span>', re.S)
_AUTHOR = re.compile(r'<p class="author".*?property="schema:name">([^<]+)</span>', re.S)
_TAG = re.compile(r"<[^>]+>")

WIKISOURCE_DROP = (
    "This work was published before",
    "Public domain",
    "Retrieved from",
    "Privacy policy",
    "About Wikisource",
    "Disclaimers",
    "Creative Commons Attribution-ShareAlike",
    "Wikimedia Foundation",
    "Powered by MediaWiki",
)


def _clean(value: str) -> str:
    return html.unescape(_TAG.sub("", value)).strip()


def parse_standard_ebooks(page: str) -> list[dict]:
    books = []
    for slug, block in _ITEM.findall(page):
        title = _TITLE.search(block)
        author = _AUTHOR.search(block)
        if not title:
            continue
        path = slug.rstrip("/")
        parts = [part for part in path.split("/") if part][1:]
        if not parts:
            continue
        page_url = f"https://standardebooks.org{path}"
        epub_url = None
        books.append({
            "source": "standardebooks",
            "id": path,
            "title": _clean(title.group(1)),
            "authors": [_clean(author.group(1))] if author else [],
            "pageUrl": page_url,
            "downloadUrl": epub_url,
            "format": "epub",
            "manual": True,
            "license": {
                "type": "public-domain",
                "publicDomain": ["US"],
                "note": "Standard Ebooks 的公版校订本；具体公版地区以原书为准。",
            },
            "note": "请打开 Standard Ebooks 页面手动下载 EPUB，再回到这里上传。",
        })
    return books


def parse_internet_archive(payload: dict) -> list[dict]:
    books = []
    for doc in ((payload.get("response") or {}).get("docs") or []):
        identifier = doc.get("identifier")
        if not identifier:
            continue
        creator = doc.get("creator")
        if isinstance(creator, list):
            authors = [str(name) for name in creator if name]
        else:
            authors = [str(creator)] if creator else []
        title = doc.get("title")
        if isinstance(title, list):
            title = title[0] if title else identifier
        books.append({
            "source": "internetarchive",
            "id": identifier,
            "title": title or identifier,
            "authors": authors,
            "year": doc.get("year"),
            "pageUrl": f"https://archive.org/details/{identifier}",
            "downloadUrl": None,
            "format": "text",
            "license": {
                "type": "public-domain",
                "publicDomain": ["US"],
                "note": "Internet Archive 条目；公版状态以条目页为准，建包前请确认。",
            },
            "note": "Internet Archive OCR 文本；会自动挑选条目里的 .txt。",
        })
    return books


def search_internet_archive(query: str, fetcher=lookup.get_json) -> list[dict]:
    from urllib.parse import urlencode

    params = {
        "q": f"title:({query.strip()}) AND mediatype:texts",
        "fl[]": ["identifier", "title", "creator", "year", "downloads"],
        "rows": "8",
        "page": "1",
        "output": "json",
        "sort[]": "downloads desc",
    }
    url = f"{INTERNET_ARCHIVE}/advancedsearch.php?" + urlencode(params, doseq=True)
    return parse_internet_archive(fetcher(url))


def fetch_internet_archive(identifier: str, fetcher_json=lookup.get_json, fetcher_bytes=lookup.get_bytes) -> dict:
    from urllib.parse import quote

    meta = fetcher_json(f"{INTERNET_ARCHIVE}/metadata/{quote(identifier)}")
    files = meta.get("files") or []
    texts = [
        item for item in files
        if str(item.get("name") or "").lower().endswith(".txt")
        and not str(item.get("name") or "").startswith("__")
    ]
    if not texts:
        raise ValueError("Internet Archive 条目没有可用的 .txt 全文")
    preferred = next((item for item in texts if item["name"].lower().endswith("_djvu.txt")), None)
    if not preferred:
        preferred = max(texts, key=lambda item: int(item.get("size") or 0))
    name = preferred["name"]
    data = fetcher_bytes(f"{INTERNET_ARCHIVE}/download/{quote(identifier)}/{quote(name)}")
    text = data.decode("utf-8", "replace")
    if len(text) < 1000:
        raise ValueError("Internet Archive 下载到的文本太短，可能不是全书")
    return {
        "format": "text",
        "text": text,
        "warning": f"Internet Archive OCR 文本（{name}）；可能有识别错误，建好后请在结构页核对。",
    }


def search_standard_ebooks(query: str, fetcher=lookup._open) -> list[dict]:
    url = f"{STANDARD_EBOOKS}?query={quote(query.strip())}"
    return parse_standard_ebooks(fetcher(url).decode("utf-8", "replace"))


def parse_wikisource(payload: dict) -> list[dict]:
    books = []
    for item in (payload.get("query") or {}).get("search") or []:
        if item.get("ns", 0) != 0:
            continue
        title = item.get("title") or ""
        books.append({
            "source": "wikisource",
            "id": str(item.get("pageid") or title),
            "title": title,
            "authors": [],
            "pageUrl": f"https://en.wikisource.org/wiki/{quote(title.replace(' ', '_'))}",
            "downloadUrl": None,
            "format": "html",
            "license": {
                "type": "public-domain",
                "publicDomain": ["US"],
                "note": "英文维基文库；公版状态以页面标注为准。",
            },
            "note": "取渲染后的页面文字，可能含版本目录或前言。",
        })
    return books


def search_wikisource(query: str, fetcher=lookup.get_json) -> list[dict]:
    params = {
        "action": "query",
        "list": "search",
        "srsearch": query.strip(),
        "srlimit": "8",
        "format": "json",
    }
    url = WIKISOURCE_API + "?" + "&".join(f"{key}={quote(str(value))}" for key, value in params.items())
    return parse_wikisource(fetcher(url))


class _PageText(HTMLParser):
    """Turn rendered wiki HTML into plain paragraph blocks."""

    SKIP = {"style", "script", "noscript"}
    BLOCK = {"p", "div", "li", "blockquote", "h1", "h2", "h3", "h4", "td"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self._buffer: list[str] = []
        self._skip = 0
        self._in_block = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BLOCK:
            self._in_block += 1
        elif tag == "br":
            self._buffer.append(" ")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in self.SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in self.BLOCK:
            self._flush()
            self._in_block = max(0, self._in_block - 1)

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_block:
            self._buffer.append(data)

    def _flush(self):
        text = re.sub(r"\s+", " ", "".join(self._buffer)).strip()
        self._buffer = []
        if text:
            self.blocks.append(text)

    def close(self):
        self._flush()
        super().close()


CHAPTER_NAV = re.compile(r"^chapter\s+\d+$", re.I)
PAGE_ID = re.compile(r"^\d{4,}$")


def clean_wikisource_text(text: str, root_title: str = "") -> str:
    root = root_title.lower().replace("_", " ")
    blocks = []
    for block in text.split("\n\n"):
        low = block.lower()
        if CHAPTER_NAV.match(block) or PAGE_ID.match(block):
            continue
        if low.startswith(("listen to this text", "sister projects", "for other versions",
                           "this work was published", "retrieved from", "download")):
            continue
        if "wikidata item" in low or "file info" in low:
            continue
        if re.match(r"^\d{3,}", block) or "— chapter" in low:
            continue
        if root and "by lewis carrollchapter" in low:
            continue
        blocks.append(block)
    return "\n\n".join(blocks)


def wikisource_text(page_html: str) -> str:
    parser = _PageText()
    parser.feed(page_html)
    parser.close()
    blocks = [
        block for block in parser.blocks
        if not any(marker in block for marker in WIKISOURCE_DROP)
        and len(block.split()) >= 2
    ]
    return "\n\n".join(blocks)


def _parse_page(title: str, fetcher=lookup.get_json) -> str:
    params = {
        "action": "parse",
        "page": title,
        "prop": "text",
        "format": "json",
        "formatversion": "2",
        "redirects": "1",
    }
    url = WIKISOURCE_API + "?" + "&".join(f"{key}={quote(str(value))}" for key, value in params.items())
    payload = fetcher(url)
    page = (payload.get("parse") or {}).get("text")
    if not page:
        raise ValueError(f"维基文库页面 {title!r} 没有可提取的正文")
    return page


def _chapter_links(page_html: str, root_title: str) -> list[tuple[str, str]]:
    pattern = re.compile(r'href="(/wiki/[^"#]+)"[^>]*>([^<]{0,80})', re.S)
    links: list[tuple[str, str]] = []
    seen = set()
    prefix = root_title.replace(" ", "_")
    for href, label in pattern.findall(page_html):
        from urllib.parse import unquote

        path = unquote(href)
        if not path.startswith("/wiki/"):
            continue
        title = path[len("/wiki/"):].replace("_", " ")
        if "Chapter" not in title and "chapter" not in title:
            continue
        if root_title.replace("_", " ") not in title and prefix not in path:
            continue
        if title in seen:
            continue
        seen.add(title)
        links.append((title, html.unescape(_TAG.sub("", label)).strip()))
    return links[:40]


def fetch_wikisource(title: str, fetcher=lookup.get_json) -> dict:
    index_html = _parse_page(title, fetcher)
    links = _chapter_links(index_html, title)
    if len(links) >= 2:
        blocks: list[str] = []
        for number, (chapter_title, label) in enumerate(links, start=1):
            page = _parse_page(chapter_title, fetcher)
            text = clean_wikisource_text(wikisource_text(page), title)
            if not text:
                continue
            label_key = label.strip().rstrip(".").lower()
            body = [
                block for block in text.split("\n\n")
                if block.strip().rstrip(".").lower() != label_key
                and not block.strip().upper().startswith("CHAPTER ")
                and "by lewis carroll" not in block.lower()
            ]
            blocks.append(f"CHAPTER {number}. {label}".strip())
            blocks.extend(body)
        text = "\n\n".join(blocks)
        if len(text) >= 2000:
            return {
                "format": "text",
                "text": text,
                "warning": "维基文库按版本页下的章节页抓取；建好后请在结构页核对章节数与段首。",
            }

    text = clean_wikisource_text(wikisource_text(index_html), title)
    if len(text) < 2000:
        raise ValueError(
            "维基文库这一页可能只是版本目录，正文太短；请换一个版本页或改用 Gutenberg / Standard Ebooks"
        )
    return {
        "format": "text",
        "text": text,
        "warning": "维基文库取的是单页渲染文本，可能含前言或目录；建议建好后在结构页核对章节。",
    }


def fetch_source(item: dict) -> dict:
    source = item.get("source")
    if source == "gutenberg":
        data = lookup.get_bytes(item["downloadUrl"])
        return {
            "format": "text",
            "text": data.decode("utf-8", "replace"),
            "warning": "",
        }
    if source == "standardebooks":
        raise ValueError(
            "Standard Ebooks 不允许脚本直接下载；请打开页面手动下载 EPUB，"
            "再回到这里用「上传书籍文件」继续"
        )
    if source == "internetarchive":
        return fetch_internet_archive(item["id"])
    if source == "wikisource":
        return fetch_wikisource(item["title"])
    raise ValueError(f"unknown source {source!r}")


def search_all(query: str, source: str = "all") -> dict:
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}")
    if not query.strip():
        raise ValueError("请输入书名或作者")

    results: list[dict] = []
    errors: list[dict] = []

    def run(name: str, fn):
        if source not in {"all", name}:
            return
        try:
            results.extend(fn(query))
        except (ValueError, lookup.NetworkError, OSError) as error:
            errors.append({"source": name, "message": str(error)})

    run("gutenberg", lookup.search_public_domain)
    run("internetarchive", search_internet_archive)
    run("standardebooks", search_standard_ebooks)
    run("wikisource", search_wikisource)
    return {"results": results, "errors": errors}
