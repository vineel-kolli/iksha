"""
String-literal class-token evidence for IKSHA.

A class name that appears as a whole word inside a PHP or JavaScript
string literal ("card active", 'is-open', '<li class="item">') is weak
evidence that the class is applied somewhere. It is recorded at LOW
confidence and can only make a selector POSSIBLY_USED.

Tokens live in an index (token -> a few sample observations) instead
of the observation list, so a project full of strings does not flood
the pipeline.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator

from iksha.domain.file import File
from iksha.domain.reference import ReferenceKind
from iksha.domain.source_location import SourceLocation
from iksha.domain.states import Confidence
from iksha.parsing.result import Observation
from iksha.php.regions import scan_php_regions, skip_non_code

Locator = Callable[[int], SourceLocation | None]

MAX_SAMPLES_PER_TOKEN = 5
MAX_TOKEN_LENGTH = 80

_CLASS_TOKEN = re.compile(r"-?[_a-zA-Z][\w-]*")
_CLASS_ATTRIBUTE = re.compile(
    r"""\bclass\s*=\s*\\?["']([^"'\\]*)"""
)
_TYPE_ATTRIBUTE = re.compile(
    r"""\btype\s*=\s*["']?([^"'\s>]+)""",
    re.IGNORECASE,
)
_BLANK = re.compile(r"[^\r\n]")


def iter_string_literals(
    text: str,
    language: str,
) -> Iterator[tuple[str, int]]:
    """
    Yield (content, offset) for each complete string literal.

    ``language`` is "php" (only text inside PHP regions is scanned) or
    anything else, treated as JavaScript. Comments are skipped.
    Template literals containing ``${`` and unterminated strings are
    skipped.
    """

    if language == "php":
        for region in scan_php_regions(text):
            yield from _scan(text, region.start, region.end, php=True)
        return

    yield from _scan(text, 0, len(text), php=False)


def _scan(
    text: str,
    start: int,
    end: int,
    *,
    php: bool,
) -> Iterator[tuple[str, int]]:
    index = start

    while index < end:
        char = text[index]

        if char in "'\"`":
            if char == "`" and php:
                index += 1
                continue

            close = index + 1

            while close < end and text[close] != char:
                close += 2 if text[close] == "\\" else 1

            if close >= end:
                # Unterminated: stop trusting the rest of this span.
                return

            content = text[index + 1:close]

            if not (char == "`" and "${" in content):
                yield content, index + 1

            index = close + 1
            continue

        pair = text[index:index + 2]

        if pair == "//" or (php and char == "#"):
            newline = text.find("\n", index, end)
            index = end if newline == -1 else newline + 1
            continue

        if pair == "/*":
            close = text.find("*/", index + 2, end)
            index = end if close == -1 else close + 2
            continue

        if php and text.startswith("<<<", index):
            skipped = skip_non_code(text, index)
            index = skipped if skipped and skipped > index else index + 3
            continue

        index += 1


def _is_executable_script(attributes: str) -> bool:
    """Return whether a <script> block holds JavaScript."""

    match = _TYPE_ATTRIBUTE.search(attributes)

    if match is None:
        return True

    value = match.group(1).lower()

    return (
        value == "module"
        or "javascript" in value
        or "ecmascript" in value
    )


def inline_blocks(
    text: str,
    tag: str,
) -> Iterator[tuple[str, int]]:
    """
    Yield (content, offset) for each inline <script> or <style>.

    <script> blocks whose type is not JavaScript (JSON-LD, templates)
    are skipped.
    """

    pattern = re.compile(
        rf"<{tag}\b([^>]*)>(.*?)</{tag}\s*>",
        re.IGNORECASE | re.DOTALL,
    )

    for match in pattern.finditer(text):
        if (
            tag.lower() == "script"
            and not _is_executable_script(match.group(1))
        ):
            continue

        yield match.group(2), match.start(2)


