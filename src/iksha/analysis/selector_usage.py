"""
CSS selector usage correlation for IKSHA.

Correlates simple CSS selectors with normalized CLASS and ID observations
produced by HTML and JavaScript parsers.

This module intentionally stays conservative. Unsupported selector
semantics are not guessed, and a selector is never reported
STATICALLY_UNUSED while dynamic evidence could plausibly produce it.
"""


from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from iksha.analysis.dynamic_evidence import (
    DynamicEvidence,
    DynamicMatch,
)
from iksha.analysis.selector_evidence import SelectorMatchEvidence
from iksha.analysis.selector_matcher import match_selector
from iksha.analysis.selectors import (
    ParsedSelector,
    SelectorKind,
    parse_selector,
)
from iksha.analysis.usage_index import HtmlIndex
from iksha.domain.file import File
from iksha.domain.reference import ReferenceKind
from iksha.domain.source_location import SourceLocation
from iksha.domain.states import Confidence, UsageState
from iksha.parsing.html_document import HtmlDocument
from iksha.parsing.result import Observation
from iksha.parsing.string_tokens import StringTokenIndex


@dataclass(frozen=True)
class SelectorUsage:
    """Usage result for one CSS selector."""

    selector: str
    state: UsageState
    evidence: tuple[Observation, ...] = ()
    semantic_matches: tuple[SelectorMatchEvidence, ...] = ()
    matched_files: tuple[File, ...] = ()
    dynamic_evidence: tuple[Observation, ...] = ()
    location: SourceLocation | None = None


def analyze_selector_usage(
    selector: str,
    observations: list[Observation],
    html_documents: Mapping[File, HtmlDocument] | None = None,
    incomplete_files: set[File] | None = None,
    dynamic_evidence: DynamicEvidence | None = None,
    string_tokens: StringTokenIndex | None = None,
    html_index: HtmlIndex | None = None,
) -> SelectorUsage:
    """
    Correlate one CSS selector with parser observations and HTML DOM matches.

    Supported currently:
      - .class ↔ CLASS observation
      - #id    ↔ ID observation
      - element selectors ↔ HTML DOM elements
      - complex selectors ↔ HTML DOM elements

    Unsupported selector semantics remain UNKNOWN.

    When no static evidence is found, dynamic class/ID evidence that
    could produce the selector's names yields UNKNOWN (unconstrained)
    or POSSIBLY_USED (name prefix/suffix fits) instead of
    STATICALLY_UNUSED.
    """
    parsed = parse_selector(selector)
    incomplete_files = incomplete_files or set()

    if dynamic_evidence is None:
        dynamic_evidence = DynamicEvidence.from_observations(
            observations,
        )

    if not _is_semantically_supported(parsed):
        return SelectorUsage(
            selector=selector,
            state=UsageState.UNKNOWN,
        )

    semantic_matches = _semantic_matches(
        selector,
        html_documents,
        html_index,
    )

    if parsed.kind is SelectorKind.CLASS:
        usage = _analyze_simple_selector(
            parsed,
            ReferenceKind.CLASS,
            observations,
            html_documents,
            incomplete_files,
            dynamic_evidence,
            string_tokens,
        )
        return _combine_usage_results(
            usage,
            semantic_matches,
        )

    if parsed.kind is SelectorKind.ID:
        usage = _analyze_simple_selector(
            parsed,
            ReferenceKind.ID,
            observations,
            html_documents,
            incomplete_files,
            dynamic_evidence,
            string_tokens,
        )
        return _combine_usage_results(
            usage,
            semantic_matches,
        )

    if parsed.kind in {
        SelectorKind.ELEMENT,
        SelectorKind.COMPLEX,
    }:
        if html_documents is None:
            return SelectorUsage(
                selector=selector,
                state=UsageState.UNKNOWN,
            )

        if semantic_matches:
            return SelectorUsage(
                selector=selector,
                state=UsageState.DEFINITELY_USED,
                semantic_matches=semantic_matches,
                matched_files=_matched_files_from_semantic_matches(
                    semantic_matches,
                ),
            )

        if _html_usage_is_incomplete(
            html_documents,
            incomplete_files,
        ):
            return SelectorUsage(
                selector=selector,
                state=UsageState.UNKNOWN,
            )

        if _is_document_level(selector):
            return SelectorUsage(
                selector=selector,
                state=UsageState.POSSIBLY_USED,
            )

        if parsed.kind is SelectorKind.COMPLEX:
            complex_usage = _complex_usage(
                selector,
                observations,
                html_documents,
                incomplete_files,
                dynamic_evidence,
                string_tokens,
                html_index,
            )

            if complex_usage is not None:
                return complex_usage

        elif string_tokens is not None and parsed.value:
            # <li> built in a PHP/JS string never appears in the
            # static DOM, but it is weak evidence the tag exists.
            tag_hits = string_tokens.lookup_tag(parsed.value)

            if tag_hits:
                return SelectorUsage(
                    selector=selector,
                    state=UsageState.POSSIBLY_USED,
                    evidence=tag_hits,
                    matched_files=_files_from_dynamic_observations(
                        tag_hits,
                    ),
                )

        return SelectorUsage(
            selector=selector,
            state=UsageState.STATICALLY_UNUSED,
        )

    return SelectorUsage(
        selector=selector,
        state=UsageState.UNKNOWN,
    )

