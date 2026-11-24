"""Built-in books go through the same packer as user books."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))

from bookgen.builtin import builtin_books, check_builtin, pack_builtin  # noqa: E402


class BuiltinTest(unittest.TestCase):
    def test_both_books_are_discovered(self):
        ids = {item["id"] for item in builtin_books()}
        self.assertEqual(ids, {"alice-1866", "doctor-dolittle-1920"})

    def test_pack_matches_package_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = pack_builtin("alice-1866", tmp)
            self.assertTrue(Path(result["package"]).is_file())
            self.assertLess(result["sizeBytes"], 8 * 1024 * 1024)
            with zipfile.ZipFile(result["package"]) as archive:
                names = set(archive.namelist())
                self.assertEqual(names, {"manifest.json", "book.json", "LICENSE-SOURCE.txt", "LICENSE-CREATOR.txt"})
                manifest = json.loads(archive.read("manifest.json"))
                book = json.loads(archive.read("book.json"))
            self.assertEqual(manifest["schemaVersion"], 2)
            self.assertEqual(book["schemaVersion"], 3)
            self.assertEqual(manifest["bookId"], book["id"])
            self.assertEqual(manifest["wordCount"], 26568)
            self.assertEqual(manifest["licenses"]["source"]["type"], "public-domain")

    def test_check_is_green(self):
        report = check_builtin()
        self.assertTrue(report["ok"])
        self.assertEqual(len(report["books"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
