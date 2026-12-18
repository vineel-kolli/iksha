"""
JavaScript parser for IKSHA.

Extracts static import paths and DOM class/ID/selector evidence.

Every call argument or assigned value is tokenized and classified:

    one plain string literal      -> CERTAIN (class strings are split
                                     on whitespace into atomic names)
    cond ? "a" : "b"              -> both strings, LOW
    anything else (identifiers, concatenation, calls, interpolation)
                                  -> one UNKNOWN observation with an
                                     empty value, plus LOW observations
                                     for static class-name fragments

Dynamic evidence is recorded, never discarded.
"""

from iksha.domain.file import File
from iksha.domain.reference import Confidence, ReferenceKind
from iksha.parsing.result import Observation, ParseResult
from iksha.parsing.support import failed_source_result
from iksha.source.document import SourceDocument

_SELECTOR_METHODS = {
    "queryselector",
    "queryselectorall",
    "matches",
    "closest",
    # jQuery
    "$",
    "jquery",
    "find",
    "children",
    "siblings",
    "parent",
    "parents",
    "filter",
    "not",
    "is",
    "has",
    "next",
    "prev",
}

_JQUERY_CLASS_METHODS = {
    "addclass",
    "removeclass",
    "toggleclass",
    "hasclass",
}

_ID_METHODS = {
    "getelementbyid",
}

_CLASS_METHODS = {
    "getelementsbyclassname",
}

_CLASSLIST_METHODS = {
    "add",
    "remove",
    "toggle",
    "contains",
    "replace",
}

# Token types: S string, I identifier/number, N bracketed group,
# O single operator character.
_OPERAND_TYPES = frozenset({"S", "I", "N"})
_CONTINUATION_OPERATORS = frozenset("+?:.&|")

# (type, value, interpolated)
_Token = tuple[str, str, bool]


class JavascriptParser:
    """Extract JavaScript dependency and usage observations."""

    def parse(
        self,
        file: File,
        document: SourceDocument,
    ) -> ParseResult:
        """Parse one JavaScript source document."""

        failed = failed_source_result(file, document)

        if failed is not None:
            return failed

        result = ParseResult()
        text = document.text
        i = 0
        length = len(text)
        previous = ""

        while i < length:
            character = text[i]

            if character in ("'", '"', "`"):
                i = _skip_string(text, i)
                continue

            if text.startswith("//", i):
                i = _skip_line_comment(text, i)
                continue

            if text.startswith("/*", i):
                i = _skip_block_comment(text, i)
                continue

            if _is_identifier_start(character):
                start = i

                while i < length and _is_identifier_part(text[i]):
                    i += 1

                word = text[start:i]
                lowered = word.lower()

                if lowered == "import":
                    _parse_import(
                        document=document,
                        file=file,
                        text=text,
                        start=start,
                        index=i,
                        result=result,
                    )
                elif (
                    previous.lower() == "classlist"
                    and lowered in _CLASSLIST_METHODS
                ):
                    _parse_call_arguments(
                        document=document,
                        file=file,
                        text=text,
                        index=i,
                        location_offset=start,
                        kind=ReferenceKind.CLASS,
                        result=result,
                        # toggle(name, force): only the first argument
                        # is a class name.
                        max_args=1 if lowered == "toggle" else None,
                    )
                elif lowered == "setattribute":
                    _parse_set_attribute(
                        document=document,
                        file=file,
                        text=text,
                        index=i,
                        location_offset=start,
                        result=result,
                    )
                elif lowered in _SELECTOR_METHODS:
                    _parse_call_arguments(
                        document=document,
                        file=file,
                        text=text,
                        index=i,
                        location_offset=start,
                        kind=ReferenceKind.DOM_SELECTOR,
                        result=result,
                        max_args=1,
                    )
                elif lowered in _ID_METHODS:
                    _parse_call_arguments(
                        document=document,
                        file=file,
                        text=text,
                        index=i,
                        location_offset=start,
                        kind=ReferenceKind.ID,
                        result=result,
                        max_args=1,
                    )
                elif lowered in _CLASS_METHODS:
                    _parse_call_arguments(
                        document=document,
                        file=file,
                        text=text,
                        index=i,
                        location_offset=start,
                        kind=ReferenceKind.CLASS,
                        result=result,
                        max_args=1,
                    )
                elif lowered in _JQUERY_CLASS_METHODS:
                    _parse_call_arguments(
                        document=document,
                        file=file,
                        text=text,
                        index=i,
                        location_offset=start,
                        kind=ReferenceKind.CLASS,
                        result=result,
                        max_args=1,
                    )
                elif lowered == "classname":
                    _parse_assignment(
                        document=document,
                        file=file,
                        text=text,
                        index=i,
                        location_offset=start,
                        kind=ReferenceKind.CLASS,
                        result=result,
                    )
                elif (
                    lowered == "id"
                    and start > 0
                    and text[start - 1] == "."
                ):
                    _parse_assignment(
                        document=document,
                        file=file,
                        text=text,
                        index=i,
                        location_offset=start,
                        kind=ReferenceKind.ID,
                        result=result,
                    )
                previous = word
                continue

            i += 1

        return result


