"""Read-only reference data: the core dictionary."""

from __future__ import annotations

import json

from .paths import data_file

#: Function words are not worth a hint and not worth prompt tokens.
STOPWORDS = set("""
a an the and or but if then than that this these those there here
i you he she it we they me him her us them my your his its our their
am is are was were be been being do does did done have has had having
will would shall should can could may might must
of in on at to for from by with without into onto about over under
as so not no nor too very just only also even still yet
what who whom which when where why how
one two three four five six seven eight nine ten
up down out off again further once all any both each few more most other
some such own same s t don now
""".split())


class Dictionary:
    def __init__(self, path=None):
        self.entries: dict[str, dict] = {}
        path = path or data_file("third-party/dictionaries/ecdict.json")
        if path:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.entries = data.get("entries") or {}

    def lookup(self, word: str) -> dict | None:
        entry = self.entries.get(word.lower())
        if not entry:
            return None
        senses = entry.get("senses") or []
        first = senses[0] if senses else []
        return {
            "zh": (first[1] if len(first) > 1 else "").strip(),
            "pos": (first[0] if first else "").strip(),
            "phonetic": (entry.get("phonetic") or "").strip(),
        }

    def known(self, word: str) -> bool:
        return word.lower() in self.entries
