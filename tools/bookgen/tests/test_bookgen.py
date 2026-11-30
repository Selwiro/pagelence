"""bookgen tests: deterministic pieces first, then the agent loop end to end."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))

from bookgen.cli import main  # noqa: E402
from bookgen.ingest import detect_chapters, prepare  # noqa: E402
from bookgen.levels import target_words  # noqa: E402
from bookgen.paths import split_sentences  # noqa: E402
from bookgen.structure import split_ranges  # noqa: E402


def sample_text(chapters: int = 2, paragraphs: int = 4) -> str:
    """Synthetic public-domain-ish prose, long enough to split into units."""
    sentences = [
        "The harbour was quiet in the early morning light.",
        "Mira walked along the pier and checked the ropes one by one.",
        "A thin mist covered the water beyond the breakwater.",
        "She had learned this work from her father many years before.",
        "Every boat that left the bay carried a small brass bell.",
        "The fishermen believed the bell would bring them home again.",
        "When the wind turned, the whole sky seemed to move.",
        "Mira wrote the time in her notebook and went back to the tower.",
        "At noon a stranger asked her about the old lighthouse.",
        "She told him the lamp had burned without a break for forty years.",
        "He listened carefully and wrote something in his own book.",
        "By evening the mist had gone and the stars were very clear.",
    ]
    out = []
    for chapter in range(1, chapters + 1):
        out.append(f"CHAPTER {chapter}. THE HARBOUR")
        out.append("")
        for index in range(paragraphs):
            block = sentences[(index + chapter) % len(sentences):][:4]
            if len(block) < 4:
                block += sentences[: 4 - len(block)]
            out.append(" ".join(block))
            out.append("")
    return "\n".join(out)


def run(args: list[str]) -> tuple[int, dict | None, str]:
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = main(args)
    text = buffer.getvalue()
    try:
        return code, json.loads(text), text
    except json.JSONDecodeError:
        return code, None, text


def init_project(root: Path, text: str, level: str = "B1", license_type: str = "personal-use") -> dict:
    code, data, raw = run([
        "init", str(root), "--from", str(write_text(root, text)),
        "--title-en", "The Harbour Light", "--title-zh", "港灯",
        "--author", "Test Author", "--creator", "Tester",
        "--level", level, "--license-type", license_type,
        "--license-note", "自备文本，仅限个人使用。", "--json",
    ])
    assert code == 0, raw
    assert data and data["ok"], raw
    return data


def write_text(root: Path, text: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "input.txt"
    path.write_text(text, encoding="utf-8")
    return path


def make_draft(sheet: dict) -> dict:
    data = sheet["data"]
    first = data["sentences"][0]["text"]
    target = next(
        (word for word in first.replace(",", " ").replace(".", " ").split() if len(word) > 5),
        "harbour",
    )
    return {
        "unitId": sheet["unitId"],
        "title": {"zh": "港口的清晨", "en": "Morning at the Harbour"},
        "introduction": {
            "zh": "天刚亮，米拉沿着码头检查缆绳。雾里似乎多了一条不该出现的船。她要不要过去看看？",
            "en": "At first light Mira checks the ropes along the pier. A boat that should not be there is hiding in the mist. Will she go and look?",
        },
        "sentences": [{"i": item["i"], "zh": f"第 {item['i']} 句的中文译文。"} for item in data["sentences"]],
        "hints": [
            {"kind": "word", "target": target, "sentence": 1, "zh": "本句里的意思。", "en": "A sense in this sentence."}
        ],
        "quiz": [
            {
                "question": "Where does Mira check the ropes?",
                "options": ["Along the pier.", "Inside the tower.", "On the hill."],
                "answer": 0, "sentence": 1,
                "feedback": {"zh": "第一句说她沿着码头检查缆绳。"},
            },
            {
                "question": "What does the mist cover?",
                "options": ["The tower.", "The water beyond the breakwater.", "The village."],
                "answer": 1, "sentence": 2,
                "feedback": {"zh": "第二句提到防波堤外的水面被薄雾覆盖。"},
            },
        ],
        "grammar": {
            "excerpt": first,
            "pointIds": [data["grammarCandidates"][0]["id"]],
            "focus": "看这句的主语和动作顺序。",
        },
    }


class SplitterTest(unittest.TestCase):
    def test_frozen_rule(self):
        self.assertEqual(
            split_sentences("Mr. Smith went home. He was tired!"),
            ["Mr.", "Smith went home.", "He was tired!"],
        )
        self.assertEqual(
            split_sentences("J. K. Rowling wrote it. Really?"),
            ["J. K. Rowling wrote it.", "Really?"],
        )


class IngestTest(unittest.TestCase):
    def test_chapters_and_paragraphs(self):
        raw = "*** START OF THE PROJECT GUTENBERG EBOOK TEST ***\n\n" + sample_text()
        chapters = detect_chapters(prepare(raw))
        self.assertEqual([chapter["number"] for chapter in chapters], [1, 2])
        self.assertEqual(chapters[0]["title"]["en"], "THE HARBOUR")
        self.assertTrue(all(chapter["paragraphs"] for chapter in chapters))

    def test_no_heading_falls_back_to_one_chapter(self):
        chapters = detect_chapters("Just one paragraph. And another sentence here.")
        self.assertEqual(len(chapters), 1)
        self.assertTrue(chapters[0]["unnumbered"])

    def test_page_numbers_are_dropped(self):
        raw = "A first paragraph with enough words to keep.\n\n42\n\nA second paragraph follows here."
        chapters = detect_chapters(raw)
        joined = " ".join(chapters[0]["paragraphs"])
        self.assertNotIn("42", joined)

    def test_empty_text_is_rejected(self):
        with self.assertRaises(ValueError):
            detect_chapters("   ")


class LevelTest(unittest.TestCase):
    def test_targets_increase(self):
        values = [target_words(level) for level in ("A1", "A2", "B1", "B2", "C1", "C2")]
        self.assertEqual(values, sorted(values))
        self.assertEqual(len(set(values)), len(values))

    def test_higher_level_means_fewer_units(self):
        chapters = detect_chapters(sample_text(chapters=2, paragraphs=6))
        a1, _ = split_ranges(chapters, target_words("A1"))
        c2, _ = split_ranges(chapters, target_words("C2"))
        a1_units = sum(len(bounds) for bounds in a1.values())
        c2_units = sum(len(bounds) for bounds in c2.values())
        self.assertGreater(a1_units, c2_units)


class ProjectTest(unittest.TestCase):
    def test_personal_use_requires_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            text_path = write_text(root, sample_text())
            code, data, _raw = run([
                "init", str(root / "book"), "--from", str(text_path),
                "--title-en", "X", "--level", "A2", "--license-type", "personal-use",
            ])
            self.assertEqual(code, 1)
            self.assertIn("许可说明", data["error"])

    def test_init_has_category_and_ranges(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "book"
            init_project(root, sample_text())
            meta = json.loads((root / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["category"]["id"], "other")
            self.assertTrue(meta["unitRanges"])
            self.assertEqual(meta["licenses"]["source"]["type"], "personal-use")


class LoopTest(unittest.TestCase):
    def _run_to_done(self, root: Path) -> dict:
        for _ in range(6):
            code, result, raw = run(["next", str(root), "--no-dictionary"])
            self.assertEqual(code, 0, raw)
            assert result
            if result["action"] == "done":
                return result
            self.assertEqual(result["action"], "generate_unit", raw)
            draft = make_draft(result)
            (root / "drafts" / f"{result['unitId']}.json").write_text(
                json.dumps(draft, ensure_ascii=False), encoding="utf-8"
            )
            code, applied, raw = run(["apply", str(root)])
            self.assertEqual(code, 0, raw)
            self.assertTrue(applied["ok"], raw)
        self.fail("loop did not finish")

    def test_end_to_end_pack(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "book"
            init_project(root, sample_text())
            result = self._run_to_done(root)
            package = Path(result["package"])
            self.assertTrue(package.is_file())
            self.assertEqual(result["contentStatus"], "complete")

            with zipfile.ZipFile(package) as archive:
                names = set(archive.namelist())
                self.assertEqual(
                    names,
                    {"manifest.json", "book.json", "LICENSE-SOURCE.txt", "LICENSE-CREATOR.txt"},
                )
                manifest = json.loads(archive.read("manifest.json"))
                book = json.loads(archive.read("book.json"))
                self.assertEqual(manifest["schemaVersion"], 2)
                self.assertEqual(book["schemaVersion"], 3)
                self.assertEqual(manifest["licenses"]["source"]["type"], "personal-use")
                self.assertIn("仅限", archive.read("LICENSE-SOURCE.txt").decode("utf-8"))

            for chapter in book["chapters"]:
                for unit in chapter["units"]:
                    for paragraph in unit["paragraphs"]:
                        self.assertEqual(
                            [sentence["text"] for sentence in paragraph["sentences"]],
                            split_sentences(paragraph["text"]),
                        )

            first = run(["pack", str(root), "--min-status", "complete"])[1]
            second = run(["pack", str(root), "--min-status", "complete"])[1]
            self.assertEqual(first["sha256"], second["sha256"])

    def test_readable_content_mode_is_stored_and_auto_packs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "book"
            text_path = write_text(Path(tmp), sample_text())
            code, data, raw = run([
                "init", str(root), "--from", str(text_path),
                "--title-en", "Readable Book", "--title-zh", "可读版",
                "--author", "T", "--creator", "T", "--level", "A2",
                "--license-type", "personal-use", "--license-note", "自备文本，仅限个人使用。",
                "--content-mode", "readable", "--json",
            ])
            self.assertEqual(code, 0, raw)
            meta = json.loads((root / "meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["contentMode"], "readable")
            code, result, raw = run(["next", str(root), "--no-dictionary"])
            self.assertEqual(code, 0, raw)
            self.assertEqual(result["action"], "done")
            self.assertEqual(result["contentStatus"], "skeleton")

    def test_readable_mode_packs_without_learning_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "book"
            init_project(root, sample_text())
            code, result, raw = run(["next", str(root), "--mode", "readable", "--no-dictionary"])
            self.assertEqual(code, 0, raw)
            assert result
            self.assertEqual(result["action"], "done")
            self.assertEqual(result["contentStatus"], "skeleton")
            self.assertTrue(Path(result["package"]).is_file())

    def test_bad_draft_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "book"
            init_project(root, sample_text())
            code, sheet, raw = run(["next", str(root), "--no-dictionary"])
            self.assertEqual(code, 0, raw)
            draft = make_draft(sheet)
            draft["sentences"] = [{"i": 999, "zh": "越界"}]
            draft["hints"] = [{"kind": "word", "target": "notinthetext", "zh": "无", "en": "none"}]
            draft["quiz"][0]["answer"] = 9
            draft["grammar"]["pointIds"] = ["cefrj-nope"]
            draft["grammar"]["focus"] = ""
            (root / "drafts" / "bad.json").write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
            code, applied, raw = run(["apply", str(root)])
            self.assertEqual(code, 1)
            assert applied
            codes = {error["code"] for error in applied["errors"]}
            self.assertIn("SENTENCE_COUNT_MISMATCH", codes)
            self.assertIn("TARGET_NOT_IN_TEXT", codes)
            self.assertIn("QUIZ_ANSWER_RANGE", codes)
            self.assertIn("GRAMMAR_POINT_UNKNOWN", codes)
            self.assertIn("EMPTY_FIELD", codes)

    def test_source_tamper_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "book"
            init_project(root, sample_text())
            chapters = json.loads((root / "source" / "chapters.json").read_text(encoding="utf-8"))
            chapters[0]["paragraphs"][0] = "Changed after init."
            (root / "source" / "chapters.json").write_text(
                json.dumps(chapters, ensure_ascii=False), encoding="utf-8"
            )
            code, result, raw = run(["next", str(root), "--no-dictionary"])
            self.assertEqual(code, 1)
            assert result
            self.assertIn("changed", result["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
