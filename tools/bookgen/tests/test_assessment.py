"""Pre-flight assessment: Lexile mapping, copyright rules, file stats."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))

from bookgen.assessment import (  # noqa: E402
    assess_copyright,
    assess_file,
    copyright_status,
    lexile_level,
)
from bookgen.cli import main  # noqa: E402

TEXT = """CHAPTER I. THE PIER

The harbour was still dark when Mira reached the pier. She carried a lamp. A man in a grey coat waited at the end.
"""


class LexileTest(unittest.TestCase):
    def test_bands(self):
        self.assertEqual(lexile_level(150), "A1")
        self.assertEqual(lexile_level(620), "B1")
        self.assertEqual(lexile_level(860), "B2")
        self.assertEqual(lexile_level(1300), "C2")
        self.assertIsNone(lexile_level(None))


class CopyrightTest(unittest.TestCase):
    def test_china_life_plus_fifty(self):
        self.assertEqual(copyright_status("CN", 1900, 1975, 2026)["status"], "public-domain")
        self.assertEqual(copyright_status("CN", 1900, 1976, 2026)["status"], "in-copyright")
        self.assertEqual(copyright_status("CN", None, None, 2026)["status"], "unknown")

    def test_us_publication_cutoff(self):
        self.assertEqual(copyright_status("US", 1930, None, 2026)["status"], "public-domain")
        self.assertEqual(copyright_status("US", 1931, None, 2026)["status"], "in-copyright")

    def test_recommended_licence(self):
        report = assess_copyright(1930, 1950, ["CN", "US"])
        self.assertEqual(report["recommended"]["type"], "public-domain")
        self.assertEqual(report["recommended"]["publicDomain"], ["CN", "US"])
        self.assertTrue(report["needsConfirmation"])

    def test_unknown_requires_confirmation(self):
        report = assess_copyright(None, None, ["CN", "US"])
        self.assertIsNone(report["recommended"]["type"])


class AssessFileTest(unittest.TestCase):
    def test_text_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pier.txt"
            path.write_text(TEXT, encoding="utf-8")
            result = assess_file(
                path, title="The Pier", author="Tester",
                author_death=1950, published=1930, regions=["CN", "US"], lexile=620,
            )
            self.assertEqual(result["title"], "The Pier")
            self.assertEqual(result["stats"]["chapters"], 1)
            self.assertGreater(result["stats"]["words"], 10)
            self.assertEqual(result["level"]["lexileLevel"], "B1")
            self.assertEqual(result["copyright"]["recommended"]["type"], "public-domain")

    def test_all_signals_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pier.txt"
            path.write_text(TEXT * 8, encoding="utf-8")
            result = assess_file(
                path, author_death=1950, published=1930,
                lexile=860, atos=5.1, cefr_label="B1", grade=5,
            )
            names = {signal["name"] for signal in result["level"]["signals"]}
            self.assertTrue({"local", "flesch", "vocabulary", "lexile", "atos", "publisher", "grade"} <= names)
            self.assertEqual(result["level"]["suggested"], "B1")
            self.assertIn("B1", result["level"]["note"])

    def test_info_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pier.txt"
            path.write_text(TEXT, encoding="utf-8")
            code = main([
                "info", "--from", str(path), "--author-death", "1950",
                "--published", "1930", "--region", "CN,US", "--lexile", "620",
            ])
            self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
