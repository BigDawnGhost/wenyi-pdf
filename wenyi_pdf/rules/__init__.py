"""The rules that turn glyphs and regions into text to translate, one subject to a file.

For one page, ``page.structure_page`` applies them in this order:

==============  ============================================================================
``fonts``       bold, italic or mathematical, by the name of the font (used while reading)
``marks``       which words belong to a formula, a link or an underline
``assign``      which region a word belongs to, and what lies outside every region
``contents``    entries of a table of contents, without their dots and page numbers
``terms``       a term and its definition, side by side
``wraps``       small pictures with letters on them, around which the text runs
``legends``     the entries of a legend, each behind its drawing
``paragraphs``  where a paragraph ends
``lists``       the bullet or number in front
``formulas``    where a formula in running text begins and ends
``tables``      the cells of a table
``data``        numbers and codes nobody translates
==============  ============================================================================

``document.DOCUMENT_RULES`` then corrects the pages with what only the whole document shows, and
``units`` writes the paragraphs as rich text for Wenyi. ``roles`` lists what text can be.
"""

from .authors import names_of
from .document import DOCUMENT_RULES, RULES, RuleFailed, check_names, correct
from .page import structure_page
from .units import paragraphs_of

__all__ = [
    "DOCUMENT_RULES",
    "RULES",
    "RuleFailed",
    "check_names",
    "correct",
    "names_of",
    "paragraphs_of",
    "structure_page",
]
