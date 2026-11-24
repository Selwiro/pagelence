"""Import path setup: reuse the frozen content pipeline from `tools/lib`."""

from __future__ import annotations

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ANDROID = TOOLS.parent
LIB = TOOLS / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from content import (  # noqa: E402,F401
    BOOK_SCHEMA_VERSION,
    CEFR_LEVELS,
    INDEX_SCHEMA_VERSION,
    META_SCHEMA_VERSION,
    dump,
    read_json,
    sha256_of,
    split_sentences,
    word_count,
)

#: Shared, read-only reference data shipped with the app repository. A portable
#: kit drops the same files under `<kit>/data/`; both are accepted.
DATA_DIRS = (ANDROID / "content", TOOLS / "bookgen" / "data", TOOLS / "data", TOOLS.parent / "data")
GRAMMAR_LIBRARY = "grammar/grammar-library.json"
DICTIONARY = "third-party/dictionaries/ecdict.json"


def data_file(relative: str) -> Path | None:
    for base in DATA_DIRS:
        candidate = base / relative
        if candidate.is_file():
            return candidate
    return None
