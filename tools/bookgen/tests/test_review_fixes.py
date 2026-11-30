"""Regression tests for the 2026-11-25 bookgen review.

Each test names the report item it protects: format compatibility, the shared
package contract, merge semantics, ingest structure, generation status, share
gates and reproducibility.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))

from bookgen.builder import build_book, build_manifest, gap_report  # noqa: E402
from bookgen.contract import inspect_bytes, inspect_package  # noqa: E402
from bookgen.creator import create_project  # noqa: E402
from bookgen.draft import load_grammar, validate_draft  # noqa: E402
from bookgen.epub import extract_chapters  # noqa: E402
from bookgen.ingest import detect_chapters, prepare, prepare_report  # noqa: E402
from bookgen.packager import (  # noqa: E402
    PackageError, inspect_package as inspect_zip, pack, repair_package, write_zip,
)
from bookgen.project import Project  # noqa: E402
from bookgen.share import ShareBlocked, catalog_errors, share  # noqa: E402
from bookgen.structure import split_ranges  # noqa: E402

REPO = Path(__file__).resolve().parents[5]
FOUR = REPO / "inputs" / "base-texts" / "pg2097-sign-of-the-four.txt"

TEXT = "CHAPTER I. THE PIER\n\nThe harbour was dark. Mira carried a lamp. A man waited at the end.\n"
LICENSES = {
    "source": {"type": "personal-use", "note": "自备文本，仅限个人使用。"},
    "creator": {
        "type": "CC-BY-SA-4.0",
        "name": "Creative Commons Attribution-ShareAlike 4.0",
        "url": "https://creativecommons.org/licenses/by-sa/4.0/",
    },
}


def make_project(root: Path, text: str = TEXT, **overrides) -> Project:
    options = {
        "title_en": "Review Test", "title_zh": "审阅测试", "author": "Tester",
        "creator": "Tester", "level": "B1", "licenses": LICENSES,
        "target_words": 250, "content_date": "2026-11-25",
    }
    options.update(overrides)
    create_project(root, text, **options)
    return Project(root)


def make_package(project: Project) -> Path:
    grammar = load_grammar()
    book = build_book(project, grammar)
    manifest = build_manifest(project, book)
    return Path(pack(project, book, manifest)["package"])


def rewrite_entries(package: Path, out: Path, change) -> Path:
    with zipfile.ZipFile(package) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    change(entries)
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return out


class FormatCompatibilityTest(unittest.TestCase):
    def test_manifest_declares_format_two_floor(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp) / "book")
            package = make_package(project)
            report = inspect_zip(package)
            self.assertTrue(report["ok"], report["errors"])
            self.assertEqual(report["format"]["package"], 2)
            self.assertEqual(report["format"]["book"], 3)
            self.assertGreaterEqual(report["format"]["minAppVersionCode"], 3)


class PackageContractTest(unittest.TestCase):
    def test_lowercase_licence_entry_is_rejected_and_repaired(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = make_package(make_project(Path(tmp) / "book"))
            bad = Path(tmp) / "bad.pagelence"

            def change(entries):
                entries["license-creator.txt"] = entries.pop("LICENSE-CREATOR.txt")
                entries["manifest.json"] = entries["manifest.json"].replace(
                    b"LICENSE-CREATOR.txt", b"license-creator.txt",
                )

            rewrite_entries(package, bad, change)
            report = inspect_zip(bad)
            self.assertFalse(report["ok"])
            self.assertIn("ENTRY_CASE", {item["code"] for item in report["issues"]})
            fixed = Path(tmp) / "fixed.pagelence"
            result = repair_package(bad, fixed)
            self.assertTrue(result["repaired"])
            self.assertTrue(inspect_zip(fixed)["ok"])

    def test_format_one_manifest_is_rejected_without_cascade(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = make_package(make_project(Path(tmp) / "book"))
            bad = Path(tmp) / "v1.pagelence"
            rewrite_entries(package, bad, lambda entries: entries.update(
                {"manifest.json": b'{"schemaVersion": 1}'}
            ))
            report = inspect_zip(bad)
            codes = {item["code"] for item in report["issues"]}
            self.assertIn("MANIFEST_FORMAT", codes)
            self.assertNotIn("BOOK_ID_MISMATCH", codes)

    def test_corrupt_zip_returns_a_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.pagelence"
            bad.write_bytes(b"not a zip")
            report = inspect_zip(bad)
            self.assertFalse(report["ok"])
            self.assertEqual(report["issues"][0]["code"], "ZIP_INVALID")

    def test_blank_author_and_html_translation_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            create_project(
                Path(tmp) / "book", TEXT, title_en="T", author=" ",
                creator="C", level="B1", licenses=LICENSES,
            )
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp) / "book")
            unit = project.units()[0]
            payload, errors, _ = validate_draft(
                unit,
                {"unitId": unit.id, "sentences": [{"i": 1, "zh": "<b>港口</b>"}]},
                load_grammar(),
            )
            self.assertIn("HTML_IN_TEXT", {item["code"] for item in errors})
            self.assertNotIn("sentences", payload)

    def test_grammar_focus_is_normalised_to_localised_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp) / "book")
            unit = project.units()[0]
            payload, errors, _ = validate_draft(
                unit,
                {
                    "unitId": unit.id,
                    "grammar": {
                        "excerpt": "The harbour was dark.",
                        "pointIds": ["cefrj-66"],
                        "focus": "was dark 是过去时的状态描写。",
                    },
                },
                load_grammar(),
            )
            self.assertEqual(errors, [])
            self.assertEqual(payload["grammar"]["focus"],
                             {"zh": "was dark 是过去时的状态描写。"})


class MergeTest(unittest.TestCase):
    def test_partial_draft_keeps_title_and_other_translations(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp) / "book")
            unit = project.units()[0]
            grammar = load_grammar()
            first, _, _ = validate_draft(
                unit,
                {"unitId": unit.id, "title": {"zh": "标题", "en": "Title"},
                 "sentences": [{"i": 1, "zh": "港口很暗。"}]},
                grammar,
            )
            project.save_unit(unit.id, first, mode="merge")
            second, _, _ = validate_draft(
                unit, {"unitId": unit.id, "sentences": [{"i": 2, "zh": "米拉提着灯。"}]}, grammar,
            )
            project.save_unit(unit.id, second, mode="merge")
            payload = project.overlays()[unit.id]
            self.assertEqual(payload["title"], {"zh": "标题", "en": "Title"})
            self.assertEqual(payload["sentences"],
                             {"1": "港口很暗。", "2": "米拉提着灯。"})

    def test_explicit_clear_removes_only_that_sentence(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp) / "book")
            unit = project.units()[0]
            grammar = load_grammar()
            payload, _, _ = validate_draft(
                unit,
                {"unitId": unit.id, "sentences": [
                    {"i": 1, "zh": "第一句"}, {"i": 2, "zh": "第二句"},
                ]},
                grammar,
            )
            project.save_unit(unit.id, payload, mode="merge")
            cleared, errors, _ = validate_draft(
                unit,
                {"unitId": unit.id, "sentences": [{"i": 1, "zh": ""}]},
                grammar, allow_empty_sentences=True,
            )
            self.assertEqual(errors, [])
            project.save_unit(unit.id, cleared, mode="merge")
            self.assertEqual(project.overlays()[unit.id]["sentences"], {"2": "第二句"})

    def test_force_init_does_not_inherit_old_translations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "book"
            project = make_project(root)
            unit = project.units()[0]
            payload, _, _ = validate_draft(
                unit, {"unitId": unit.id, "sentences": [{"i": 1, "zh": "旧译注"}]}, load_grammar(),
            )
            project.save_unit(unit.id, payload, mode="merge")
            create_project(
                root, "CHAPTER I. NEW\n\nA different opening. Another sentence follows.\n",
                title_en="New Book", title_zh="新书", author="Tester", creator="Tester",
                level="B1", licenses=LICENSES, force=True, content_date="2026-11-26",
            )
            rebuilt = Project(root)
            self.assertEqual(rebuilt.overlays(), {})
            self.assertTrue((root / "backup").is_dir())
            self.assertEqual(len(list((root / "backup").iterdir())), 1)


class IngestTest(unittest.TestCase):
    def test_four_sign_has_twelve_chapters_and_no_table_of_contents(self):
        if not FOUR.is_file():
            self.skipTest("base text not available")
        text, report = prepare_report(FOUR.read_text(encoding="utf-8", errors="replace"))
        chapters = detect_chapters(text)
        self.assertEqual(len(chapters), 12)
        self.assertIn("contents-entry", {item["reason"] for item in report["excluded"]})
        self.assertEqual(chapters[0]["title"]["en"], "The Science of Deduction")
        self.assertTrue(chapters[0]["paragraphs"][0].startswith("Sherlock Holmes took his bottle"))

    def test_markdown_headings_become_chapters(self):
        text = "# Chapter One\n\nIt was raining hard. She waited.\n\n# Chapter Two\n\nThe train left at noon.\n"
        chapters = detect_chapters(prepare(text))
        self.assertEqual([chapter["title"]["en"] for chapter in chapters],
                         ["Chapter One", "Chapter Two"])
        self.assertEqual(chapters[0]["paragraphs"], ["It was raining hard. She waited."])

    def test_short_first_paragraph_stays_body(self):
        text = "Chapter I\n\nIt was raining hard. She waited for the bus.\n"
        chapters = detect_chapters(prepare(text))
        self.assertEqual(chapters[0]["paragraphs"],
                         ["It was raining hard. She waited for the bus."])

    def test_epub_with_opf_at_zip_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "root.epub"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("mimetype", "application/epub+zip")
                archive.writestr("META-INF/container.xml", """<?xml version="1.0"?>
