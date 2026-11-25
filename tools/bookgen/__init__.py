"""bookgen: turn a plain English text into a Pagelence `.pagelence` package.

The tool is deliberately dependency-free (Python standard library only) so it
can ship as a folder next to a desktop agent or run inside a chat sandbox.

Layout:
    bookgen            CLI
    project            one book = one directory of plain JSON files
    ingest             text cleanup and chapter detection
    structure          unit ranges and sentence views
    draft              the authoring contract agents fill in
    builder            book.json / manifest.json generation and validation
    packager           deterministic ZIP, `.pagelence`
    worksheet          per-unit prompt material for an LLM

Sentence splitting is never reimplemented here: it is imported from
`tools/lib/content.py`, the single frozen implementation the Kotlin reader
mirrors.
"""

__all__ = ["__version__"]

__version__ = "0.3.3"