def _is_semantically_supported(
    parsed: ParsedSelector,
) -> bool:
    """Return whether this selector kind is supported semantically."""
    return parsed.kind in {
        SelectorKind.CLASS,
        SelectorKind.ID,
        SelectorKind.ELEMENT,
        SelectorKind.COMPLEX,
    }


def _semantic_matches(
    selector: str,
    html_documents: Mapping[File, HtmlDocument] | None,
    html_index: HtmlIndex | None = None,
) -> tuple[SelectorMatchEvidence, ...]:
    if html_documents is None:
        return ()

    matches: list[SelectorMatchEvidence] = []

    for source, document in _candidate_documents(
        selector,
        html_documents,
        html_index,
    ):
        for element in match_selector(selector, document):
            matches.append(
                SelectorMatchEvidence(
                    source=source,
                    location=element.location,
                    element_tag=element.tag,
                    element_id=element.element_id,
                    element_classes=tuple(sorted(element.classes)),
                )
            )

    return tuple(matches)


def _candidate_documents(
    selector: str,
    html_documents: Mapping[File, HtmlDocument],
    html_index: HtmlIndex | None,
) -> list[tuple[File, HtmlDocument]]:
    """
    Return the documents that could contain a match.

    Supported selectors are made of simple names only, so a document
    lacking any of the tags, classes or IDs cannot match.
    """

    if html_index is None:
        return list(html_documents.items())

    parsed = parse_selector(selector)

    if parsed.kind is SelectorKind.COMPLEX:
        parts = [
            parse_selector(component)
            for component in _complex_components(parsed.raw)
        ]
    else:
        parts = [parsed]

    tags = [
        part.value
        for part in parts
        if part.kind is SelectorKind.ELEMENT and part.value
    ]
    classes = [
        part.value
        for part in parts
        if part.kind is SelectorKind.CLASS and part.value
    ]
    ids = [
        part.value
        for part in parts
        if part.kind is SelectorKind.ID and part.value
    ]

    return [
        (file, html_documents[file])
        for file in html_index.candidates(tags, classes, ids)
        if file in html_documents
    ]

def _combine_usage_results(
    usage: SelectorUsage,
    semantic_matches: tuple[SelectorMatchEvidence, ...],
) -> SelectorUsage:
    if not semantic_matches:
        return usage

    semantic_files = _matched_files_from_semantic_matches(
        semantic_matches,
    )

    matched_files = tuple(
        dict.fromkeys(
            (*usage.matched_files, *semantic_files),
        )
    )

    return SelectorUsage(
        selector=usage.selector,
        state=UsageState.DEFINITELY_USED,
        evidence=usage.evidence,
        semantic_matches=semantic_matches,
        matched_files=matched_files,
    )


