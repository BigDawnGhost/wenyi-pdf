"""An independent PDF layout engine for Wenyi.

The page is never rebuilt. ``read`` remembers which drawing operation printed every glyph,
``structure`` decides what each piece of text is, Wenyi translates the units, and ``write``
removes only the glyphs that were translated before laying the new text over the page.
"""
