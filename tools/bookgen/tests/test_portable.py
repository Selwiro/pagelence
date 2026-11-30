"""Portable kit tests: contents, data resolution, and a full readable build."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))

from bookgen.portable import build_portable  # noqa: E402

TEXT = """CHAPTER I. THE PIER

The harbour was dark when Mira reached the pier. She carried a lamp and a notebook. A thin mist covered the water beyond the wall. She wrote down the time and the wind.

A man in a grey coat waited at the end. He asked if the lighthouse was open. Mira said it had been open all night.
"""


class PortableTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.zip_path = Path(cls.tmp.name) / "kit.zip"
        cls.result = build_portable(cls.zip_path)
        cls.extract = Path(cls.tmp.name) / "extract"
        with zipfile.ZipFile(cls.zip_path) as archive:
            archive.extractall(cls.extract)
        cls.kit = cls.extract / "bookgen-kit"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_entries(self):
        with zipfile.ZipFile(self.zip_path) as archive:
            names = set(archive.namelist())
        self.assertIn("bookgen-kit/bookgen", names)
        self.assertIn("bookgen-kit/bookgen.py", names)
        self.assertIn("bookgen-kit/bookgen.bat", names)
        self.assertIn("bookgen-kit/input/sample-harbour.txt", names)
        self.assertIn("bookgen-kit/examples/sample-harbour.txt", names)
        self.assertIn("bookgen-kit/LICENSE", names)
        self.assertIn("bookgen-kit/THIRD_PARTY_NOTICES.md", names)
        self.assertIn("bookgen-kit/content/third-party/dictionaries/ecdict-license.txt", names)
        self.assertIn("bookgen-kit/lib/bookgen/cli.py", names)
        self.assertIn("bookgen-kit/lib/content.py", names)
        self.assertIn("bookgen-kit/content/taxonomy.json", names)
        self.assertIn("bookgen-kit/content/grammar/grammar-library.json", names)
        self.assertIn("bookgen-kit/content/third-party/dictionaries/ecdict.json", names)
        self.assertFalse(any("__pycache__" in name for name in names))
        self.assertFalse(any("/tests/" in name for name in names))
        self.assertFalse(any(name.startswith("bookgen-kit/books/") and not name.endswith(".gitkeep") for name in names))
        self.assertEqual(self.result["entries"], len(names))

    def test_doctor_from_extracted_kit(self):
        result = subprocess.run(
            ["sh", "bookgen", "doctor"],
            cwd=self.kit, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["grammarPoints"], 256)
        self.assertEqual(data["dictionaryEntries"], 38292)

    def test_python_entrypoint_from_extracted_kit(self):
        result = subprocess.run(
            [sys.executable, "bookgen.py", "doctor"],
            cwd=self.kit, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["grammarPoints"], 256)

    def test_sample_from_docs_runs_inside_the_zip(self):
        result = subprocess.run(
            [
                "sh", "bookgen", "init", "books/sample-docs",
                "--from", "input/sample-harbour.txt",
                "--title-en", "The Harbour Light", "--title-zh", "港灯",
                "--author", "T", "--creator", "T", "--level", "A2",
                "--license-type", "personal-use",
                "--license-note", "自备文本，仅限个人使用。",
                "--content-date", "2026-11-25", "--json",
            ],
            cwd=self.kit, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["chapters"], 2)

    def test_readable_book_from_extracted_kit(self):
        (self.kit / "input" / "book.txt").write_text(TEXT, encoding="utf-8")
        init = subprocess.run(
            [
                "sh", "bookgen", "init", "books/demo", "--from", "input/book.txt",
                "--title-en", "Demo Book", "--title-zh", "示例书", "--author", "T",
                "--creator", "T", "--level", "A2", "--license-type", "personal-use",
                "--license-note", "自备文本，仅限个人使用。", "--json",
            ],
            cwd=self.kit, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(init.returncode, 0, init.stderr)
        self.assertEqual(json.loads(init.stdout)["units"], 1)

        done = subprocess.run(
            ["sh", "bookgen", "next", "books/demo", "--mode", "readable", "--json"],
            cwd=self.kit, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual(result["action"], "done")
        self.assertTrue((self.kit / "books" / "demo" / "dist" / "demo-book.pagelence").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