def _matched_files_from_semantic_matches(
    semantic_matches: tuple[SelectorMatchEvidence, ...],
) -> tuple[File, ...]:
    return tuple(
        dict.fromkeys(
            match.source
            for match in semantic_matches
        )
    )


def _files_from_dynamic_observations(
    observations: tuple[Observation, ...],
) -> tuple[File, ...]:
    return tuple(
        dict.fromkeys(
            observation.source
            for observation in observations
            if observation.source is not None
        )
    )


def _dynamic_usage(
    parsed: ParsedSelector,
    dynamic_evidence: DynamicEvidence,
) -> DynamicMatch | None:
    """
    Return dynamic evidence that could produce a name in the selector.

    For complex selectors, any class/ID component that dynamic
    evidence could produce is enough to rule out STATICALLY_UNUSED.
    """

    names: list[tuple[ReferenceKind, str]] = []

    if parsed.kind is SelectorKind.CLASS and parsed.value:
        names.append((ReferenceKind.CLASS, parsed.value))
    elif parsed.kind is SelectorKind.ID and parsed.value:
        names.append((ReferenceKind.ID, parsed.value))
    elif parsed.kind is SelectorKind.COMPLEX:
        for component in _complex_components(parsed.raw):
            part = parse_selector(component)

            if part.kind is SelectorKind.CLASS and part.value:
                names.append((ReferenceKind.CLASS, part.value))
            elif part.kind is SelectorKind.ID and part.value:
                names.append((ReferenceKind.ID, part.value))

    matches = [
        match
        for kind, name in names
        if (match := dynamic_evidence.match(kind, name)) is not None
    ]

    if not matches:
        return None

    return DynamicMatch(
        state=(
            UsageState.POSSIBLY_USED
            if any(
                match.state is UsageState.POSSIBLY_USED
                for match in matches
            )
            else UsageState.UNKNOWN
        ),
        observations=tuple(
            dict.fromkeys(
                observation
                for match in matches
                for observation in match.observations
            )
        ),
    )

_NAME_PATTERN = re.compile(r"([.#])(-?[_a-zA-Z][\w-]*)")
_TAG_PATTERN = re.compile(r"[A-Za-z][\w-]*")
_COMBINATORS = re.compile(r"[\s>+~]+")


def _strip_groups(raw: str) -> str:
    """
    Remove [...] and (...) groups, including their contents.

    Names inside :not(), :is(), :has(), :where() and attribute
    selectors are not required for a match, so they must never be
    able to make a selector look unused.
    """

    kept: list[str] = []
    depth = 0
    quote = ""

    for character in raw:
        if quote:
            if character == quote:
                quote = ""
            continue

        if depth and character in "\"'":
            quote = character
            continue

        if character in "[(":
            depth += 1
            continue

        if character in "])":
            depth = max(depth - 1, 0)
            continue

        if depth == 0:
            kept.append(character)

    return "".join(kept)

def _required_tags(raw: str) -> list[str]:
    """Return the element names a complex selector requires."""

    tags: list[str] = []

    for component in _complex_components(raw):
        match = _TAG_PATTERN.match(component)

        if match and match.group(0).lower() not in tags:
            tags.append(match.group(0).lower())

    return tags


def _static_tags(
    html_documents: Mapping[File, HtmlDocument] | None,
    html_index: HtmlIndex | None = None,
) -> frozenset[str]:
    """Return every tag name present in the static HTML."""

    if html_index is not None:
        return html_index.tags

    if html_documents is None:
        return frozenset()

    return frozenset(
        element.tag
        for document in html_documents.values()
        for element in document.all_elements()
    )

