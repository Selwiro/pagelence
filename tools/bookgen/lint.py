"""Style and consistency report for a book project.

Structural errors belong to `apply`/`validate`; this report is for the things a
machine can only flag: empty translations, house-style length, hints that repeat
the dictionary, quiz answer positions. Nothing here blocks packaging.
"""

from __future__ import annotations

import re

from .draft import GrammarLibrary, load_grammar, unit_gaps
from .paths import word_count
from .project import Project
from .refs import Dictionary

CJK = re.compile(r"[^\u4e00-\u9fff]")
CJK_ALL = re.compile(r"[\u4e00-\u9fff]")


def _cjk_length(text: str) -> int:
    return len(CJK_ALL.findall(text or ""))


def _first_word(text: str) -> str:
    return (text or "").strip().split(" ")[0] if text else ""


def _dictionary_overlap(hint: dict, dictionary: Dictionary | None) -> bool:
    if not dictionary or hint.get("kind") != "word":
        return False
    entry = dictionary.lookup(hint.get("target", ""))
    if not entry:
        return False
    left = "".join(CJK.split(hint.get("zh", "")))
    right = "".join(CJK.split(entry.get("zh", "")))
    if not left or not right:
        return False
    return left[:4] == right[:4] and len(left) <= 14


def lint_project(project: Project, grammar: GrammarLibrary | None = None, dictionary: Dictionary | None = None) -> dict:
    grammar = grammar or load_grammar()
    dictionary = dictionary if dictionary is not None else Dictionary()
    overlays = project.overlays()
    units = project.units()
    issues: list[dict] = []
    counts = {"sentenceMissing": 0, "hintCount": 0, "hintOverlap": 0, "quizCount": 0}

    def add(unit_id: str, code: str, message: str, severity: str = "warn") -> None:
        issues.append({"unitId": unit_id, "code": code, "message": message, "severity": severity})

    for index, unit in enumerate(units):
        payload = overlays.get(unit.id, {})
        first = index == 0

        for gap in unit_gaps(unit, payload, grammar):
            add(unit.id, "UNIT_INCOMPLETE", f"缺 {gap}", "gap")

        translations = payload.get("sentences") or {}
        missing = [sentence.i for sentence in unit.sentences if not str(translations.get(str(sentence.i)) or "").strip()]
        counts["sentenceMissing"] += len(missing)
        if missing:
            add(unit.id, "SENTENCES_MISSING", f"{len(missing)} 句没有句译", "gap")

        introduction = payload.get("introduction") or {}
        zh_length = _cjk_length(introduction.get("zh", ""))
        en_words = word_count(introduction.get("en", ""))
        if introduction:
            low_zh, high_zh = (40, 110) if first else (40, 90)
            low_en, high_en = (25, 60) if first else (25, 50)
            if zh_length and not low_zh <= zh_length <= high_zh:
                add(unit.id, "INTRO_LENGTH", f"导读中文 {zh_length} 字，建议 {low_zh}–{high_zh}")
            if en_words and not low_en <= en_words <= high_en:
                add(unit.id, "INTRO_LENGTH", f"导读英文 {en_words} 词，建议 {low_en}–{high_en}")

        title = payload.get("title") or {}
        if title.get("zh") and _cjk_length(title["zh"]) > 16:
            add(unit.id, "TITLE_LONG", "单元标题中文超过 16 字")
        if title.get("en") and len(title["en"].split()) > 8:
            add(unit.id, "TITLE_LONG", "单元标题英文超过 8 词")

        hints = payload.get("hints") or []
        counts["hintCount"] += len(hints)
        overlapping = [hint for hint in hints if _dictionary_overlap(hint, dictionary)]
        counts["hintOverlap"] += len(overlapping)
        for hint in overlapping:
            add(unit.id, "HINT_DICTIONARY", f"提示 {hint.get('target')!r} 与词典重复，删掉也能查到")

        quiz = payload.get("quiz") or []
        counts["quizCount"] += len(quiz)
        if quiz and len(quiz) < 2 and not first:
            add(unit.id, "QUIZ_FEW", "测验少于 2 题")
        answers = [item.get("answer") for item in quiz]
        if len(answers) >= 2 and len(set(answers)) == 1:
            add(unit.id, "QUIZ_POSITION", "所有测验答案在同一位置")

        grammar_entry = payload.get("grammar") or {}
        focus = grammar_entry.get("focus", "")
        if isinstance(focus, dict):
            focus = focus.get("zh") or focus.get("en") or ""
        if focus and _cjk_length(focus) > 60:
            add(unit.id, "GRAMMAR_FOCUS_LONG", f"语法 focus {_cjk_length(focus)} 字，建议 ≤60")

    complete = sum(1 for unit in units if not unit_gaps(unit, overlays.get(unit.id, {}), grammar))
    return {
        "bookId": project.load_meta().get("id"),
        "units": len(units),
        "completeUnits": complete,
        "counts": counts,
        "issues": issues,
    }
