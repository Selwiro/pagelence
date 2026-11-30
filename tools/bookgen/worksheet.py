"""Per-unit material for a model: prompt, data, schema and current gaps."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .draft import GrammarLibrary, unit_gaps
from .project import Project, UnitView
from .refs import STOPWORDS, Dictionary

WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")

OUTPUT_SCHEMA = {
    "unitId": "chapter-01-u01",
    "title": {"zh": "……", "en": "……"},
    "introduction": {"zh": "……", "en": "……"},
    "sentences": [{"i": 1, "zh": "……"}],
    "hints": [
        {"kind": "word", "target": "bank", "sentence": 2, "zh": "河岸。", "en": "The land along a river."}
    ],
    "quiz": [
        {
            "question": "Why …?",
            "options": ["…", "…", "…"],
            "answer": 0,
            "sentence": 3,
            "feedback": {"zh": "……"},
        }
    ],
    "grammar": {
        "excerpt": "…",
        "pointIds": ["cefrj-…"],
        "focus": {"zh": "……", "en": "……"},
    },
}


def _words(unit: UnitView, dictionary: Dictionary, limit: int = 150) -> list[dict]:
    seen: set[str] = set()
    words = []
    for sentence in unit.sentences:
        for raw in WORD.findall(sentence.text):
            key = raw.lower()
            if key in seen or key in STOPWORDS or len(key) < 3:
                continue
            seen.add(key)
            entry = dictionary.lookup(key) if dictionary else None
            item = {"form": raw, "sentence": sentence.i}
            if entry:
                item["dict"] = (entry["zh"] or "")[:32]
            else:
                item["oov"] = True
            words.append(item)
            if len(words) >= limit:
                return words
    return words


def schema_text() -> dict:
    return OUTPUT_SCHEMA


def make_worksheet(project: Project, unit: UnitView, grammar: GrammarLibrary, dictionary: Dictionary | None) -> dict:
    meta = project.load_meta()
    payload = project.overlays().get(unit.id, {})
    data = {
        "unitId": unit.id,
        "bookId": meta["id"],
        "title": meta["title"],
        "level": meta["level"],
        "targetWords": meta.get("unitTargetWords"),
        "unitWords": unit.words,
        "chapter": unit.chapter_number,
        "sentences": [{"i": sentence.i, "text": sentence.text} for sentence in unit.sentences],
        "words": _words(unit, dictionary),
        "grammarCandidates": grammar.candidates(unit.text, limit=10),
        "existing": payload,
        "gaps": unit_gaps(unit, payload, grammar),
    }
    template = (Path(__file__).parent / "prompts" / "unit.md").read_text(encoding="utf-8")
    prompt = template.replace("{{data}}", json.dumps(data, ensure_ascii=False, indent=1))
    return {
        "action": "generate_unit",
        "unitId": unit.id,
        "chapter": unit.chapter_number,
        "unitWords": unit.words,
        "sentences": len(unit.sentences),
        "gaps": data["gaps"],
        "prompt": prompt,
        "data": data,
        "schema": schema_text(),
    }