def _required_names(raw: str) -> list[tuple[ReferenceKind, str]]:
    """Return the class and ID names a selector requires, in order."""

    names: list[tuple[ReferenceKind, str]] = []

    for marker, name in _NAME_PATTERN.findall(_strip_groups(raw)):
        kind = (
            ReferenceKind.CLASS
            if marker == "."
            else ReferenceKind.ID
        )

        if (kind, name) not in names:
            names.append((kind, name))

    return names


def _is_document_level(raw: str) -> bool:
    """Return whether the selector only targets html, body or :root."""

    if _required_names(raw):
        return False

    text = _strip_groups(raw).strip()

    if not text:
        return False

    last = _COMBINATORS.split(text)[-1]

    if last.startswith(":root"):
        return True

    return last.split(":")[0].lower() in {"html", "body"}


def _complex_usage(
    selector: str,
    observations: list[Observation],
    html_documents: Mapping[File, HtmlDocument] | None,
    incomplete_files: set[File],
    dynamic_evidence: DynamicEvidence,
    string_tokens: StringTokenIndex | None,
    html_index: HtmlIndex | None = None,
) -> SelectorUsage | None:
    """
    Judge a complex selector from the evidence for each required name.

    Every tag, class and ID the selector requires is judged on its own.
    Returns None when nothing beyond the static DOM speaks for the
    selector, so the caller reports it STATICALLY_UNUSED.
    """

    tag_evidence: list[Observation] = []
    static_tags = _static_tags(html_documents, html_index)

    for tag in _required_tags(selector):
        if tag in static_tags:
            continue

        hits = (
            string_tokens.lookup_tag(tag)
            if string_tokens is not None
            else ()
        )

        if not hits:
            return SelectorUsage(
                selector=selector,
                state=UsageState.STATICALLY_UNUSED,
            )

        tag_evidence.extend(hits)

    required = _required_names(selector)

    if not required:
        if not tag_evidence:
            return None

        return SelectorUsage(
            selector=selector,
            state=UsageState.POSSIBLY_USED,
            evidence=tuple(tag_evidence),
            matched_files=_files_from_dynamic_observations(
                tuple(tag_evidence),
            ),
        )

    usages = [
        _analyze_simple_selector(
            parse_selector(
                ("." if kind is ReferenceKind.CLASS else "#") + name
            ),
            kind,
            observations,
            html_documents,
            incomplete_files,
            dynamic_evidence,
            string_tokens,
        )
        for kind, name in required
    ]

    if any(
        usage.state is UsageState.STATICALLY_UNUSED
        for usage in usages
    ):
        return SelectorUsage(
            selector=selector,
            state=UsageState.STATICALLY_UNUSED,
        )

    # Every required name has evidence somewhere, but no static HTML
    # element satisfied the whole selector: it may still match once
    # classes are added or elements are moved at runtime.
    state = (
        UsageState.UNKNOWN
        if any(usage.state is UsageState.UNKNOWN for usage in usages)
        else UsageState.POSSIBLY_USED
    )

    return SelectorUsage(
        selector=selector,
        state=state,
        evidence=tuple(
            dict.fromkeys(
                (
                    *tag_evidence,
                    *(
                        observation
                        for usage in usages
                        for observation in usage.evidence
                    ),
                )
            )
        ),
        matched_files=tuple(
            dict.fromkeys(
                (
                    *_files_from_dynamic_observations(
                        tuple(tag_evidence),
                    ),
                    *(
                        file
                        for usage in usages
                        for file in usage.matched_files
                    ),
                )
            )
        ),
        dynamic_evidence=tuple(
            dict.fromkeys(
                observation
                for usage in usages
                for observation in usage.dynamic_evidence
            )
        ),
    )
def _complex_components(raw: str) -> list[str]:
    """Split a descendant or child selector into its components."""

    if ">" in raw:
        return [part.strip() for part in raw.split(">")]

    return raw.split()