def _parse_import(
    document: SourceDocument,
    file: File,
    text: str,
    start: int,
    index: int,
    result: ParseResult,
) -> None:
    """Extract an import path from import or import() syntax."""

    i = index
    length = len(text)

    while i < length and text[i].isspace():
        i += 1

    if i < length and text[i] == "(":
        _parse_call_arguments(
            document=document,
            file=file,
            text=text,
            index=i,
            location_offset=start,
            kind=ReferenceKind.IMPORT,
            result=result,
            max_args=1,
        )
        return

    while i < length and text[i] not in (";", "\n"):
        if text[i] in ("'", '"', "`"):
            value, _, interpolated = _read_string(text, i)
            confidence = (
                Confidence.UNKNOWN
                if interpolated
                else Confidence.CERTAIN
            )
            result.observations.append(
                Observation(
                    source=file,
                    kind=ReferenceKind.IMPORT,
                    value=value,
                    location=document.location_at(start),
                    confidence=confidence,
                )
            )
            return

        i += 1


def _parse_call_arguments(
    document: SourceDocument,
    file: File,
    text: str,
    index: int,
    location_offset: int,
    kind: ReferenceKind,
    result: ParseResult,
    max_args: int | None = None,
) -> None:
    """Classify each argument of a call, up to ``max_args``."""

    i = index
    length = len(text)

    while i < length and text[i].isspace():
        i += 1

    if i >= length or text[i] != "(":
        return

    position = i + 1
    count = 0

    while True:
        tokens, position, terminator = _scan_expression(
            text,
            position,
            call_mode=True,
        )

        if tokens:
            if max_args is None or count < max_args:
                _emit_argument(
                    document,
                    file,
                    location_offset,
                    tokens,
                    kind,
                    result,
                )

            count += 1

        if terminator != ",":
            break

        position += 1


def _parse_set_attribute(
    document: SourceDocument,
    file: File,
    text: str,
    index: int,
    location_offset: int,
    result: ParseResult,
) -> None:
    """Extract class or id values from setAttribute calls."""

    i = index
    length = len(text)

    while i < length and text[i].isspace():
        i += 1

    if i >= length or text[i] != "(":
        return

    name_tokens, position, terminator = _scan_expression(
        text,
        i + 1,
        call_mode=True,
    )

    if not name_tokens:
        return

    first = name_tokens[0]

    if len(name_tokens) == 1 and first[0] == "S" and not first[2]:
        attribute = first[1].strip().lower()
    else:
        result.observations.append(
            Observation(
                source=file,
                kind=ReferenceKind.UNKNOWN,
                value="",
                location=document.location_at(location_offset),
                confidence=Confidence.UNKNOWN,
            )
        )
        return

    if attribute == "class":
        kind = ReferenceKind.CLASS
    elif attribute == "id":
        kind = ReferenceKind.ID
    else:
        return

    value_tokens: list[_Token] = []

    if terminator == ",":
        value_tokens, _, _ = _scan_expression(
            text,
            position + 1,
            call_mode=True,
        )

    if not value_tokens:
        result.observations.append(
            Observation(
                source=file,
                kind=kind,
                value="",
                location=document.location_at(location_offset),
                confidence=Confidence.UNKNOWN,
            )
        )
        return

    _emit_argument(
        document,
        file,
        location_offset,
        value_tokens,
        kind,
        result,
    )


