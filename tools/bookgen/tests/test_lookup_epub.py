"""EPUB extraction and public-domain lookup tests, all offline."""

from __future__ import annotations

import json
import ssl
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))

from bookgen.epub import EpubError, extract_chapters  # noqa: E402
from bookgen import lookup  # noqa: E402
from bookgen.lookup import (  # noqa: E402
    NetworkError,
    fetch_public_domain,
    parse_gutendex,
    parse_openlibrary,
    search_public_domain,
)

CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""


def opf(title: str = "Test Book", creator: str = "Test Author") -> str:
    return f"""<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>{title}</dc:title><dc:creator>{creator}</dc:creator><dc:language>en</dc:language>
  </metadata>
  <manifest>
    <item id="c1" href="Text/c1.xhtml" media-type="application/xhtml+xml"/>
    <item id="c2" href="Text/c2.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="c1"/><itemref idref="c2"/></spine>
</package>"""


def xhtml(title: str, paragraphs: list[str]) -> str:
    body = "".join(f"<p>{text}</p>" for text in paragraphs)
    return f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head><title>{title}</title></head>
<body><h1>{title}</h1>{body}</body></html>"""


def make_epub(path: Path, documents: list[tuple[str, list[str]]] | None = None) -> Path:
    documents = documents or [
        ("The Pier", ["The harbour was dark. Mira carried a lamp.", "The boats moved against the ropes."]),
        ("The Stranger", ["A man in a grey coat waited.", "He asked if the lighthouse was open."]),
    ]
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", CONTAINER)
        archive.writestr("OEBPS/content.opf", opf())
        for index, (title, paragraphs) in enumerate(documents, start=1):
            archive.writestr(f"OEBPS/Text/c{index}.xhtml", xhtml(title, paragraphs))
    return path


class EpubTest(unittest.TestCase):
    def test_two_spine_documents(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_epub(Path(tmp) / "book.epub")
            chapters, metadata = extract_chapters(path)
            self.assertEqual(metadata["title"], "Test Book")
            self.assertEqual(metadata["author"], "Test Author")
            self.assertEqual(len(chapters), 2)
            self.assertEqual(chapters[0]["title"]["en"], "The Pier")
            self.assertEqual(len(chapters[0]["paragraphs"]), 2)
            self.assertEqual(chapters[1]["title"]["en"], "The Stranger")

    def test_multiple_headings_in_one_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "book.epub"
            body = """<?xml version="1.0"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head><title>All</title></head><body>
