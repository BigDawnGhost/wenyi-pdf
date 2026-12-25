"""Translate PDFs in place, as a format for Wenyi.

    import wenyi_pdf

    document = wenyi_pdf.read("paper.pdf")
    # translate document.units with wenyi_core
    document.write("paper.zh.pdf", units)

The page is never rebuilt: only the glyphs that were translated are cut out, and the new text is
laid over the page.
"""

from .document import Document, read

__all__ = ["Document", "read"]