def _parse_assignment(
    document: SourceDocument,
    file: File,
    text: str,
    index: int,
    location_offset: int,
    kind: ReferenceKind,
    result: ParseResult,
) -> None:
    """Classify the value assigned to className (= or +=)."""

    i = index
    length = len(text)

    while i < length and text[i].isspace():
        i += 1

    if i >= length:
        return

    if text.startswith("+=", i):
        i += 2
    elif (
        text[i] == "="
        and not text.startswith("==", i)
        and not text.startswith("=>", i)
    ):
        i += 1
    else:
        # Comparison (== / ===), property read, object key, etc.
        return

    tokens, _, _ = _scan_expression(text, i, call_mode=False)

    _emit_argument(
        document,
        file,
        location_offset,
        tokens,
        kind,
        result,
    )


def _emit_argument(
    document: SourceDocument,
    file: File,
    offset: int,
    tokens: list[_Token],
    kind: ReferenceKind,
    result: ParseResult,
) -> None:
    """Emit observations for one classified argument or value."""

    if not tokens:
        return

    location = document.location_at(offset)
    shape, strings = _classify_tokens(tokens)

    if shape == "literal":
        for value in _values_for(kind, strings[0][1]):
            result.observations.append(
                Observation(
                    source=file,
                    kind=kind,
                    value=value,
                    location=location,
                    confidence=Confidence.CERTAIN,
                )
            )
        return

    if shape == "ternary":
        for token in strings:
            for value in _values_for(kind, token[1]):
                result.observations.append(
                    Observation(
                        source=file,
                        kind=kind,
                        value=value,
                        location=location,
                        confidence=Confidence.LOW,
                    )
                )
        return

    result.observations.append(
        Observation(
            source=file,
            kind=kind,
            value="",
            location=location,
            confidence=Confidence.UNKNOWN,
        )
    )

    if kind is ReferenceKind.CLASS:
        for token in tokens:
            if token[0] != "S":
                continue

            for value in token[1].split():
                result.observations.append(
                    Observation(
                        source=file,
                        kind=kind,
                        value=value,
                        location=location,
                        confidence=Confidence.LOW,
                    )
                )


def _classify_tokens(
    tokens: list[_Token],
) -> tuple[str, list[_Token]]:
    """
    Return (shape, strings) where shape is literal, ternary or dynamic.

    literal  exactly one non-interpolated string
    ternary  '<anything> ? "a" : "b"' with two plain strings
    dynamic  everything else
    """

    if len(tokens) == 1 and tokens[0][0] == "S":
        if tokens[0][2]:
            return "dynamic", []

        return "literal", [tokens[0]]

    for index, token in enumerate(tokens):
        if token[0] == "O" and token[1] == "?":
            rest = tokens[index + 1:]

            if (
                len(rest) == 3
                and rest[0][0] == "S"
                and not rest[0][2]
                and rest[1][0] == "O"
                and rest[1][1] == ":"
                and rest[2][0] == "S"
                and not rest[2][2]
            ):
                return "ternary", [rest[0], rest[2]]

            break

    return "dynamic", []


def _values_for(kind: ReferenceKind, value: str) -> list[str]:
    """Split class strings into atomic names; keep others whole."""

    if kind is ReferenceKind.CLASS:
        return value.split()

    return [value] if value else []