def mask_outside_blocks(text: str, tag: str) -> str | None:
    """
    Return ``text`` with everything outside <tag> blocks blanked.

    Length and line breaks are preserved, so offsets and line numbers
    in the result match the original. Returns None when the text has
    no such block.
    """

    pieces: list[str] = []
    previous = 0
    found = False

    for content, offset in inline_blocks(text, tag):
        found = True
        pieces.append(_BLANK.sub(" ", text[previous:offset]))
        pieces.append(content)
        previous = offset + len(content)

    if not found:
        return None

    pieces.append(_BLANK.sub(" ", text[previous:]))

    return "".join(pieces)


_TAG_IN_MARKUP = re.compile(r"<([A-Za-z][A-Za-z0-9-]*)")
_ID_ATTRIBUTE = re.compile(
    r"""\bid\s*=\s*\\?["']([^"'\\\s]+)"""
)
_CREATE_ELEMENT = re.compile(
    r"createElement(?:NS)?\s*\(\s*(?:[^,()]+,\s*)?$"
)
_TAG_NAME = re.compile(r"[A-Za-z][A-Za-z0-9-]*")


class StringTokenIndex:
    """
    Class, tag and ID words found inside string literals.

    Strings are weak evidence. A class word ("card active"), a tag in
    markup ("<li>", createElement("li")) or an ID (id="app") can only
    make a selector POSSIBLY_USED, never DEFINITELY_USED.
    """

    def __init__(self) -> None:
        self._by_token: dict[str, list[Observation]] = {}
        self._tags: dict[str, list[Observation]] = {}
        self._ids: dict[str, list[Observation]] = {}
        self._seen: set[tuple[File, str, str]] = set()

    def add_text(
        self,
        source: File,
        text: str,
        language: str,
        locate: Locator | None = None,
        base_offset: int = 0,
    ) -> None:
        """Index every class, tag and ID word in string literals."""

        def record(
            bucket_map: dict[str, list[Observation]],
            kind: ReferenceKind,
            token: str,
            offset: int,
        ) -> None:
            key = (source, kind.value, token)

            if key in self._seen:
                return

            self._seen.add(key)

            bucket = bucket_map.setdefault(token, [])

            if len(bucket) >= MAX_SAMPLES_PER_TOKEN:
                return

            bucket.append(
                Observation(
                    source=source,
                    kind=kind,
                    value=token,
                    location=(
                        locate(base_offset + offset)
                        if locate is not None
                        else None
                    ),
                    confidence=Confidence.LOW,
                )
            )

        for content, offset in iter_string_literals(text, language):
            candidates = content.split()

            for match in _CLASS_ATTRIBUTE.finditer(content):
                candidates.extend(match.group(1).split())

            for token in candidates:
                if (
                    len(token) <= MAX_TOKEN_LENGTH
                    and _CLASS_TOKEN.fullmatch(token)
                ):
                    record(
                        self._by_token,
                        ReferenceKind.CLASS,
                        token,
                        offset,
                    )

            for match in _TAG_IN_MARKUP.finditer(content):
                record(
                    self._tags,
                    ReferenceKind.DOM_SELECTOR,
                    match.group(1).lower(),
                    offset,
                )

            for match in _ID_ATTRIBUTE.finditer(content):
                token = match.group(1)

                if len(token) <= MAX_TOKEN_LENGTH:
                    record(self._ids, ReferenceKind.ID, token, offset)

            if (
                _TAG_NAME.fullmatch(content)
                and _CREATE_ELEMENT.search(
                    text[max(0, offset - 60):offset - 1]
                )
            ):
                record(
                    self._tags,
                    ReferenceKind.DOM_SELECTOR,
                    content.lower(),
                    offset,
                )

    def lookup(self, token: str) -> tuple[Observation, ...]:
        """Return sample LOW-confidence class observations for a token."""

        return tuple(self._by_token.get(token, ()))

    def lookup_tag(self, tag: str) -> tuple[Observation, ...]:
        """Return sample observations of a tag created in a string."""

        return tuple(self._tags.get(tag.lower(), ()))

    def lookup_id(self, token: str) -> tuple[Observation, ...]:
        """Return sample observations of an ID written in a string."""

        return tuple(self._ids.get(token, ()))

    def __len__(self) -> int:
        return len(self._by_token) + len(self._tags) + len(self._ids)