def _analyze_dom_selector_usage(
    selector: str,
    observations: list[Observation],
) -> SelectorUsage:
    """Correlate exact JavaScript DOM selector observations."""

    matching = tuple(
        observation
        for observation in observations
        if observation.kind is ReferenceKind.DOM_SELECTOR
        and observation.value == selector
    )

    if not matching:
        return SelectorUsage(
            selector=selector,
            state=UsageState.STATICALLY_UNUSED,
        )

    state = _usage_state_for_confidence(
        observation.confidence
        for observation in matching
    )

    matched_files = tuple(
        dict.fromkeys(
            observation.source
            for observation in matching
            if observation.source is not None
        )
    )

    return SelectorUsage(
        selector=selector,
        state=state,
        evidence=matching,
        matched_files=matched_files,
    )


def _analyze_simple_selector(
    selector: ParsedSelector,
    observation_kind: ReferenceKind,
    observations: list[Observation],
    html_documents: Mapping[File, HtmlDocument] | None,
    incomplete_files: set[File],
    dynamic_evidence: DynamicEvidence,
    string_tokens: StringTokenIndex | None = None,
) -> SelectorUsage:
    dom_selector_usage = _analyze_dom_selector_usage(
        selector.raw,
        observations,
    )

    matching = tuple(
        observation
        for observation in observations
        if observation.kind is observation_kind
        and observation.value == selector.value
    )
    combined_evidence = matching + dom_selector_usage.evidence

    if not combined_evidence:
        if _html_usage_is_incomplete(
            html_documents,
            incomplete_files,
        ):
            return SelectorUsage(
                selector=selector.raw,
                state=UsageState.UNKNOWN,
            )
        if string_tokens is not None and selector.value:
            token_hits = (
                string_tokens.lookup(selector.value)
                if observation_kind is ReferenceKind.CLASS
                else string_tokens.lookup_id(selector.value)
            )

            if token_hits:
                return SelectorUsage(
                    selector=selector.raw,
                    state=UsageState.POSSIBLY_USED,
                    evidence=token_hits,
                    matched_files=_files_from_dynamic_observations(
                        token_hits,
                    ),
                )
        dynamic = _dynamic_usage(selector, dynamic_evidence)

        if dynamic is not None:
            return SelectorUsage(
                selector=selector.raw,
                state=dynamic.state,
                evidence=dynamic.observations,
                matched_files=_files_from_dynamic_observations(
                    dynamic.observations,),
                dynamic_evidence=dynamic.observations,
            )

        return SelectorUsage(
            selector=selector.raw,
            state=UsageState.STATICALLY_UNUSED,
        )

    state = _usage_state_for_confidence(
        observation.confidence
        for observation in combined_evidence
    )

    matched_files = tuple(
        dict.fromkeys(
            observation.source
            for observation in combined_evidence
            if observation.source is not None
        )
    )

    return SelectorUsage(
        selector=selector.raw,
        state=state,
        evidence=combined_evidence,
        matched_files=matched_files,
    )


def _usage_state_for_confidence(
    confidences: object,
) -> UsageState:
    values = tuple(confidences)

    if any(value is Confidence.CERTAIN for value in values):
        return UsageState.DEFINITELY_USED

    if any(value is Confidence.HIGH for value in values):
        return UsageState.PROBABLY_USED

    if any(value in {Confidence.MEDIUM, Confidence.LOW} for value in values):
        return UsageState.POSSIBLY_USED

    return UsageState.UNKNOWN


def _html_usage_is_incomplete(
    html_documents: Mapping[File, HtmlDocument] | None,
    incomplete_files: set[File],
) -> bool:
    """Return whether available HTML evidence is incomplete."""
    incomplete_html_sources = {
        source
        for source in incomplete_files
        if source.file_type in {"html", "php"}
    }

    if html_documents is None:
        return bool(incomplete_html_sources)

    return bool(
        incomplete_html_sources
        or incomplete_files.intersection(html_documents)
    )
