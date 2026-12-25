"""Command line of the prototype."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pypdfium2 as pdfium


def main() -> None:
    parser = argparse.ArgumentParser(prog="wenyi-pdf", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    show = commands.add_parser("inspect", help="draw and list the structure of the pages")
    show.add_argument("source", type=Path)
    show.add_argument("folder", type=Path)
    show.add_argument("--pages", help="such as 1-3,7")

    texts = commands.add_parser("texts", help="write the texts to translate to a JSON file")
    texts.add_argument("source", type=Path)
    texts.add_argument("file", type=Path)
    texts.add_argument("--pages")

    make = commands.add_parser("translate", help="write a translated copy of the PDF")
    make.add_argument("source", type=Path)
    make.add_argument("target", type=Path)
    make.add_argument("--pages")
    make.add_argument("--from", dest="source_language", default="en")
    make.add_argument("--to", dest="target_language", default="zh")
    make.add_argument("--genre", default="academic", choices=["academic", "literary"])
    group = make.add_mutually_exclusive_group(required=True)
    group.add_argument("--model", help='a model for Wenyi, such as "deepseek"; requests cost money')
    group.add_argument(
        "--desktop",
        metavar="MODEL",
        help="the same with the key saved in Wenyi Desktop, and with thinking off",
    )
    group.add_argument("--texts", type=Path, help="take the translations from a JSON file")
    group.add_argument("--pretend", action="store_true", help="fill in placeholder text, offline")
    options = parser.parse_args()

    # Imported late: --help should not load the models' libraries.
    from .analyze import analyze
    from .build import build
    from .inspect import draw, dump
    from .translate import read_texts, translate, write_texts
    from .units import paragraphs_of

    pages = page_numbers(options.pages, options.source)
    read, layouts = analyze(options.source, pages)
    if options.command == "inspect":
        for layout in layouts:
            draw(options.source, layout, options.folder / f"{layout.index + 1}.png")
        dump(layouts, options.folder / "structure.json")
        print(f"{len(layouts)} pages in {options.folder}")
        return
    paragraphs = paragraphs_of(layouts)
    if options.command == "texts":
        write_texts(options.file, paragraphs)
        print(f"{len(paragraphs)} texts in {options.file}")
        return
    if options.texts:
        missed = read_texts(options.texts, paragraphs)
        if missed:
            print(f"{missed} texts have no translation and stay as they are")
    else:
        import wenyi_core as wy

        from .desktop import desktop_model
        from .pretend import pretend_model

        if options.pretend:
            model = pretend_model()
        elif options.desktop:
            model = desktop_model(options.desktop, options.desktop)
        else:
            model = options.model
        engine = wy.Engine(
            model, options.source_language, options.target_language, genre=options.genre
        )
        project = options.target.with_suffix(".pretend.wenyi" if options.pretend else ".wenyi")
        translate(engine, project, paragraphs, terms=not options.pretend, progress=_progress)
        print(engine.usage())
    report = build(
        options.source, options.target, read, layouts, paragraphs, options.target_language
    )
    print("\n".join(report.lines()))


def _progress(done: int, total: int) -> None:
    print(f"\r{done}/{total} texts", end="\n" if done == total else "", file=sys.stderr)


def page_numbers(text: str | None, source: Path) -> list[int] | None:
    """Read "1-3,7", counted from one, as positions counted from zero."""
    if not text:
        return None
    document = pdfium.PdfDocument(source)
    count = len(document)
    document.close()
    found: set[int] = set()
    for part in text.split(","):
        first, dash, last = part.strip().partition("-")
        start = int(first) if first else 1
        end = int(last) if last else (count if dash else start)
        if not 1 <= start <= end <= count:
            raise SystemExit(f"--pages {part}: the document has pages 1 to {count}")
        found.update(range(start - 1, end))
    return sorted(found)


if __name__ == "__main__":
    main()
