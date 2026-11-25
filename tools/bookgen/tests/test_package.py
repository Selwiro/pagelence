"""Package inspection and repair for the Gutenberg-text-in-book.json case."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))

from bookgen.builder import build_book, build_manifest  # noqa: E402
from bookgen.creator import create_project  # noqa: E402
from bookgen.draft import load_grammar  # noqa: E402
from bookgen.packager import inspect_package, pack, parse_json_entry, repair_package  # noqa: E402
from bookgen.project import Project  # noqa: E402

TEXT = "CHAPTER I. THE PIER\n\nThe harbour was dark. Mira carried a lamp. A man waited at the end.\n"
LICENSES = {
    "source": {"type": "personal-use", "note": "自备文本，仅限个人使用。"},
    "creator": {"type": "CC-BY-SA-4.0", "url": "https://creativecommons.org/licenses/by-sa/4.0/"},
}


def make_package(root: Path) -> Path:
    create_project(
        root, TEXT, title_en="Package Test", title_zh="包测试", author="T", creator="T",
        level="A2", licenses=LICENSES, target_words=250,
    )
    project = Project(root)
    grammar = load_grammar()
    book = build_book(project, grammar)
    manifest = build_manifest(project, book)
    return Path(pack(project, book, manifest)["package"])


class PackageTest(unittest.TestCase):
    def test_valid_package_inspects_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = make_package(Path(tmp) / "book")
            report = inspect_package(package)
            self.assertTrue(report["ok"])
            self.assertEqual(report["json"]["book.json"]["schemaVersion"], 3)

    def test_inspect_reports_appended_gutenberg_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = make_package(Path(tmp) / "book")
            bad = Path(tmp) / "bad.pagelence"
            with zipfile.ZipFile(package) as archive:
                entries = {name: archive.read(name) for name in archive.namelist()}
            entries["book.json"] += b"\n*** START OF THE PROJECT GUTENBERG EBOOK X ***\n\nText.\n"
            with zipfile.ZipFile(bad, "w") as archive:
                for name, data in entries.items():
                    archive.writestr(name, data)
            report = inspect_package(bad)
            self.assertFalse(report["ok"])
            self.assertIn("book.json", " ".join(report["errors"]))

    def test_repair_removes_appended_gutenberg_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = make_package(Path(tmp) / "book")
            bad = Path(tmp) / "bad.pagelence"
            fixed = Path(tmp) / "fixed.pagelence"
            with zipfile.ZipFile(package) as archive:
                entries = {name: archive.read(name) for name in archive.namelist()}
            original = entries["book.json"]
            entries["book.json"] = original + b"\n*** START OF THE PROJECT GUTENBERG EBOOK X ***\n\nText.\n"
            with zipfile.ZipFile(bad, "w") as archive:
                for name, data in entries.items():
                    archive.writestr(name, data)
            result = repair_package(bad, fixed)
            self.assertTrue(result["repaired"])
            with zipfile.ZipFile(fixed) as archive:
                book = json.loads(archive.read("book.json"))
            self.assertEqual(book["id"], "package-test")
            self.assertNotIn(b"***", (fixed.read_bytes()))

    def test_repair_handles_header_and_footer(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = make_package(Path(tmp) / "book")
            bad = Path(tmp) / "bad.pagelence"
            fixed = Path(tmp) / "fixed.pagelence"
            with zipfile.ZipFile(package) as archive:
                entries = {name: archive.read(name) for name in archive.namelist()}
            original = entries["book.json"]
            entries["book.json"] = (
                b"*** START OF THE PROJECT GUTENBERG EBOOK X ***\n\n"
                + original
                + b"\n*** END OF THE PROJECT GUTENBERG EBOOK X ***\n"
            )
            with zipfile.ZipFile(bad, "w") as archive:
                for name, data in entries.items():
                    archive.writestr(name, data)
            result = repair_package(bad, fixed)
            self.assertTrue(result["repaired"])
            with zipfile.ZipFile(fixed) as archive:
                self.assertEqual(json.loads(archive.read("book.json"))["id"], "package-test")

    def test_repair_refuses_unrelated_trailing_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = make_package(Path(tmp) / "book")
            bad = Path(tmp) / "bad.pagelence"
            with zipfile.ZipFile(package) as archive:
                entries = {name: archive.read(name) for name in archive.namelist()}
            entries["book.json"] += b"\nhello"
            with zipfile.ZipFile(bad, "w") as archive:
                for name, data in entries.items():
                    archive.writestr(name, data)
            with self.assertRaises(ValueError):
                repair_package(bad)

    def test_parse_json_entry_context(self):
        with self.assertRaises(ValueError) as context:
            parse_json_entry("book.json", b'{\n  "ok": true\n}\n*** START ***')
        self.assertIn("offset", str(context.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
