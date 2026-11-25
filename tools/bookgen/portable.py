"""Build a self-contained distribution folder for people without the repo.

The zip carries the tool, its prompts and schemas, and the two offline tables
the generator needs (grammar library + core dictionary). It deliberately leaves
out tests, caches and any user project under `books/` or `input/`.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from .paths import data_file, sha256_of

KIT = "bookgen-kit"
EXCLUDED_DIRS = {"__pycache__", "tests", "books", "input", "dist", ".git"}
EXCLUDED_FILES = {".gitignore", "AGENTS.md", "README.md", "QUICKSTART.md", "bookgen", "start.command"}
WRAPPER = """#!/usr/bin/env sh
# Run the kit's bookgen from any working directory: ./bookgen doctor
exec python3 "$(dirname "$0")/lib/bookgen/__main__.py" "$@"
"""


def _package_files(root: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        if any(part in EXCLUDED_DIRS for part in relative.parts):
            continue
        if relative.name in EXCLUDED_FILES or path.suffix == ".pyc":
            continue
        files[f"{KIT}/lib/bookgen/{relative.as_posix()}"] = path.read_bytes()
    return files


def build_portable(out: Path, root: Path | None = None) -> dict:
    root = root or Path(__file__).parent
    entries = _package_files(root)
    entries[f"{KIT}/bookgen"] = WRAPPER.encode("utf-8")
    entries[f"{KIT}/start.command"] = (root / "start.command").read_bytes()
    entries[f"{KIT}/AGENTS.md"] = (root / "AGENTS.md").read_bytes()
    entries[f"{KIT}/README.md"] = (root / "README.md").read_bytes()
    entries[f"{KIT}/QUICKSTART.md"] = (root / "QUICKSTART.md").read_bytes()
    entries[f"{KIT}/input/.gitkeep"] = b""
    entries[f"{KIT}/books/.gitkeep"] = b""

    tools = Path(__file__).resolve().parents[1]
    for name in ("content.py", "taxonomy.py", "root.py", "manifest.py"):
        source = tools / "lib" / name
        if not source.is_file():
            raise ValueError(f"missing library: {name}")
        entries[f"{KIT}/lib/{name}"] = source.read_bytes()

    for relative, target in (
        ("grammar/grammar-library.json", "content/grammar/grammar-library.json"),
        ("third-party/dictionaries/ecdict.json", "content/third-party/dictionaries/ecdict.json"),
        ("third-party/word-levels.json", "content/third-party/word-levels.json"),
        ("third-party/word-frequencies.json", "content/third-party/word-frequencies.json"),
        ("taxonomy.json", "content/taxonomy.json"),
    ):
        source = data_file(relative)
        if source is None:
            raise ValueError(f"missing offline data: {relative}")
        entries[f"{KIT}/{target}"] = source.read_bytes()

    out = Path(out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if name in {f"{KIT}/bookgen", f"{KIT}/start.command"} else 0o644) << 16
            archive.writestr(info, entries[name])
    data = buffer.getvalue()
    out.write_bytes(data)
    return {
        "ok": True,
        "package": str(out),
        "sizeBytes": len(data),
        "sha256": sha256_of(data),
        "entries": len(entries),
    }
