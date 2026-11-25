"""Public-domain title lookup and metadata lookup.

Only Project Gutenberg's catalog (via Gutendex) is used for text: it is a
public-domain catalog, so a title alone can never pull a copyrighted book. A
user-supplied text may additionally be paired with OpenLibrary metadata; that
path never downloads the text.

The network functions are injectable so tests stay offline.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

GUTENDEX = "https://gutendex.com/books"
OPENLIBRARY = "https://openlibrary.org/search.json"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
BOOK_HINTS = (
    "novel", "book", "novella", "poem", "poetry", "play", "memoir", "autobiography",
    "essay", "short story", "written work", "children's", "collection", "tale", "literary",
)
HEADERS = {"User-Agent": "Pagelence-bookgen/0.1 (+https://selwiro.github.io/pagelence/)"}
TEXT_FORMATS = ("text/plain; charset=utf-8", "text/plain; charset=us-ascii", "text/plain")

#: macOS framework builds of Python ship without a CA bundle; LibreSSL's system
#: bundle is the usual fix. Homebrew and Linux paths are included for the rest.
CA_BUNDLES = (
    "/etc/ssl/cert.pem",
    "/opt/homebrew/etc/openssl@3/cert.pem",
    "/usr/local/etc/openssl@3/cert.pem",
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
)


class NetworkError(RuntimeError):
    pass


_PROXY: str | None = None


def set_proxy(url: str | None) -> None:
    """Set an HTTP proxy for every source adapter; empty string clears it."""
    global _PROXY
    _PROXY = (url or "").strip() or None


def get_proxy() -> str | None:
    return _PROXY or os.environ.get("BOOKGEN_PROXY") or None


def _ssl_context() -> ssl.SSLContext:
    candidates = []
    if os.environ.get("SSL_CERT_FILE"):
        candidates.append(os.environ["SSL_CERT_FILE"])
    candidates.extend(CA_BUNDLES)
    for candidate in candidates:
        try:
            if Path(candidate).is_file():
                return ssl.create_default_context(cafile=candidate)
        except (OSError, ssl.SSLError):
            continue
    return ssl.create_default_context()


def _needs_curl(error: BaseException) -> bool:
    reason = getattr(error, "reason", error)
    text = str(reason).upper()
    return isinstance(reason, ssl.SSLError) or ("CERTIFICATE" in text and "VERIFY" in text)


def _curl(url: str, timeout: int) -> bytes:
    """Last resort: macOS curl uses the system keychain, framework Python may not."""
    curl = shutil.which("curl") or "/usr/bin/curl"
    if not Path(curl).is_file():
        raise NetworkError(
            "系统没有可用的 CA 证书，也没有 curl。请设置 SSL_CERT_FILE，"
            "或运行 Python 的 Install Certificates.command。"
        )
    command = [curl, "-fsSL", "--proto", "=https", "--max-time", str(timeout)]
    if get_proxy():
        command += ["--proxy", get_proxy()]
    command.append(url)
    result = subprocess.run(command, capture_output=True)
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()[:240]
        raise NetworkError(f"下载失败：{detail or f'curl exited {result.returncode}'}")
    return result.stdout


def _opener(context: ssl.SSLContext):
    handlers = [urllib.request.HTTPSHandler(context=context)]
    proxy = get_proxy()
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener(*handlers)


def _open(url: str, timeout: int = 20) -> bytes:
    request = urllib.request.Request(url, headers=HEADERS)
    context = _ssl_context()
    try:
        if get_proxy():
            response = _opener(context).open(request, timeout=timeout)
        else:
            response = urllib.request.urlopen(request, timeout=timeout, context=context)
        with response:
            return response.read()
    except urllib.error.HTTPError as error:
        raise NetworkError(f"请求失败（HTTP {error.code}）：{url}") from error
    except urllib.error.URLError as error:
        if _needs_curl(error):
            return _curl(url, timeout)
        raise NetworkError(f"无法连接网络：{error.reason}") from error
    except TimeoutError as error:
        raise NetworkError("网络超时：目标站点没有响应（可能被防火墙或代理拦截）") from error


def get_json(url: str, timeout: int = 20) -> dict:
    try:
        return json.loads(_open(url, timeout).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise NetworkError(f"接口返回的不是 JSON：{error}") from error


def get_bytes(url: str, timeout: int = 60) -> bytes:
    return _open(url, timeout)


def normalize_gutendex_item(item: dict) -> dict | None:
    languages = item.get("languages") or []
    if "en" not in languages:
        return None
    formats = item.get("formats") or {}
    text_url = next((formats[name] for name in TEXT_FORMATS if formats.get(name)), None)
    if not text_url:
        return None
    return {
        "source": "gutenberg",
        "id": item.get("id"),
        "title": item.get("title"),
        "authors": [author.get("name") for author in item.get("authors") or [] if author.get("name")],
        "languages": languages,
        "subjects": (item.get("subjects") or [])[:5],
        "downloadCount": item.get("download_count"),
        "textUrl": text_url,
        "pageUrl": f"https://www.gutenberg.org/ebooks/{item.get('id')}",
        "license": {
            "type": "public-domain",
            "publicDomain": ["US"],
            "note": "Project Gutenberg 收录的美国公版文本；在中国大陆分发前仍需按作者卒年单独判断。",
        },
    }


def parse_gutendex(payload: dict) -> list[dict]:
    books = []
    for item in payload.get("results") or []:
        entry = normalize_gutendex_item(item)
        if entry:
            books.append(entry)
    return books


def search_public_domain(query: str, fetcher=get_json) -> list[dict]:
    if not query.strip():
        raise ValueError("请输入书名")
    url = f"{GUTENDEX}?search={urllib.parse.quote(query.strip())}"
    return parse_gutendex(fetcher(url))


def parse_openlibrary(payload: dict) -> list[dict]:
    results = []
    for item in (payload.get("docs") or [])[:10]:
        results.append({
            "source": "openlibrary",
            "key": item.get("key"),
            "title": item.get("title"),
            "authors": item.get("author_name") or [],
            "firstPublishYear": item.get("first_publish_year"),
            "publishers": (item.get("publisher") or [])[:3],
            "subjects": (item.get("subject") or [])[:5],
            "editionCount": item.get("edition_count"),
            "pageUrl": f"https://openlibrary.org{item.get('key')}" if item.get("key") else None,
        })
    return results


def _claim_values(entity: dict, prop: str) -> list:
    return ((entity.get("claims") or {}).get(prop) or [])


def _claim_year(entity: dict) -> int | None:
    for claim in _claim_values(entity, "P577"):
        value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value") or {}
        text = str(value.get("time") or "")
        if text.startswith("+"):
            text = text[1:]
        if len(text) >= 4 and text[:4].isdigit():
            return int(text[:4])
    return None


def _claim_ids(entity: dict, prop: str) -> list[str]:
    ids = []
    for claim in _claim_values(entity, prop):
        value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value") or {}
        if value.get("id"):
            ids.append(value["id"])
    return ids


def _author_from_description(description: str) -> str | None:
    text = description or ""
    if "edited by" in text.lower():
        return None
    match = re.search(r"\bby\s+([A-Z][^,;()]{2,60})", text)
    return match.group(1).strip(" .") if match else None


def _wikidata_url(params: dict) -> str:
    return WIKIDATA_API + "?" + urllib.parse.urlencode(params)


def search_wikidata(query: str, fetcher=get_json, limit: int = 8) -> list[dict]:
    """Fallback metadata: Wikidata books, used when OpenLibrary is unreachable."""
    search = fetcher(_wikidata_url({
        "action": "wbsearchentities", "search": query.strip(), "language": "en",
        "type": "item", "limit": str(limit), "format": "json",
    }))
    candidates = []
    for item in search.get("search") or []:
        description = str(item.get("description") or "")
        candidates.append({
            "id": item.get("id"),
            "title": item.get("label") or item.get("id"),
            "description": description,
        })
    if not candidates:
        return []

    bookish = [
        item for item in candidates
        if not item["description"] or any(word in item["description"].lower() for word in BOOK_HINTS)
    ]
    chosen = bookish or candidates
    ids = [item["id"] for item in chosen if item["id"]]
    payload = fetcher(_wikidata_url({
        "action": "wbgetentities", "ids": "|".join(ids), "props": "claims|labels|descriptions",
        "languages": "en|zh", "format": "json",
    }))
    entities = payload.get("entities") or {}

    author_ids: list[str] = []
    for qid in ids:
        author_ids.extend(_claim_ids(entities.get(qid) or {}, "P50"))
    authors: dict[str, str] = {}
    if author_ids:
        author_payload = fetcher(_wikidata_url({
            "action": "wbgetentities", "ids": "|".join(sorted(set(author_ids))),
            "props": "labels", "languages": "en", "format": "json",
        }))
        for qid, entity in (author_payload.get("entities") or {}).items():
            labels = entity.get("labels") or {}
            if labels.get("en", {}).get("value"):
                authors[qid] = labels["en"]["value"]

    results = []
    for item in chosen:
        qid = item["id"]
        entity = entities.get(qid) or {}
        labels = entity.get("labels") or {}
        descriptions = entity.get("descriptions") or {}
        label = (labels.get("en") or {}).get("value") or item["title"]
        names = [authors[author_id] for author_id in _claim_ids(entity, "P50") if author_id in authors]
        if not names:
            fallback_author = _author_from_description(item["description"])
            names = [fallback_author] if fallback_author else []
        result = {
            "source": "wikidata",
            "key": qid,
            "title": label,
            "authors": names,
            "firstPublishYear": _claim_year(entity),
            "description": item["description"],
            "subjects": [],
            "pageUrl": f"https://www.wikidata.org/wiki/{qid}",
        }
        if (labels.get("zh") or {}).get("value"):
            result["titleZh"] = labels["zh"]["value"]
        if (descriptions.get("zh") or {}).get("value"):
            result["descriptionZh"] = descriptions["zh"]["value"]
        results.append(result)
    return results


def _title_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").lower())


def search_metadata(query: str, fetcher=None) -> list[dict]:
    if not query.strip():
        raise ValueError("请输入书名")
    fetcher = fetcher or (lambda url: get_json(url, timeout=6))
    url = f"{OPENLIBRARY}?q={urllib.parse.quote(query.strip())}&limit=8"
    try:
        primary = parse_openlibrary(fetcher(url))
    except (NetworkError, ValueError) as error:
        try:
            results = search_wikidata(query, fetcher)
        except NetworkError as fallback_error:
            raise NetworkError(f"OpenLibrary 不可用（{error}）；Wikidata 也不可用（{fallback_error}）") from fallback_error
        if results:
            return results
        raise NetworkError(f"OpenLibrary 与 Wikidata 都没有结果（{error}）") from error

    # OpenLibrary has richer bibliographic data but no Chinese labels; borrow
    # them from Wikidata when it is reachable, without replacing the primary rows.
    try:
        chinese = search_wikidata(query, fetcher)
    except NetworkError:
        return primary
    by_title = {_title_key(item.get("title", "")): item for item in chinese if item.get("title")}
    for item in primary:
        match = by_title.get(_title_key(item.get("title", "")))
        if not match:
            continue
        if match.get("titleZh"):
            item["titleZh"] = match["titleZh"]
        if match.get("descriptionZh"):
            item["descriptionZh"] = match["descriptionZh"]
        if not item.get("description") and match.get("description"):
            item["description"] = match["description"]
    return primary


def fetch_public_domain(book_id: int, out, fetcher_json=get_json, fetcher_bytes=get_bytes) -> dict:
    from pathlib import Path

    entry = normalize_gutendex_item(fetcher_json(f"{GUTENDEX}/{int(book_id)}"))
    if not entry:
        raise ValueError(f"Gutenberg #{book_id} 没有可用的英文纯文本")
    data = fetcher_bytes(entry["textUrl"])
    if not data.strip():
        raise ValueError("下载到的文本为空")
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    from .paths import sha256_of

    entry["path"] = str(path)
    entry["sizeBytes"] = len(data)
    entry["sha256"] = sha256_of(data)
    return entry
