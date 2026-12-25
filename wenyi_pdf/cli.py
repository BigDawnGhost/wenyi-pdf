"""Command line."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pypdfium2 as pdfium

from . import layout, typeset


def main() -> None:
    parser = argparse.ArgumentParser(prog="wenyi-pdf", description="Translate PDFs in place.")
    commands = parser.add_subparsers(dest="command", required=True)

    reading = argparse.ArgumentParser(add_help=False)
    reading.add_argument("source", type=Path)
    reading.add_argument("--pages", help="such as 1-3,7")
    reading.add_argument("--layout", choices=layout.ENGINES, default=layout.DEFAULT)
    reading.add_argument(
        "--without", action="append", default=[], metavar="RULE", help="leave out a document rule"
    )

    show = commands.add_parser(
        "inspect", parents=[reading], help="draw and list the structure of the pages"
    )
    show.add_argument("folder", type=Path)

    texts = commands.add_parser(
        "texts", parents=[reading], help="write the texts to translate to a JSON file"
    )
    texts.add_argument("file", type=Path)

    make = commands.add_parser(
        "translate", parents=[reading], help="write a translated copy of the PDF"
    )
    make.add_argument("target", type=Path)
    make.add_argument("--from", dest="source_language", default="en")
    make.add_argument("--to", dest="target_language", default="zh")
    make.add_argument("--genre", default="academic", choices=["academic", "literary"])
    make.add_argument("--typesetter", choices=typeset.ENGINES, default=typeset.DEFAULT)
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
    from .document import read
    from .output.inspect import draw, dump
    from .translate.texts import read_texts, write_texts

    pages = page_numbers(options.pages, options.source)
    try:
        document = read(options.source, pages, layout=options.layout, without=options.without)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    if options.command == "inspect":
        for page in document.layouts:
            draw(options.source, page, options.folder / f"{page.index + 1}.png")
        dump(document.layouts, options.folder / "structure.json")
        print(f"{len(document.layouts)} pages in {options.folder}")
        return
    if options.command == "texts":
        write_texts(options.file, document.paragraphs)
        print(f"{len(document.paragraphs)} texts in {options.file}")
        return
    if options.texts:
        missed = read_texts(options.texts, document.paragraphs)
        if missed:
            print(f"{missed} texts have no translation and stay as they are")
    else:
        _translate(document.paragraphs, options)
    report = document.write(
        options.target, language=options.target_language, typesetter=options.typesetter
    )
    print("\n".join(report.lines()))


def _translate(paragraphs: list, options: argparse.Namespace) -> None:
    import wenyi_core as wy

    from .translate.desktop import desktop_model
    from .translate.pretend import pretend_model
    from .translate.run import translate

    if options.pretend:
        model = pretend_model()
    elif options.desktop:
        model = desktop_model(options.desktop, options.desktop)
    else:
        model = options.model
    engine = wy.Engine(model, options.source_language, options.target_language, genre=options.genre)
    project = options.target.with_suffix(".pretend.wenyi" if options.pretend else ".wenyi")
    translate(engine, project, paragraphs, terms=not options.pretend, progress=_progress)
    print(engine.usage())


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