<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>
<rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>
</rootfiles></container>""")
                archive.writestr("content.opf", """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Root</dc:title></metadata>
<manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/></manifest>
<spine><itemref idref="c1"/></spine></package>""")
                archive.writestr("c1.xhtml", "<html><body><h1>One</h1><p>The harbour was dark.</p></body></html>")
            chapters, metadata = extract_chapters(path)
            self.assertEqual(chapters[0]["paragraphs"], ["The harbour was dark."])
            self.assertEqual(metadata["readDocuments"], ["c1.xhtml"])


class SplitTest(unittest.TestCase):
    def test_overlong_paragraph_becomes_its_own_unit(self):
        chapter = {"number": 1, "paragraphs": [
            "word " * 100, "word " * 450, "word " * 60,
        ]}
        ranges, flat = split_ranges([chapter], 350)
        words = [item["words"] for item in flat]
        self.assertIn(450, words)
        self.assertNotIn(550, words)
        self.assertTrue(all(item <= 450 for item in words), words)


class SentenceAnchorTest(unittest.TestCase):
    def test_hint_and_quiz_sentences_survive_without_translations(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp) / "book")
            unit = project.units()[0]
            grammar = load_grammar()
            payload, errors, _ = validate_draft(
                unit,
                {
                    "unitId": unit.id,
                    "hints": [{"kind": "word", "target": "harbour", "sentence": 1,
                               "zh": "港口。", "en": "A port."}],
                    "quiz": [{"question": "What was dark?", "options": ["Harbour", "Sky"],
                              "answer": 0, "sentence": 2, "feedback": {"zh": "原文说港口很暗。"}}],
                },
                grammar,
            )
            self.assertEqual(errors, [])
            project.save_unit(unit.id, payload, mode="merge")
            package = make_package(project)
            report = inspect_zip(package)
            self.assertTrue(report["ok"], report["errors"])
            with zipfile.ZipFile(package) as archive:
                book = json.loads(archive.read("book.json"))
            paragraph = book["chapters"][0]["units"][0]["paragraphs"][0]
            self.assertEqual(len(paragraph["sentences"]), 3)


class ShareTest(unittest.TestCase):
    def test_publish_requires_https_and_local_export_is_labelled(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp) / "book", licenses={
                "source": {"type": "public-domain", "publicDomain": ["US"], "url": "https://example.test/src"},
                "creator": LICENSES["creator"],
            })
            local = share(project, Path(tmp) / "local", min_status="readable", local_only=True)
            self.assertEqual(local["mode"], "local")
            self.assertTrue(local["entry"]["url"].endswith(".pagelence"))
            with self.assertRaises(ShareBlocked):
                share(project, Path(tmp) / "bad", min_status="readable", url_base="http://example.test/books")
            published = share(project, Path(tmp) / "pub", min_status="readable",
                              url_base="https://example.test/books")
            self.assertEqual(published["mode"], "publish")
            self.assertTrue(published["entry"]["url"].startswith("https://"))

    def test_catalog_rejects_personal_use_and_missing_creator_name(self):
        base = {
            "id": "x", "title": {"zh": "书", "en": "Book"}, "author": "A", "level": "B1",
            "language": "en", "description": {"zh": "简介", "en": "Description"},
            "sizeBytes": 1, "sha256": "a" * 64, "url": "https://example.test/x.pagelence",
            "sourceType": "public-domain", "publicDomain": ["US"],
            "creatorType": "CC-BY-SA-4.0", "creatorName": "", "creatorUrl": "",
            "minAppVersionCode": 3,
        }
        self.assertEqual(catalog_errors(base), [])
        self.assertTrue(catalog_errors({**base, "sourceType": "personal-use"}))
        self.assertTrue(catalog_errors({**base, "creatorType": "all-rights-reserved"}))


class ReproduciblePackageTest(unittest.TestCase):
    def test_same_content_rebuilds_the_same_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp) / "book")
            grammar = load_grammar()
            book = build_book(project, grammar)
            manifest = build_manifest(project, book)
            first = Path(pack(project, book, manifest)["package"]).read_bytes()
            book = build_book(project, grammar)
            manifest = build_manifest(project, book)
            second = Path(pack(project, book, manifest)["package"]).read_bytes()
            self.assertEqual(first, second)
            provenance = project.load_provenance()
            self.assertTrue(provenance["inputSha256"])
            self.assertTrue(provenance["textSha256"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