<h1>First</h1><p>One paragraph here.</p>
<h2>Second</h2><p>Another paragraph here.</p>
</body></html>"""
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("mimetype", "application/epub+zip")
                archive.writestr("META-INF/container.xml", CONTAINER)
                archive.writestr("OEBPS/content.opf", opf())
                archive.writestr("OEBPS/Text/c1.xhtml", body)
            chapters, _ = extract_chapters(path)
            self.assertEqual([chapter["title"]["en"] for chapter in chapters], ["First", "Second"])

    def test_not_a_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.epub"
            path.write_text("not a zip", encoding="utf-8")
            with self.assertRaises(EpubError):
                extract_chapters(path)

    def test_init_from_epub(self):
        from bookgen.cli import main

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = make_epub(root / "book.epub")
            project = root / "project"
            code = main([
                "init", str(project), "--from", str(path),
                "--creator", "Tester", "--level", "A2",
                "--license-type", "personal-use", "--license-note", "自备文本，仅限个人使用。",
                "--json",
            ])
            self.assertEqual(code, 0)
            meta = json.loads((project / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["title"]["en"], "Test Book")
            self.assertEqual(meta["author"], "Test Author")
            self.assertTrue(meta["unitRanges"])


GUTENDEX = {
    "results": [
        {
            "id": 11, "title": "Alice's Adventures in Wonderland",
            "authors": [{"name": "Carroll, Lewis"}], "languages": ["en"],
            "subjects": ["Fantasy"], "download_count": 1000,
            "formats": {"text/plain; charset=utf-8": "https://example.test/11.txt"},
        },
        {
            "id": 12, "title": "Les Fleurs", "authors": [], "languages": ["fr"],
            "formats": {"text/plain; charset=utf-8": "https://example.test/12.txt"},
        },
        {
            "id": 13, "title": "No Text", "authors": [], "languages": ["en"],
            "formats": {"application/epub+zip": "https://example.test/13.epub"},
        },
    ]
}


class LookupTest(unittest.TestCase):
    def setUp(self):
        lookup.set_proxy(None)

    def tearDown(self):
        lookup.set_proxy(None)

    def test_parse_filters_language_and_format(self):
        books = parse_gutendex(GUTENDEX)
        self.assertEqual([book["id"] for book in books], [11])
        self.assertEqual(books[0]["authors"], ["Carroll, Lewis"])
        self.assertEqual(books[0]["license"]["type"], "public-domain")

    def test_search_uses_fetcher(self):
        seen = []

        def fetcher(url):
            seen.append(url)
            return GUTENDEX

        books = search_public_domain("alice", fetcher=fetcher)
        self.assertEqual(len(books), 1)
        self.assertIn("search=alice", seen[0])

    def test_network_error_propagates(self):
        def fetcher(_url):
            raise NetworkError("无法连接网络：offline")

        with self.assertRaises(NetworkError):
            search_public_domain("alice", fetcher=fetcher)

    def test_fetch_writes_text_and_hash(self):
        single = dict(GUTENDEX["results"][0])
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "input" / "alice.txt"
            result = fetch_public_domain(
                11, out,
                fetcher_json=lambda _url: single,
                fetcher_bytes=lambda _url: b"Alice was beginning to get very tired.",
            )
            self.assertTrue(out.is_file())
            self.assertEqual(result["id"], 11)
            self.assertEqual(len(result["sha256"]), 64)
            self.assertEqual(result["sizeBytes"], out.stat().st_size)

    def test_ssl_certificate_failure_falls_back_to_curl(self):
        failure = urllib.error.URLError(ssl.SSLCertVerificationError("certificate verify failed"))
        with patch("bookgen.lookup.urllib.request.urlopen", side_effect=failure):
            with patch("bookgen.lookup._curl", return_value=b"ok") as curl:
                self.assertEqual(lookup._open("https://example.test/books"), b"ok")
                curl.assert_called_once()

    def test_network_timeout_does_not_use_curl(self):
        failure = urllib.error.URLError(TimeoutError("timed out"))
        with patch("bookgen.lookup.urllib.request.urlopen", side_effect=failure):
            with patch("bookgen.lookup._curl") as curl:
                with self.assertRaises(NetworkError):
                    lookup._open("https://example.test/books")
                curl.assert_not_called()

    def test_ssl_context_requires_verification(self):
        self.assertEqual(lookup._ssl_context().verify_mode, ssl.CERT_REQUIRED)

    def test_metadata_falls_back_to_wikidata(self):
        def fetcher(url):
            if "openlibrary.org" in url:
                raise NetworkError("offline")
            if "wbsearchentities" in url:
                return {"search": [{"id": "Q170583", "label": "Pride and Prejudice", "description": "1813 novel by Jane Austen"}]}
            if "Q170583" in url:
                return {"entities": {"Q170583": {
                    "labels": {"en": {"value": "Pride and Prejudice"}, "zh": {"value": "傲慢與偏見"}},
                    "descriptions": {"en": {"value": "1813 novel by Jane Austen"}, "zh": {"value": "简·奥斯丁小说"}},
                    "claims": {
                        "P50": [{"mainsnak": {"datavalue": {"value": {"id": "Q36322"}}}}],
                        "P577": [{"mainsnak": {"datavalue": {"value": {"time": "+1813-01-28T00:00:00Z"}}}}],
                    },
                }}}
            return {"entities": {"Q36322": {"labels": {"en": {"value": "Jane Austen"}}}}}

        results = lookup.search_metadata("Pride and Prejudice", fetcher=fetcher)
        self.assertEqual(results[0]["source"], "wikidata")
        self.assertEqual(results[0]["authors"], ["Jane Austen"])
        self.assertEqual(results[0]["firstPublishYear"], 1813)
        self.assertEqual(results[0]["titleZh"], "傲慢與偏見")
        self.assertEqual(results[0]["descriptionZh"], "简·奥斯丁小说")

    def test_openlibrary_metadata(self):
        payload = {"docs": [{"key": "/works/OL1W", "title": "Alice", "author_name": ["Lewis Carroll"], "first_publish_year": 1865, "edition_count": 30}]}
        results = parse_openlibrary(payload)
        self.assertEqual(results[0]["authors"], ["Lewis Carroll"])
        self.assertEqual(results[0]["firstPublishYear"], 1865)


if __name__ == "__main__":
    unittest.main(verbosity=2)
