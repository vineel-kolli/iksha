"""
PHP parser for IKSHA.

Extracts include/require references from PHP source. Only text inside
PHP open/close tags is scanned, so HTML output can never be mistaken
for PHP code.

The full include expression is read (to the end of the statement, with
balanced brackets, quote and comment awareness, across lines) and then
classified:

    single plain string literal        -> CERTAIN, value is the path
    statically evaluable expression    -> HIGH,    value is the expression
    anything else (variables, constants,
    calls, interpolation, concatenation) -> UNKNOWN, value is the expression

This parser extracts evidence only. It does not resolve the referenced
path against the project filesystem.
"""

from iksha.domain.file import File
from iksha.domain.reference import Confidence, ReferenceKind
from iksha.parsing.result import Diagnostic, Observation, ParseResult
from iksha.php.regions import scan_php_regions, skip_non_code
from iksha.php.static_expression import PHPStaticExpressionResolver
from iksha.source.document import SourceDocument

_WORD_OPERATORS = frozenset({"or", "and", "xor"})


class PHPParser:
    """Extract include and require references from PHP source."""

    _KEYWORDS = {
        "include": ReferenceKind.INCLUDE,
        "include_once": ReferenceKind.INCLUDE,
        "require": ReferenceKind.REQUIRE,
        "require_once": ReferenceKind.REQUIRE,
    }

    def __init__(self) -> None:
        self._static_expressions = PHPStaticExpressionResolver()

    def parse(
        self,
        file: File,
        document: SourceDocument,
    ) -> ParseResult:
        """Parse one PHP source document."""

        result = ParseResult()

        if not document.success:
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

        text = document.text

        for region in scan_php_regions(text):
            self._scan_region(
                file=file,
                document=document,
                text=text,
                start=region.start,
                end=region.end,
                result=result,
            )

        return result

    def _scan_region(
        self,
        file: File,
        document: SourceDocument,
        text: str,
        start: int,
        end: int,
        result: ParseResult,
    ) -> None:
        """Scan one PHP code region for include/require keywords."""

        i = start

        while i < end:
            skipped = skip_non_code(text, i)

            if skipped is not None:
                i = min(skipped, end)
                continue

            character = text[i]

            if self._is_identifier_start(character):
                word_start = i

                while i < end and self._is_identifier_part(text[i]):
                    i += 1

                word = text[word_start:i].lower()

                if (
                    word in self._KEYWORDS
                    and not self._is_member_or_variable(
                        text,
                        word_start,
                    )
                ):
                    observation = self._parse_reference(
                        document=document,
                        text=text,
                        keyword_start=word_start,
                        keyword_end=i,
                        limit=end,
                        kind=self._KEYWORDS[word],
                        file=file,
                    )

                    if observation is not None:
                        result.observations.append(observation)

                continue

            i += 1

    def _parse_reference(
        self,
        document: SourceDocument,
        text: str,
        keyword_start: int,
        keyword_end: int,
        limit: int,
        kind: ReferenceKind,
        file: File,
    ) -> Observation | None:
        """Read and classify the expression following a keyword."""

        expression = self._read_expression(
            text,
            keyword_end,
            limit,
        )

        if not expression:
            return None

        location = document.location_at(keyword_start)
        literal = self._plain_literal(expression)

        if literal is not None:
            return Observation(
                source=file,
                kind=kind,
                value=literal,
                location=location,
                confidence=Confidence.CERTAIN,
            )

        evaluated = self._static_expressions.resolve(expression)

        return Observation(
            source=file,
            kind=kind,
            value=expression,
            location=location,
            confidence=(
                Confidence.HIGH
                if evaluated.resolved
                else Confidence.UNKNOWN
            ),
        )

    def _read_expression(
        self,
        text: str,
        start: int,
        limit: int,
    ) -> str:
        """
        Read an include operand up to the end of its statement.

        Stops at a top-level ';', ',', '?', ':', '&&', '||', or the
        words or/and/xor, at an unbalanced closing bracket, or at the
        end of the PHP region. Strings are kept verbatim, comments are
        dropped, and whitespace/concatenation spacing is normalized so
        the static evaluator sees one canonical form.
        """

        pieces: list[str] = []
        depth = 0
        i = start

        while i < limit:
            character = text[i]

            skipped = skip_non_code(text, i)

            if skipped is not None:
                end = min(skipped, limit)
                keep = character in ("'", '"', "<")
                pieces.append(text[i:end] if keep else " ")
                i = end
                continue

            if self._is_identifier_start(character):
                word_end = i

                while (
                    word_end < limit
                    and self._is_identifier_part(text[word_end])
                ):
                    word_end += 1

                word = text[i:word_end]
                previous = text[i - 1] if i > start else ""

                if (
                    depth == 0
                    and previous != "$"
                    and word.lower() in _WORD_OPERATORS
                ):
                    break

                pieces.append(word)
                i = word_end
                continue

            if text.startswith("::", i):
                pieces.append("::")
                i += 2
                continue

            if character in "([{":
                depth += 1
            elif character in ")]}":
                if depth == 0:
                    break

                depth -= 1
            elif depth == 0:
                if character in (";", ",", "?", ":"):
                    break

                if character in ("&", "|") and text.startswith(
                    character * 2,
                    i,
                ):
                    break

            pieces.append(character)
            i += 1

        expression = self._normalize("".join(pieces))

        while self._wrapped_in_parentheses(expression):
            expression = expression[1:-1].strip()

        return expression

    @staticmethod
    def _normalize(expression: str) -> str:
        """
        Canonicalize whitespace outside strings.

        Runs of whitespace become one space, the concatenation operator
        becomes ' . ', and padding just inside parentheses is removed.
        """

        out: list[str] = []
        length = len(expression)
        i = 0

        while i < length:
            character = expression[i]

            skipped = skip_non_code(expression, i)

            if skipped is not None:
                out.append(expression[i:skipped])
                i = skipped
                continue

            if character.isspace():
                while i < length and expression[i].isspace():
                    i += 1

                out.append(" ")
                continue

            if character == "(":
                out.append("(")
                i += 1

                while i < length and expression[i].isspace():
                    i += 1

                continue

            if character == ")":
                while out and out[-1] == " ":
                    out.pop()

                out.append(")")
                i += 1
                continue

            is_number_dot = (
                character == "."
                and i > 0
                and expression[i - 1].isdigit()
                and i + 1 < length
                and expression[i + 1].isdigit()
            )

            if character == "." and not is_number_dot:
                while out and out[-1] == " ":
                    out.pop()

                out.append(" . ")
                i += 1

                while i < length and expression[i].isspace():
                    i += 1

                continue

            out.append(character)
            i += 1

        return "".join(out).strip()

    @staticmethod
    def _wrapped_in_parentheses(expression: str) -> bool:
        """Return whether one '(' ... ')' pair wraps the entire expression."""

        if not expression.startswith("("):
            return False

        depth = 0
        i = 0

        while i < len(expression):
            skipped = skip_non_code(expression, i)

            if skipped is not None:
                i = skipped
                continue

            character = expression[i]

            if character == "(":
                depth += 1
            elif character == ")":
                depth -= 1

                if depth == 0:
                    return i == len(expression) - 1

            i += 1

        return False

    @classmethod
    def _plain_literal(cls, expression: str) -> str | None:
        """
        Return the inner text when the expression is exactly one plain
        string literal, otherwise None.

        A double-quoted string containing an unescaped '$' is
        interpolated, so it is dynamic and not a plain literal.
        """

        if len(expression) < 2:
            return None

        quote = expression[0]

        if quote not in ("'", '"'):
            return None

        if not cls._is_single_literal(expression):
            return None

        inner = expression[1:-1]

        if quote == '"' and cls._has_interpolation(inner):
            return None

        return inner

    @staticmethod
    def _is_single_literal(expression: str) -> bool:
        """Return whether one terminated literal spans the whole text."""

        quote = expression[0]
        i = 1

        while i < len(expression):
            character = expression[i]

            if character == "\\":
                i += 2
                continue

            if character == quote:
                return i == len(expression) - 1

            i += 1

        return False

    @staticmethod
    def _has_interpolation(inner: str) -> bool:
        """Return whether a double-quoted body has an unescaped '$'."""

        i = 0

        while i < len(inner):
            character = inner[i]

            if character == "\\":
                i += 2
                continue

            if character == "$":
                return True

            i += 1

        return False

    @staticmethod
    def _is_member_or_variable(text: str, start: int) -> bool:
        """
        Return whether the word at ``start`` is not a language construct.

        Rejects $include, $obj->include(...), $obj?->include(...),
        Foo::include(...) and \\include.
        """

        if start == 0:
            return False

        previous = text[start - 1]

        if previous in ("$", "\\"):
            return True

        return text[max(start - 2, 0):start] in ("->", "::")

    @staticmethod
    def _is_identifier_start(character: str) -> bool:
        """Return whether a character can start a PHP identifier."""

        return character.isalpha() or character == "_"

    @staticmethod
    def _is_identifier_part(character: str) -> bool:
        """Return whether a character can continue an identifier."""

        return character.isalnum() or character == "_"
