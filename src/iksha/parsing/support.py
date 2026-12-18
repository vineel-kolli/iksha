"""
Shared helpers for language parsers.
"""

import re
from dataclasses import dataclass

from iksha.domain.file import File
from iksha.parsing.result import Diagnostic, ParseResult
from iksha.php.regions import scan_php_regions
from iksha.source.document import SourceDocument


def failed_source_result(
    file: File,
    document: SourceDocument,
) -> ParseResult | None:
    """Return a failed parse result when the source could not be loaded."""

    if document.success:
        return None

    result = ParseResult()
    result.diagnostics.append(
        Diagnostic(
            message=(
                document.error
                or "Source document could not be loaded"
            ),
            severity="error",
            source=file,
        )
    )
    return result


def looks_dynamic(value: str) -> bool:
    """Return whether an attribute or literal looks dynamically produced."""

    lowered = value.lower()

    if "<?" in value or "?>" in value:
        return True

    if "${" in value:
        return True

    if "`" in value:
        return True

    if "$" in value:
        return True

    return "<?=" in lowered


@dataclass(frozen=True)
class ClassToken:
    """
    One whitespace-delimited token of a class attribute value.

    text       the raw token, including any dynamic PHP part
    dynamic    whether any part of the token is produced at runtime
    fragments  the static text pieces of a dynamic token, e.g. 'btn-'
               for 'btn-<?= $size ?>' (always empty for static tokens)
    """

    text: str
    dynamic: bool
    fragments: tuple[str, ...] = ()


def split_class_value(value: str) -> tuple[ClassToken, ...]:
    """
    Split a class attribute value into atomic tokens.

    Whitespace separates tokens only outside embedded PHP, so
    '<?= $a ? "x" : "y" ?>' stays one dynamic token, and static
    tokens next to it ('btn' in 'btn <?= $x ?>') stay certain.
    """

    segments: list[tuple[str, bool]] = []
    cursor = 0

    for region in scan_php_regions(value):
        if region.tag_start > cursor:
            segments.append((value[cursor:region.tag_start], False))

        segments.append((value[region.tag_start:region.close_end], True))
        cursor = region.close_end

    if cursor < len(value):
        segments.append((value[cursor:], False))

    tokens: list[ClassToken] = []
    raw: list[str] = []
    fragments: list[str] = []
    dynamic = False

    for segment, is_dynamic in segments:
        if is_dynamic:
            raw.append(segment)
            dynamic = True
            continue

        for piece in re.split(r"(\s+)", segment):
            if not piece:
                continue

            if piece.isspace():
                if raw:
                    tokens.append(_make_token(raw, fragments, dynamic))

                raw, fragments, dynamic = [], [], False
                continue

            raw.append(piece)
            fragments.append(piece)

    if raw:
        tokens.append(_make_token(raw, fragments, dynamic))

    return tuple(tokens)


def _make_token(
    raw: list[str],
    fragments: list[str],
    dynamic: bool,
) -> ClassToken:
    """Build a token, also flagging non-PHP dynamic text like '${x}'."""

    text = "".join(raw)

    if dynamic:
        return ClassToken(text, True, tuple(fragments))

    if looks_dynamic(text):
        return ClassToken(text, True, ())

    return ClassToken(text, False, ())
