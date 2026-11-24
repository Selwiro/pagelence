"""Lint report and share gates."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))

from bookgen.creator import create_project  # noqa: E402
from bookgen.lint import lint_project  # noqa: E402
from bookgen.project import Project  # noqa: E402
from bookgen.refs import Dictionary  # noqa: E402
from bookgen.share import ShareBlocked, share  # noqa: E402

TEXT = """The harbour was dark. Mira carried a lamp. She wrote down the time. A man waited at the end."""


def licenses(kind: str) -> dict:
    source = {"type": kind}
    if kind == "public-domain":
        source["publicDomain"] = ["US"]
    if kind in {"permission", "personal-use"}:
        source["note"] = "自备文本，仅限个人使用。" if kind == "personal-use" else "授权方：示例；范围：个人阅读"
    return {
        "source": source,
        "creator": {
            "type": "CC-BY-SA-4.0",
            "name": "Creative Commons Attribution-ShareAlike 4.0",
            "url": "https://creativecommons.org/licenses/by-sa/4.0/",
        },
    }


def make_project(root: Path, kind: str = "public-domain", title: str = "Lint Book") -> Project:
    create_project(
        root, TEXT,
        title_en=title, title_zh="测试书", author="T", creator="T",
        level="A2", licenses=licenses(kind), target_words=250,
    )
    return Project(root)


class LintTest(unittest.TestCase):
    def test_flags_style_problems(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp) / "book")
            unit = project.units()[0]
            dictionary = Dictionary()
            sense = dictionary.lookup("harbour")
            hint_zh = (sense or {}).get("zh", "港口")[:6]
            project.save_unit(unit.id, {
                "title": {"zh": "短", "en": "Short"},
                "introduction": {"zh": "太短。", "en": "Too short."},
                "sentences": {str(sentence.i): f"第 {sentence.i} 句。" for sentence in unit.sentences},
                "hints": [{"kind": "word", "target": "harbour", "sentence": 1, "zh": hint_zh, "en": "Harbour.", "paragraphId": unit.paragraphs[0]["id"]}],
                "quiz": [
                    {"question": "Q1?", "options": ["A", "B"], "answer": 0, "feedback": {"zh": "因为 A。"}},
                    {"question": "Q2?", "options": ["A", "B"], "answer": 0, "feedback": {"zh": "因为 A。"}},
                ],
                "grammar": {"excerpt": "The harbour was dark.", "focus": "看这句的主语和表语。"},
            })
            report = lint_project(project)
            codes = {issue["code"] for issue in report["issues"]}
            self.assertIn("INTRO_LENGTH", codes)
            self.assertIn("QUIZ_POSITION", codes)
            self.assertIn("HINT_DICTIONARY", codes)
            self.assertEqual(report["counts"]["hintCount"], 1)
            self.assertEqual(report["counts"]["hintOverlap"], 1)


class ShareTest(unittest.TestCase):
    def test_personal_use_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp) / "book", "personal-use")
            with self.assertRaises(ShareBlocked):
                share(project, Path(tmp) / "out", min_status="readable")

    def test_permission_needs_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp) / "book", "permission")
            with self.assertRaises(ShareBlocked):
                share(project, Path(tmp) / "out", min_status="readable")
            result = share(project, Path(tmp) / "out", allow_permission=True, min_status="readable")
            self.assertTrue(Path(result["catalog"]).is_file())

    def test_public_domain_catalog_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp) / "book", "public-domain")
            result = share(project, Path(tmp) / "out", url_base="https://example.test/books", min_status="readable")
            catalog = json.loads(Path(result["catalog"]).read_text(encoding="utf-8"))
            self.assertEqual(catalog["schemaVersion"], 2)
            entry = catalog["books"][0]
            for field in ("id", "title", "author", "level", "language", "description", "sizeBytes",
                          "sha256", "url", "sourceType", "publicDomain", "creatorType",
                          "creatorUrl", "minAppVersionCode"):
                self.assertIn(field, entry)
            self.assertEqual(entry["sourceType"], "public-domain")
            self.assertEqual(entry["publicDomain"], ["US"])
            self.assertTrue(entry["url"].startswith("https://example.test/books/"))
            self.assertEqual(entry["sha256"], result["entry"]["sha256"])

    def test_original_is_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp) / "book", "original", title="Original Book")
            result = share(project, Path(tmp) / "out", min_status="readable")
            self.assertTrue(Path(result["package"]).is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
