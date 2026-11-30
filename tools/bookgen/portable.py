"""Build a self-contained distribution folder for people without the repo.

The zip carries the tool, its prompts and schemas, the two offline tables the
generator needs (grammar library + core dictionary), the example project, the
licence and attribution files that go with them, and both a POSIX and a Windows
entry point. Tests, caches and any user project under `books/` or `input/` stay
out.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from .paths import ANDROID, data_file, sha256_of

KIT = "bookgen-kit"
MIN_PYTHON = "3.10"
EXCLUDED_DIRS = {"__pycache__", "tests", "books", "input", "dist", ".git", "backup"}
EXCLUDED_FILES = {
    ".gitignore", "AGENTS.md", "README.md", "QUICKSTART.md", "bookgen", "start.command",
    "portable.py",
}
WRAPPER = """#!/usr/bin/env sh
# Run the kit's bookgen from any working directory: ./bookgen doctor
exec python3 "$(dirname "$0")/lib/bookgen/__main__.py" "$@"
"""
WINDOWS_ENTRY = """@echo off
rem Run the kit on Windows: bookgen doctor
python "%~dp0bookgen.py" %*
"""
PYTHON_ENTRY = '''#!/usr/bin/env python3
"""Portable kit entry point: python bookgen.py <command>."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "lib"))

from bookgen.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
'''
RUNTIME = f"""# bookgen 便携套件

需要 Python {MIN_PYTHON} 或更新版本（只用标准库，不需要 pip install）。

- macOS / Linux：`./bookgen doctor`
- Windows：`bookgen.bat doctor`，或 `python bookgen.py doctor`
- 示例工程：`./bookgen init examples/sample-book ...` 见 `examples/README.md`
- 许可与第三方声明：`LICENSE`、`LICENSE-CONTENT`、`NOTICE`、`THIRD_PARTY_NOTICES.md`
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
    entries[f"{KIT}/bookgen.py"] = PYTHON_ENTRY.encode("utf-8")
    entries[f"{KIT}/bookgen.bat"] = WINDOWS_ENTRY.encode("utf-8")
    entries[f"{KIT}/README.md"] = (root / "README.md").read_bytes()
    entries[f"{KIT}/QUICKSTART.md"] = (root / "QUICKSTART.md").read_bytes()
    entries[f"{KIT}/AGENTS.md"] = (root / "AGENTS.md").read_bytes()
    entries[f"{KIT}/RUNTIME.md"] = RUNTIME.encode("utf-8")
    entries[f"{KIT}/input/.gitkeep"] = b""
    entries[f"{KIT}/books/.gitkeep"] = b""

    tools = Path(__file__).resolve().parents[1]
    for name in ("content.py", "taxonomy.py", "root.py", "manifest.py"):
        source = tools / "lib" / name
        if not source.is_file():
            raise ValueError(f"missing library: {name}")
        entries[f"{KIT}/lib/{name}"] = source.read_bytes()

    # Example project and its golden unit, so the first command in the docs has
    # something to run against inside the ZIP itself.
    examples = root / "examples"
    if examples.is_dir():
        for path in sorted(examples.rglob("*")):
            if path.is_file():
                entries[f"{KIT}/examples/{path.relative_to(examples).as_posix()}"] = path.read_bytes()
        sample = examples / "sample-harbour.txt"
        if sample.is_file():
            # The first command in QUICKSTART reads input/sample-harbour.txt;
            # ship it there too so the ZIP is runnable as documented.
            entries[f"{KIT}/input/sample-harbour.txt"] = sample.read_bytes()

    # Licences and attribution for the code, the reference data and ECDICT.
    for name in ("LICENSE", "LICENSE-CONTENT", "NOTICE", "THIRD_PARTY_NOTICES.md"):
        source = ANDROID / name
        if source.is_file():
            entries[f"{KIT}/{name}"] = source.read_bytes()
    for name in ("ecdict-license.txt", "wordnet-license.txt"):
        source = ANDROID / "content" / "third-party" / "dictionaries" / name
        if source.is_file():
            entries[f"{KIT}/content/third-party/dictionaries/{name}"] = source.read_bytes()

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
            executable = name in {
                f"{KIT}/bookgen", f"{KIT}/start.command", f"{KIT}/bookgen.py", f"{KIT}/bookgen.bat",
            }
            info.external_attr = (0o755 if executable else 0o644) << 16
            archive.writestr(info, entries[name])
    data = buffer.getvalue()
    out.write_bytes(data)
    return {
        "ok": True,
        "package": str(out),
        "sizeBytes": len(data),
        "sha256": sha256_of(data),
        "entries": len(entries),
        "minPython": MIN_PYTHON,
        "entrypoints": ["bookgen", "bookgen.py", "bookgen.bat", "start.command"],
        "examples": [name for name in sorted(entries) if name.startswith(f"{KIT}/examples/")],
        "licences": [name for name in sorted(entries)
                     if Path(name).name in {
                         "LICENSE", "LICENSE-CONTENT", "NOTICE", "THIRD_PARTY_NOTICES.md",
                         "ecdict-license.txt", "wordnet-license.txt",
                     }],
    }
