"""What a piece of text can be, and what becomes of it."""

from __future__ import annotations

# Roles a reader would name. Only "title" and "body" are prose to Wenyi.
TRANSLATED = {"title", "body", "caption", "footnote", "note", "header", "footer", "cell"}
TRANSLATED |= {"toc", "unknown"}
KEPT = {"page_number", "formula", "code", "reference", "figure_text", "number_cell", "authors"}
ROLES = {
    "text": "body",
    "abstract": "body",
    "aside_text": "body",
    "content": "toc",
    "doc_title": "title",
    "paragraph_title": "title",
    "figure_title": "caption",
    "header": "header",
    "footer": "footer",
    "number": "page_number",
    "footnote": "footnote",
    "vision_footnote": "note",
    "reference": "reference",
    "reference_content": "reference",
    "algorithm": "code",
    "display_formula": "formula",
    "formula_number": "formula",
    "seal": "figure_text",
    "vertical_text": "figure_text",
}
FIGURES = {"image", "chart", "header_image", "footer_image"}
# Text that interrupts a paragraph without ending it.
ASIDE = {"caption", "cell", "number_cell", "figure_text", "footnote", "note", "header", "footer"}
ASIDE |= {"page_number", "formula"}
