"""Source adapters, readability and wizard licence mapping, all offline."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))

from bookgen import webui  # noqa: E402
from bookgen.config import ProviderConfig, load_config, save_config  # noqa: E402
from bookgen.readability import recommend  # noqa: E402
from bookgen.sources import (  # noqa: E402
    clean_wikisource_text,
    fetch_internet_archive,
    parse_internet_archive,
    parse_standard_ebooks,
    parse_wikisource,
)

SEARCH_HTML = """<ol class="ebooks-list grid">
<li typeof="schema:Book" about="/ebooks/lewis-carroll/alices-adventures-in-wonderland/john-tenniel">
  <p><a href="/ebooks/lewis-carroll/alices-adventures-in-wonderland/john-tenniel" property="schema:url">
  <span property="schema:name">Alice’s Adventures in Wonderland</span></a></p>
  <p class="author" typeof="schema:Person" property="schema:author">
  <a href="https://standardebooks.org/ebooks/lewis-carroll"><span property="schema:name">Lewis Carroll</span></a></p>
</li>
<li typeof="schema:Book" about="/ebooks/jane-austen/pride-and-prejudice">
  <p><a href="/ebooks/jane-austen/pride-and-prejudice" property="schema:url">
  <span property="schema:name">Pride and Prejudice</span></a></p>
  <p class="author" property="schema:author"><span property="schema:name">Jane Austen</span></p>
</li>
</ol>"""

WIKISOURCE_PAYLOAD = {
    "query": {
        "search": [
            {"ns": 0, "title": "Alice's Adventures in Wonderland (1866)", "pageid": 1},
            {"ns": 4, "title": "Wikisource:Index", "pageid": 2},
        ]
    }
}


class SourceTest(unittest.TestCase):
    def test_standard_ebooks_parse(self):
        books = parse_standard_ebooks(SEARCH_HTML)
        self.assertEqual(len(books), 2)
        alice = books[0]
        self.assertEqual(alice["title"], "Alice’s Adventures in Wonderland")
        self.assertEqual(alice["authors"], ["Lewis Carroll"])
        self.assertTrue(alice["manual"])
        self.assertEqual(
            alice["pageUrl"],
            "https://standardebooks.org/ebooks/lewis-carroll/alices-adventures-in-wonderland/john-tenniel",
        )
        self.assertIsNone(alice["downloadUrl"])

    def test_wikisource_search_filters_main_namespace(self):
        books = parse_wikisource(WIKISOURCE_PAYLOAD)
        self.assertEqual(len(books), 1)
        self.assertEqual(books[0]["source"], "wikisource")
        self.assertIn("Alice", books[0]["title"])

    def test_wikisource_navigation_is_dropped(self):
        raw = "\n\n".join([
            "Chapter 2",
            "Listen to this text (help | file info or download)",
            "669807Alice's Adventures in Wonderland (1866) — Chapter 2",
            "Alice was beginning to get very tired.",
        ])
        cleaned = clean_wikisource_text(raw, "Alice's Adventures in Wonderland (1866)")
        self.assertEqual(cleaned, "Alice was beginning to get very tired.")


class InternetArchiveTest(unittest.TestCase):
    def test_parse_search_results(self):
        payload = {"response": {"docs": [{
            "identifier": "alice123", "title": "Alice in Wonderland",
            "creator": ["Carroll, Lewis"], "year": 1865,
        }]}}
        books = parse_internet_archive(payload)
        self.assertEqual(books[0]["source"], "internetarchive")
        self.assertEqual(books[0]["id"], "alice123")
        self.assertEqual(books[0]["authors"], ["Carroll, Lewis"])

    def test_fetch_prefers_djvu_text(self):
        meta = {"files": [
            {"name": "alice123_meta.xml", "size": "10"},
            {"name": "alice123_djvu.txt", "size": "900"},
            {"name": "other.txt", "size": "5000"},
        ]}
        seen = []

        def fetcher_bytes(url):
            seen.append(url)
            return b"Alice was beginning to get very tired. " * 40

        result = fetch_internet_archive("alice123", fetcher_json=lambda _url: meta, fetcher_bytes=fetcher_bytes)
        self.assertIn("_djvu.txt", seen[0])
        self.assertEqual(result["format"], "text")
        self.assertIn("Alice", result["text"])


class ConfigProxyTest(unittest.TestCase):
    def test_proxy_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            save_config(ProviderConfig(proxy="http://127.0.0.1:7890"), path)
            self.assertEqual(load_config(path).proxy, "http://127.0.0.1:7890")


class ReadabilityTest(unittest.TestCase):
    def test_simple_text_is_low(self):
        self.assertEqual(recommend("Tom is a boy. He has a dog. The dog is big.")["level"], "A1")

    def test_alice_excerpt_is_b1(self):
        text = (
            "Alice was beginning to get very tired of sitting by her sister on the bank, "
            "and of having nothing to do. Once or twice she had peeped into the book her "
            "sister was reading, but it had no pictures or conversations in it."
        )
        self.assertEqual(recommend(text)["level"], "B1")

    def test_empty_text_is_rejected(self):
        with self.assertRaises(ValueError):
            recommend("   ")


class LicenceMappingTest(unittest.TestCase):
    def test_public_domain_regions(self):
        source = webui._source_license({"sourceType": "public-domain", "sourceRegions": "cn, us"})
        self.assertEqual(source["publicDomain"], ["CN", "US"])

    def test_personal_use_requires_note(self):
        with self.assertRaises(ValueError):
            webui._source_license({"sourceType": "personal-use"})

    def test_custom_source_licence(self):
        source = webui._source_license({
            "sourceType": "custom",
            "sourceNote": "出版社书面授权",
            "sourceCustomName": "Publisher permission",
            "sourceCustomUrl": "https://example.test/permission",
        })
        self.assertEqual(source["type"], "custom")
        self.assertEqual(source["note"], "出版社书面授权")
        self.assertEqual(source["name"], "Publisher permission")

    def test_creator_all_rights_reserved(self):
        creator = webui._creator_license({"creatorLicense": "all-rights-reserved"})
        self.assertEqual(creator["type"], "all-rights-reserved")
        self.assertTrue(creator["text"])

    def test_creator_custom_needs_name_and_text(self):
        with self.assertRaises(ValueError):
            webui._creator_license({"creatorLicense": "custom"})
        creator = webui._creator_license({
            "creatorLicense": "custom",
            "creatorLicenseName": "仅限个人学习",
            "creatorLicenseText": "允许本人阅读，不允许再分发。",
        })
        self.assertEqual(creator["type"], "custom")
        self.assertIn("不允许再分发", creator["text"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
