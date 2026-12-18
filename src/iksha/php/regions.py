"""
PHP region scanning for IKSHA.

A .php file is HTML with embedded PHP. Only text inside PHP open/close
tags is PHP code; everything else is output (HTML) and must never be
scanned for PHP constructs. This module finds the PHP regions without
executing anything.

Inside PHP code it understands strings, /* */, // and # comments
(line comments end at a newline OR at ?>), and heredoc/nowdoc bodies,
so a stray quote or ?> inside them is not misread.

Only <?php and <?= open tags are recognised. Short tags (<?) and
<?xml ... ?> are treated as output, matching PHP's default config.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEREDOC_HEADER = re.compile(
    r"<<<[ \t]*(?:'([A-Za-z_][A-Za-z0-9_]*)'"
    r"|\"([A-Za-z_][A-Za-z0-9_]*)\""
    r"|([A-Za-z_][A-Za-z0-9_]*))\r?\n"
)


@dataclass(frozen=True)
class PhpRegion:
    """
    One span of PHP code inside a file.

    All offsets are 0-based character indexes into the source text.

    tag_start  offset of the '<' of the opening tag
    start      first character of PHP code (after '<?php' or '<?=')
    end        offset of the closing '?>' (or end of text if unclosed)
    close_end  offset just after the closing tag, including the single
               newline PHP swallows after '?>'
    closed     whether a closing '?>' was found
    is_echo    whether the region was opened with '<?='
    """

    tag_start: int
    start: int
    end: int
    close_end: int
    closed: bool
    is_echo: bool = False


def scan_php_regions(text: str) -> tuple[PhpRegion, ...]:
    """Return every PHP code region in ``text``, in source order."""

    regions: list[PhpRegion] = []
    length = len(text)
    index = 0

    while index < length:
        opening = text.find("<?", index)

        if opening == -1:
            break

        tag = _open_tag(text, opening)

        if tag is None:
            # e.g. <?xml ... ?> is output, not PHP.
            index = opening + 2
            continue

        start, is_echo = tag
        end, close_end, closed = _scan_php_code(text, start)

        regions.append(
            PhpRegion(
                tag_start=opening,
                start=start,
                end=end,
                close_end=close_end,
                closed=closed,
                is_echo=is_echo,
            )
        )

        if not closed:
            break

        index = close_end

    return tuple(regions)


def skip_non_code(text: str, index: int) -> int | None:
    """
    If a string, comment or heredoc starts at ``index``, return the
    offset just after it. Otherwise return None.

    Line comments stop before '?>' because '?>' ends PHP mode.
    """

    character = text[index]

    if character in ("'", '"'):
        return _skip_quoted(text, index)

    if character == "/" and text.startswith("/*", index):
        close = text.find("*/", index + 2)
        return len(text) if close == -1 else close + 2

    if text.startswith("//", index) or (
        character == "#" and not text.startswith("#[", index)
    ):
        return _skip_line_comment(text, index)

    if character == "<" and text.startswith("<<<", index):
        header = _HEREDOC_HEADER.match(text, index)

        if header is not None:
            label = (
                header.group(1)
                or header.group(2)
                or header.group(3)
            )
            return _skip_heredoc_body(text, header.end(), label)

    return None


def _open_tag(text: str, opening: int) -> tuple[int, bool] | None:
    """Classify the '<?' at ``opening``; return (code_start, is_echo)."""

    after = opening + 2

    if text.startswith("=", after):
        return after + 1, True

    if text[after:after + 3].lower() == "php":
        following = after + 3

        # PHP requires whitespace (or EOF) after '<?php'.
        if following >= len(text) or text[following].isspace():
            return following, False

    return None


def _scan_php_code(text: str, start: int) -> tuple[int, int, bool]:
    """Scan PHP code from ``start``; return (end, close_end, closed)."""

    length = len(text)
    i = start

    while i < length:
        if text[i] == "?" and text.startswith("?>", i):
            return i, _after_close_tag(text, i + 2), True

        skipped = skip_non_code(text, i)

        if skipped is not None:
            i = skipped
            continue

        i += 1

    return length, length, False


def _after_close_tag(text: str, position: int) -> int:
    """PHP swallows exactly one newline directly after '?>'."""

    if text.startswith("\r\n", position):
        return position + 2

    if text.startswith("\n", position):
        return position + 1

    return position


def _skip_quoted(text: str, start: int) -> int:
    """Skip a quoted string; unterminated strings run to end of text."""

    quote = text[start]
    i = start + 1
    length = len(text)

    while i < length:
        character = text[i]

        if character == "\\":
            i += 2
            continue

        if character == quote:
            return i + 1

        i += 1

    return length


def _skip_line_comment(text: str, start: int) -> int:
    """Skip to end of line, stopping early at '?>' (which ends PHP)."""

    i = start
    length = len(text)

    while i < length:
        character = text[i]

        if character in ("\n", "\r"):
            return i

        if character == "?" and text.startswith("?>", i):
            return i

        i += 1

    return length


def _skip_heredoc_body(text: str, position: int, label: str) -> int:
    """Skip a heredoc/nowdoc body; return the offset after its label."""

    closing = re.compile(
        r"^[ \t]*" + re.escape(label) + r"(?![A-Za-z0-9_])",
        re.MULTILINE,
    )

    match = closing.search(text, position)

    if match is None:
        return len(text)

    return match.end()
