"""The authoring contract: validate an agent/WebUI draft and merge it.

A draft is keyed by unit id and addresses sentences by their 1-based position in
the unit, never by text. That keeps the contract stable when a sentence is
re-split (which is itself forbidden) and lets an agent return a subset.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .paths import data_file
from .project import Project, UnitView

HINT_KINDS = {"word", "phrase", "sentence"}
HTML = re.compile(r"<\s*/?\s*[a-zA-Z][^>]*>")


def _has_html(value) -> bool:
    return bool(HTML.search(str(value or "")))


class GrammarLibrary:
    def __init__(self, path: Path | None):
        self.points: dict[str, dict] = {}
        if path and path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            for point in data.get("points") or []:
                if point.get("id"):
                    self.points[point["id"]] = point

    def known(self, point_id: str) -> bool:
        return point_id in self.points

    def candidates(self, text: str, limit: int = 12) -> list[dict]:
        """Cheap feature match, used only to narrow the prompt for the model."""
        lower = text.lower()
        cues = {
            "past": ("was ", "were ", "had ", "did ", "went ", "said "),
            "perfect": ("had ", "have ", "has "),
            "modal": ("could ", "would ", "should ", "must ", "might "),
            "relative": (" who ", " which ", " that "),
            "conditional": ("if ", "would "),
            "passive": (" was ", " were ", " been "),
            "infinitive": (" to "),
            "gerund": ("ing ",),
        }
        scored = []
        for point in self.points.values():
            name = (point.get("name", {}).get("en") or "").lower()
            score = sum(1 for cue, needles in cues.items() if cue in name and any(n in lower for n in needles))
            scored.append((score, point))
        scored.sort(key=lambda item: (-item[0], item[1]["id"]))
        return [
            {
                "id": point["id"],
                "name": point.get("name"),
                "level": point.get("levelEnd") or point.get("levelStart"),
                "form": point.get("form"),
            }
            for _, point in scored[:limit]
        ]


def load_grammar() -> GrammarLibrary:
    return GrammarLibrary(data_file("grammar/grammar-library.json"))


def _error(errors: list[dict], code: str, message: str, unit_id: str, field: str = "") -> None:
    errors.append({"code": code, "message": message, "unitId": unit_id, "field": field})


def _localised(value, errors: list[dict], unit_id: str, field: str, required_en: bool = True) -> dict | None:
    if not isinstance(value, dict):
        _error(errors, "EMPTY_FIELD", f"{field} must be an object with zh and en", unit_id, field)
        return None
    zh = str(value.get("zh") or "").strip()
    en = str(value.get("en") or "").strip()
    if not zh:
        _error(errors, "EMPTY_FIELD", f"{field}.zh is empty", unit_id, field)
    if required_en and not en:
        _error(errors, "EMPTY_FIELD", f"{field}.en is empty", unit_id, field)
    if _has_html(zh) or _has_html(en):
        _error(errors, "HTML_IN_TEXT", f"{field} 不能包含 HTML", unit_id, field)
    result = {"zh": zh}
    if en:
        result["en"] = en
    return result


def _inline_text(value) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return str(value.get("zh") or value.get("en") or "").strip()
    return ""


def _inline_localised(value, errors: list[dict], unit_id: str, field: str,
                      required: bool = True) -> dict | None:
    """`grammar.focus/explain/form` are `{zh, en?}` in the app schema.

    bookgen ≤0.3.3 asked the model for a bare string; both shapes are accepted
    and normalised here, so old drafts keep working and new packages decode.
    """
    if isinstance(value, str):
        text = value.strip()
        if not text:
            if required:
                _error(errors, "EMPTY_FIELD", f"{field} is empty", unit_id, field)
            return None
        if _has_html(text):
            _error(errors, "HTML_IN_TEXT", f"{field} 不能包含 HTML", unit_id, field)
        return {"zh": text}
    if not isinstance(value, dict):
        _error(errors, "BAD_DRAFT",
               f"{field} must be a string or an object with zh/en", unit_id, field)
        return None
    zh = str(value.get("zh") or "").strip()
    en = str(value.get("en") or "").strip()
    if not zh and not en:
        if required:
            _error(errors, "EMPTY_FIELD", f"{field}.zh is empty", unit_id, field)
        return None
    if _has_html(zh) or _has_html(en):
        _error(errors, "HTML_IN_TEXT", f"{field} 不能包含 HTML", unit_id, field)
    pair = {"zh": zh}
    if en:
        pair["en"] = en
    return pair


def _sentence_lookup(unit: UnitView) -> dict[int, object]:
    return {sentence.i: sentence for sentence in unit.sentences}


def validate_draft(unit: UnitView, draft: dict, grammar: GrammarLibrary,
                   allow_empty_sentences: bool = False) -> tuple[dict, list[dict], list[dict]]:
    """Return (normalised payload, errors, warnings). Errors block `apply`.

    `allow_empty_sentences` lets the review editor submit an explicitly cleared
    translation (empty string) without turning it into a validation error. The
    merge step then removes exactly that index; agent drafts keep the stricter
    rule so a model cannot claim a gap is done by returning blanks.
    """
    errors: list[dict] = []
    warnings: list[dict] = []
    payload: dict = {}

    if not isinstance(draft, dict):
        _error(errors, "BAD_DRAFT", "draft must be an object", unit.id)
        return payload, errors, warnings

    unit_id = str(draft.get("unitId") or "")
    if unit_id != unit.id:
        _error(errors, "UNKNOWN_UNIT", f"draft.unitId {unit_id!r} does not match {unit.id}", unit.id, "unitId")
        return payload, errors, warnings

    sentences = _sentence_lookup(unit)

    if "title" in draft:
        title = _localised(draft.get("title"), errors, unit.id, "title")
        if title:
            payload["title"] = title

    if "introduction" in draft:
        intro = _localised(draft.get("introduction"), errors, unit.id, "introduction")
        if intro:
            payload["introduction"] = intro
            if len(intro["zh"]) > 110:
                warnings.append({"code": "INTRO_LONG", "message": "introduction.zh is longer than 110 characters", "unitId": unit.id})
            if len(intro.get("en", "").split()) > 60:
                warnings.append({"code": "INTRO_LONG", "message": "introduction.en is longer than 60 words", "unitId": unit.id})

    translations: dict[str, str] = {}
    raw_sentences = draft.get("sentences")
    if raw_sentences is not None:
        if not isinstance(raw_sentences, list):
            _error(errors, "SENTENCE_COUNT_MISMATCH", "sentences must be a list of {i, zh}", unit.id, "sentences")
        else:
            seen: set[int] = set()
            for item in raw_sentences:
                if not isinstance(item, dict):
                    _error(errors, "SENTENCE_COUNT_MISMATCH", "sentence entry must be an object", unit.id, "sentences")
                    continue
                try:
                    index = int(item.get("i"))
                except (TypeError, ValueError):
                    _error(errors, "SENTENCE_COUNT_MISMATCH", "sentence.i must be an integer", unit.id, "sentences")
                    continue
                if index not in sentences:
                    _error(errors, "SENTENCE_COUNT_MISMATCH", f"sentence.i {index} is out of range 1..{len(sentences)}", unit.id, "sentences")
                    continue
                if index in seen:
                    _error(errors, "SENTENCE_COUNT_MISMATCH", f"sentence.i {index} appears twice", unit.id, "sentences")
                    continue
                seen.add(index)
                zh = str(item.get("zh") or "").strip()
                if _has_html(zh):
                    _error(errors, "HTML_IN_TEXT", f"sentence {index} 的译注不能包含 HTML", unit.id, "sentences")
                    continue
                if not zh:
                    if allow_empty_sentences:
                        translations[str(index)] = ""
                        continue
                    _error(errors, "EMPTY_FIELD", f"sentence {index} has an empty zh", unit.id, "sentences")
                    continue
                translations[str(index)] = zh
    if translations:
        payload["sentences"] = translations

    hints = []
    raw_hints = draft.get("hints")
    if raw_hints is not None:
        if not isinstance(raw_hints, list):
            _error(errors, "BAD_DRAFT", "hints must be a list", unit.id, "hints")
        else:
            seen_targets: set[tuple[str, str]] = set()
            for item in raw_hints:
                if not isinstance(item, dict):
                    _error(errors, "BAD_DRAFT", "hint must be an object", unit.id, "hints")
                    continue
                kind = str(item.get("kind") or "").strip()
                target = str(item.get("target") or "").strip()
                zh = str(item.get("zh") or "").strip()
                en = str(item.get("en") or "").strip()
                if kind not in HINT_KINDS:
                    _error(errors, "BAD_DRAFT", f"hint.kind {kind!r} must be word, phrase or sentence", unit.id, "hints")
                    continue
                if not target or not zh or not en:
                    _error(errors, "EMPTY_FIELD", "hint.target, hint.zh and hint.en are required", unit.id, "hints")
                    continue
                if _has_html(zh) or _has_html(en):
                    _error(errors, "HTML_IN_TEXT", "hint.zh / hint.en 不能包含 HTML", unit.id, "hints")
                    continue
                sentence_index = item.get("sentence")
                if sentence_index is not None:
                    try:
                        sentence_index = int(sentence_index)
                    except (TypeError, ValueError):
                        _error(errors, "BAD_DRAFT", "hint.sentence must be an integer", unit.id, "hints")
                        continue
                    sentence = sentences.get(sentence_index)
                    if sentence is None:
                        _error(errors, "SENTENCE_COUNT_MISMATCH", f"hint.sentence {sentence_index} is out of range", unit.id, "hints")
                        continue
                    if target.lower() not in sentence.text.lower():
                        _error(errors, "TARGET_NOT_IN_TEXT", f"hint target {target!r} is not in sentence {sentence_index}", unit.id, "hints")
                        continue
                    paragraph_id = sentence.paragraph_id
                else:
                    match = next((s for s in unit.sentences if target.lower() in s.text.lower()), None)
                    if match is None:
                        _error(errors, "TARGET_NOT_IN_TEXT", f"hint target {target!r} is not in the unit", unit.id, "hints")
                        continue
                    sentence_index = None
                    paragraph_id = match.paragraph_id
                key = (target.lower(), sentence_index or 0)
                if key in seen_targets:
                    _error(errors, "HINT_DUPLICATE", f"hint {target!r} appears twice in the same sentence scope", unit.id, "hints")
                    continue
                seen_targets.add(key)
                hint = {
                    "kind": kind,
                    "target": target,
                    "zh": zh,
                    "en": en,
                    "paragraphId": paragraph_id,
                }
                if sentence_index is not None:
                    hint["sentence"] = sentence_index
                for field in ("lemma", "ipa", "pos"):
                    value = str(item.get(field) or "").strip()
                    if value:
                        hint[field] = value
                # The app stores `hint.example` as `{en, zh?}`, not a bare string.
                example = item.get("example")
                if isinstance(example, str):
                    example = {"en": example}
                if isinstance(example, dict):
                    en_text = str(example.get("en") or "").strip()
                    zh_text = str(example.get("zh") or "").strip()
                    if en_text or zh_text:
                        hint["example"] = {
                            "en": en_text or zh_text,
                            **({"zh": zh_text} if zh_text else {}),
                        }
                context = item.get("context")
                if isinstance(context, dict) and str(context.get("zh") or "").strip():
                    hint["context"] = {
                        "zh": str(context["zh"]).strip(),
                        **({"en": str(context["en"]).strip()} if str(context.get("en") or "").strip() else {}),
                    }
                hints.append(hint)
    if hints:
        payload["hints"] = hints

    quiz = []
    raw_quiz = draft.get("quiz")
    if raw_quiz is not None:
        if not isinstance(raw_quiz, list):
            _error(errors, "BAD_DRAFT", "quiz must be a list", unit.id, "quiz")
        else:
            for item in raw_quiz:
                if not isinstance(item, dict):
                    _error(errors, "BAD_DRAFT", "quiz item must be an object", unit.id, "quiz")
                    continue
                question = str(item.get("question") or "").strip()
                options = item.get("options")
                feedback = item.get("feedback")
                if not question:
                    _error(errors, "EMPTY_FIELD", "quiz.question is empty", unit.id, "quiz")
                    continue
                if not isinstance(options, list) or len(options) < 2:
                    _error(errors, "QUIZ_OPTIONS", "quiz.options needs at least two entries", unit.id, "quiz")
                    continue
                options = [str(option).strip() for option in options]
                if any(not option for option in options):
                    _error(errors, "EMPTY_FIELD", "quiz option is empty", unit.id, "quiz")
                    continue
                try:
                    answer = int(item.get("answer"))
                except (TypeError, ValueError):
                    _error(errors, "QUIZ_ANSWER_RANGE", "quiz.answer must be an integer", unit.id, "quiz")
                    continue
                if not 0 <= answer < len(options):
                    _error(errors, "QUIZ_ANSWER_RANGE", f"quiz.answer {answer} is outside 0..{len(options) - 1}", unit.id, "quiz")
                    continue
                fb = _localised(feedback, errors, unit.id, "quiz.feedback", required_en=False)
                if not fb or not fb["zh"]:
                    continue
                entry = {"question": question, "options": options, "answer": answer, "feedback": fb}
                if item.get("sentence") is not None:
                    try:
                        index = int(item["sentence"])
                    except (TypeError, ValueError):
                        _error(errors, "SENTENCE_COUNT_MISMATCH", "quiz.sentence must be an integer", unit.id, "quiz")
                        continue
                    if index not in sentences:
                        _error(errors, "SENTENCE_COUNT_MISMATCH", f"quiz.sentence {index} is out of range", unit.id, "quiz")
                        continue
                    entry["sentence"] = index
                quiz.append(entry)
    if quiz:
        payload["quiz"] = quiz

    raw_grammar = draft.get("grammar")
    if raw_grammar is not None:
        if not isinstance(raw_grammar, dict):
            _error(errors, "BAD_DRAFT", "grammar must be an object", unit.id, "grammar")
        else:
            excerpt = str(raw_grammar.get("excerpt") or "").strip()
            focus = _inline_localised(
                raw_grammar.get("focus"), errors, unit.id, "grammar.focus"
            )
            point_ids = raw_grammar.get("pointIds")
            if not excerpt:
                _error(errors, "EMPTY_FIELD", "grammar.excerpt is empty", unit.id, "grammar")
            elif excerpt not in unit.text:
                _error(errors, "GRAMMAR_EXCERPT_MISSING", "grammar.excerpt is not in the unit text", unit.id, "grammar")
            if focus and len(_inline_text(focus)) > 90:
                warnings.append({"code": "FOCUS_LONG", "message": "grammar.focus is longer than the house style (60–90 characters)", "unitId": unit.id})
            explain = _inline_localised(
                raw_grammar.get("explain"), errors, unit.id, "grammar.explain", required=False
            ) if raw_grammar.get("explain") is not None else None
            form = _inline_localised(
                raw_grammar.get("form"), errors, unit.id, "grammar.form", required=False
            ) if raw_grammar.get("form") is not None else None
            if point_ids is not None:
                if not isinstance(point_ids, list) or any(not isinstance(pid, str) for pid in point_ids):
                    _error(errors, "BAD_DRAFT", "grammar.pointIds must be a list of strings", unit.id, "grammar")
                    point_ids = []
                elif len(set(point_ids)) != len(point_ids):
                    _error(errors, "BAD_DRAFT", "grammar.pointIds contains duplicates", unit.id, "grammar")
                else:
                    for pid in point_ids:
                        if not grammar.known(pid):
                            warnings.append({"code": "GRAMMAR_POINT_UNKNOWN", "message": f"unknown grammar point {pid}; explain + form required", "unitId": unit.id})
                    primary = point_ids[0] if point_ids else None
                    if primary and not grammar.known(primary) and not (explain and form):
                        _error(errors, "GRAMMAR_POINT_UNKNOWN", f"grammar point {primary!r} is unknown; add explain and form", unit.id, "grammar")
                    if primary and grammar.known(primary) and (explain or form):
                        warnings.append({"code": "GRAMMAR_LIBRARY_WINS", "message": f"{primary} resolves in the library; book explain/form are ignored", "unitId": unit.id})
                    if not primary and not (explain and form):
                        _error(errors, "GRAMMAR_POINT_UNKNOWN", "grammar needs pointIds or explain + form", unit.id, "grammar")
            else:
                if not (explain and form):
                    _error(errors, "GRAMMAR_POINT_UNKNOWN", "grammar without pointIds needs explain + form", unit.id, "grammar")
                elif len(_inline_text(explain)) > 140 or len(_inline_text(form)) > 40:
                    warnings.append({"code": "GRAMMAR_LONG", "message": "grammar explain/form is longer than the house style", "unitId": unit.id})
            entry = {"excerpt": excerpt}
            if focus:
                entry["focus"] = focus
            if point_ids:
                entry["pointIds"] = list(dict.fromkeys(point_ids))
            for field, value in (("explain", explain), ("form", form)):
                if value:
                    entry[field] = value
            for field in ("topic", "type"):
                value = str(raw_grammar.get(field) or "").strip()
                if value:
                    entry[field] = value
            if entry.get("type") and entry["type"] not in {"new", "review"}:
                _error(errors, "BAD_DRAFT", "grammar.type must be new or review", unit.id, "grammar")
            payload["grammar"] = entry

    return payload, errors, warnings


def unit_gaps(unit: UnitView, payload: dict, grammar: GrammarLibrary) -> list[str]:
    gaps: list[str] = []
    if not (payload.get("title") or {}).get("zh") or not (payload.get("title") or {}).get("en"):
        gaps.append("标题")
    if not (payload.get("introduction") or {}).get("zh") or not (payload.get("introduction") or {}).get("en"):
        gaps.append("导读")
    translations = payload.get("sentences") or {}
    missing = [sentence.i for sentence in unit.sentences if not str(translations.get(str(sentence.i)) or "").strip()]
    if missing:
        gaps.append(f"句译 {len(unit.sentences) - len(missing)}/{len(unit.sentences)}")
    if not payload.get("quiz"):
        gaps.append("测验")
    grammar_entry = payload.get("grammar") or {}
    primary = (grammar_entry.get("pointIds") or [None])[0]
    resolved = bool(primary and grammar.known(primary))
    fallback = bool(_inline_text(grammar_entry.get("explain")) and _inline_text(grammar_entry.get("form")))
    if not _inline_text(grammar_entry.get("focus")) or not (resolved or fallback):
        gaps.append("语法")
    return gaps


def apply_drafts(project: Project, drafts: list[dict], grammar: GrammarLibrary,
                 mode: str = "merge") -> dict:
    errors: list[dict] = []
    warnings: list[dict] = []
    applied: list[str] = []
    units = {unit.id: unit for unit in project.units()}

    for draft in drafts:
        unit_id = str(draft.get("unitId") or "")
        unit = units.get(unit_id)
        if unit is None:
            _error(errors, "UNKNOWN_UNIT", f"unit {unit_id!r} is not in this project", unit_id, "unitId")
            continue
        payload, unit_errors, unit_warnings = validate_draft(unit, draft, grammar)
        errors.extend(unit_errors)
        warnings.extend(unit_warnings)
        if unit_errors:
            continue
        project.save_unit(unit_id, payload, mode=mode)
        applied.append(unit_id)

    return {"applied": applied, "errors": errors, "warnings": warnings}
