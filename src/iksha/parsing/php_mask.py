"""
PHP masking for HTML parsing.

``html.parser`` knows nothing about PHP. It treats ``<?php ... >`` as a
processing instruction that ends at the FIRST ``>``, so PHP code such as
``$a->b`` or ``echo '<ul><li>x</li></ul>'`` leaks fragments of markup
into the HTML tree, and real elements go missing. This module rewrites
the text so the HTML parser sees only real markup while every offset,
line and column outside tags stays the same.

What each PHP region becomes depends on where it sits:

* in text, comments, ``<script>`` or ``<style>``: blanked to spaces
  (newlines kept), so its string contents are never read as markup;
* inside a quoted attribute value: kept as is, so
  ``class="btn <?= $c ?>"`` is still seen as a dynamic class. If the
  region itself contains the quote character it would end the attribute
  early, so it becomes a same-length ``<?___?>`` placeholder;
* inside a tag but outside any attribute value (WordPress
  ``<body <?php body_class(); ?>>``): replaced by the marker attribute
  ``data-iksha-dynamic`` so the extractor can record that the element
  may carry any class or ID.
"""

from __future__ import annotations

import re

from iksha.php.regions import scan_php_regions

DYNAMIC_ATTRIBUTE = "data-iksha-dynamic"

_TAG_OPEN = re.compile(r"</?([A-Za-z][^\s/>]*)")
_RAW_TAGS = frozenset({"script", "style"})


def mask_php_for_html(text: str) -> str:
    """Return ``text`` with PHP regions made safe for ``html.parser``."""

    if "<?" not in text:
        return text

    regions = {
        region.tag_start: region
        for region in scan_php_regions(text)
    }

    if not regions:
        return text

    out: list[str] = []
    length = len(text)
    index = 0
    state = "text"
    quote = ""
    raw_close: re.Pattern[str] | None = None

    while index < length:
        region = regions.get(index)

        if region is not None:
            segment = text[index : region.close_end]

            if state == "tag" and quote:
                out.append(
                    _placeholder(segment)
                    if quote in segment
                    else segment
                )
            elif state == "tag":
                out.append(_attribute_marker(segment))
            else:
                out.append(_blank(segment))

            index = region.close_end
            continue

        if state == "text":
            index, opener = _text_step(text, index, regions, out)

            if opener == "<!--":
                state = "comment"
            elif opener:
                state = "tag"
                quote = ""
                name = opener.lstrip("</").lower()
                raw_close = (
                    re.compile(rf"</{re.escape(name)}", re.I)
                    if name in _RAW_TAGS and not opener.startswith("</")
                    else None
                )

            continue

        if state == "comment":
            end = text.find("-->", index)
            nxt = text.find("<?", index)

            if nxt != -1 and (end == -1 or nxt < end):
                out.append(text[index:nxt])
                index = nxt

                if index not in regions:
                    out.append("<?")
                    index += 2
                continue

            if end == -1:
                out.append(text[index:])
                index = length
            else:
                out.append(text[index : end + 3])
                index = end + 3
                state = "text"
            continue

        if state == "raw":
            assert raw_close is not None
            nxt = text.find("<", index)

            if nxt == -1:
                out.append(text[index:])
                index = length
                continue

            out.append(text[index:nxt])
            index = nxt

            if index in regions:
                continue

            if raw_close.match(text, index):
                state = "text"
                continue

            out.append("<")
            index += 1
            continue

        # state == "tag"
        char = text[index]
        out.append(char)
        index += 1

        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == ">":
            state = "raw" if raw_close is not None else "text"

    return "".join(out)


def _text_step(
    text: str,
    index: int,
    regions: dict[int, object],
    out: list[str],
) -> tuple[int, str]:
    """
    Consume text up to and including the next markup opener.

    Returns the new index and the opener consumed: ``"<!--"``, a
    ``<tagname`` / ``</tagname`` string, or ``""`` when nothing was
    opened (end of text, a lone ``<``, or a PHP region start that the
    caller must handle).
    """

    nxt = text.find("<", index)

    if nxt == -1:
        out.append(text[index:])
        return len(text), ""

    if nxt > index:
        out.append(text[index:nxt])

    if nxt in regions:
        return nxt, ""

    if text.startswith("<!--", nxt):
        out.append("<!--")
        return nxt + 4, "<!--"

    match = _TAG_OPEN.match(text, nxt)

    if match:
        out.append(match.group(0))
        return match.end(), match.group(0)

    out.append("<")
    return nxt + 1, ""


def _blank(segment: str) -> str:
    return "".join(
        char if char in "\r\n" else " "
        for char in segment
    )


def _placeholder(segment: str) -> str:
    """Same-length stand-in that keeps the dynamic ``<?`` marker."""

    if len(segment) < 4:
        return "_" * len(segment)

    filler = "".join(
        char if char in "\r\n" else "_"
        for char in segment[2:-2]
    )

    return f"<?{filler}?>"


def _attribute_marker(segment: str) -> str:
    """Replace a bare PHP region inside a tag with a marker attribute."""

    newlines = "".join(char for char in segment if char in "\r\n")

    return f' {DYNAMIC_ATTRIBUTE}="<?=?>" {newlines}'