def _scan_expression(
    text: str,
    start: int,
    *,
    call_mode: bool,
) -> tuple[list[_Token], int, str]:
    """
    Tokenize one expression.

    Returns (tokens, end_index, terminator). Bracketed groups collapse
    into a single N token, so strings inside nested calls are never
    mistaken for direct arguments.

    call_mode=True stops at a top-level ',' or ')'. call_mode=False
    (assignment values) also stops at ';', at a newline that completes
    the expression, and where two operands meet (e.g. JSX attributes).
    """

    tokens: list[_Token] = []
    i = start
    length = len(text)

    while i < length:
        character = text[i]

        if character in ("'", '"', "`"):
            if (
                not call_mode
                and tokens
                and tokens[-1][0] in _OPERAND_TYPES
            ):
                break

            value, i, interpolated = _read_string(text, i)
            tokens.append(("S", value, interpolated))
            continue

        if text.startswith("//", i):
            i = _skip_line_comment(text, i)
            continue

        if text.startswith("/*", i):
            i = _skip_block_comment(text, i)
            continue

        if character.isspace():
            if (
                not call_mode
                and character == "\n"
                and tokens
                and tokens[-1][0] in _OPERAND_TYPES
                and not _next_line_continues(text, i)
            ):
                break

            i += 1
            continue

        if _is_identifier_start(character) or character.isdigit():
            if (
                not call_mode
                and tokens
                and tokens[-1][0] in _OPERAND_TYPES
            ):
                break

            word_end = i

            while word_end < length and _is_identifier_part(
                text[word_end]
            ):
                word_end += 1

            tokens.append(("I", text[i:word_end], False))
            i = word_end
            continue

        if character in "([{":
            i = _skip_group(text, i)
            tokens.append(("N", "", False))
            continue

        if character in ");,]}":
            break

        if (
            not call_mode
            and tokens
            and tokens[-1][0] in _OPERAND_TYPES
            and character not in _CONTINUATION_OPERATORS
        ):
            break

        tokens.append(("O", character, False))
        i += 1

    terminator = text[i] if i < length else ""

    return tokens, i, terminator


def _next_line_continues(text: str, newline_index: int) -> bool:
    """Return whether the next line continues the expression."""

    j = newline_index

    while j < len(text) and text[j].isspace():
        j += 1

    return j < len(text) and text[j] in _CONTINUATION_OPERATORS


def _skip_group(text: str, start: int) -> int:
    """Skip a bracketed group, ignoring brackets in strings/comments."""

    depth = 0
    i = start
    length = len(text)

    while i < length:
        character = text[i]

        if character in ("'", '"', "`"):
            i = _skip_string(text, i)
            continue

        if text.startswith("//", i):
            i = _skip_line_comment(text, i)
            continue

        if text.startswith("/*", i):
            i = _skip_block_comment(text, i)
            continue

        if character in "([{":
            depth += 1
        elif character in ")]}":
            depth -= 1

            if depth == 0:
                return i + 1

        i += 1

    return length


def _read_string(text: str, start: int) -> tuple[str, int, bool]:
    """Read a JS string or template literal. Returns value, next index, interpolated."""

    quote = text[start]
    i = start + 1
    length = len(text)
    escaped = False
    interpolated = False
    chars: list[str] = []

    while i < length:
        character = text[i]

        if quote == "`" and not escaped and text.startswith("${", i):
            interpolated = True
            i += 2
            depth = 1
            while i < length and depth:
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                i += 1
            continue

        if escaped:
            chars.append(character)
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == quote:
            return "".join(chars), i + 1, interpolated
        else:
            chars.append(character)

        i += 1

    return "".join(chars), length, interpolated


def _skip_string(text: str, start: int) -> int:
    """Skip a quoted string or template literal."""

    _, end, _ = _read_string(text, start)
    return end


def _skip_line_comment(text: str, start: int) -> int:
    newline = text.find("\n", start)

    if newline == -1:
        return len(text)

    return newline + 1


def _skip_block_comment(text: str, start: int) -> int:
    end = text.find("*/", start + 2)

    if end == -1:
        return len(text)

    return end + 2


def _is_identifier_start(character: str) -> bool:
    return character.isalpha() or character in ("_", "$")


def _is_identifier_part(character: str) -> bool:
    return character.isalnum() or character in ("_", "$")
