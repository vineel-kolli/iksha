from pathlib import Path

from iksha.analysis.selector_usage import (
    analyze_selector_usage,
    _is_document_level,
    _required_names,
)
from iksha.domain.file import File
from iksha.domain.reference import ReferenceKind
from iksha.domain.states import Confidence, UsageState
from iksha.parsing.html_document import HtmlDocument, HtmlElement
from iksha.parsing.result import Observation
from iksha.analysis.dynamic_evidence import DynamicEvidence
from iksha.parsing.string_tokens import StringTokenIndex



def make_observation(
    tmp_path: Path,
    kind: ReferenceKind,
    value: str,
    confidence: Confidence,
) -> Observation:
    path = tmp_path / "index.html"

    file = File(
        path=path,
        relative_path="index.html",
        file_type="html",
        size=0,
    )

    return Observation(
        source=file,
        kind=kind,
        value=value,
        confidence=confidence,
    )

def make_html_document() -> HtmlDocument:
    document = HtmlDocument()

    card = HtmlElement(
        tag="div",
        attributes={
            "class": "card active",
        },
    )

    title = HtmlElement(
        tag="h2",
        attributes={
            "class": "title",
        },
    )

    card.add_child(title)
    document.add_element(card)

    return document


def test_class_selector_matches_certain_class_usage(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        ".card",
        [observation],
    )

    assert result.state is UsageState.DEFINITELY_USED
    assert result.evidence == (observation,)


def test_id_selector_matches_certain_id_usage(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.ID,
        "hero",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        "#hero",
        [observation],
    )

    assert result.state is UsageState.DEFINITELY_USED
    assert result.evidence == (observation,)


def test_high_confidence_usage_is_probably_used(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.HIGH,
    )

    result = analyze_selector_usage(
        ".card",
        [observation],
    )

    assert result.state is UsageState.PROBABLY_USED


def test_medium_confidence_usage_is_possibly_used(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.MEDIUM,
    )

    result = analyze_selector_usage(
        ".card",
        [observation],
    )

    assert result.state is UsageState.POSSIBLY_USED


def test_low_confidence_usage_is_possibly_used(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.LOW,
    )

    result = analyze_selector_usage(
        ".card",
        [observation],
    )

    assert result.state is UsageState.POSSIBLY_USED


def test_unknown_confidence_usage_is_unknown(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.UNKNOWN,
    )

    result = analyze_selector_usage(
        ".card",
        [observation],
    )

    assert result.state is UsageState.UNKNOWN


def test_missing_class_usage_is_statically_unused(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "other",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        ".card",
        [observation],
    )

    assert result.state is UsageState.STATICALLY_UNUSED
    assert result.evidence == ()

def test_dynamic_js_class_usage_prevents_statically_unused(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "",
        Confidence.UNKNOWN,
    )

    result = analyze_selector_usage(
        ".active",
        [observation],
    )

    assert result.state is UsageState.UNKNOWN
    assert observation in result.evidence
    assert observation.source in result.matched_files


def test_dynamic_html_class_usage_prevents_statically_unused(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "<?php echo $class ?>",
        Confidence.UNKNOWN,
    )

    result = analyze_selector_usage(
        ".active",
        [observation],
    )

    assert result.state is UsageState.UNKNOWN
    assert observation in result.evidence

def test_certain_class_match_wins_over_dynamic_class_evidence(
    tmp_path: Path,
):
    certain = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "active",
        Confidence.CERTAIN,
    )
    dynamic = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "",
        Confidence.UNKNOWN,
    )

    result = analyze_selector_usage(
        ".active",
        [certain, dynamic],
    )

    assert result.state is UsageState.DEFINITELY_USED
    assert certain in result.evidence


def test_unrelated_id_does_not_match_class_selector(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.ID,
        "card",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        ".card",
        [observation],
    )

    assert result.state is UsageState.STATICALLY_UNUSED


def test_element_selector_is_conservatively_unknown(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "button",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        "button",
        [observation],
    )

    assert result.state is UsageState.UNKNOWN
    assert result.evidence == ()


def test_complex_selector_is_conservatively_unknown(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "title",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        ".card .title",
        [observation],
    )

    assert result.state is UsageState.UNKNOWN
    assert result.evidence == ()


def test_unsupported_compound_selector_is_unknown(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        ".card.active",
        [observation],
    )

    assert result.state is UsageState.UNKNOWN
    assert result.evidence == ()
    assert result.matched_files == ()

def test_unsupported_multi_component_selector_is_unknown(
    tmp_path: Path,
):
    html_file = File(
        path=tmp_path / "index.html",
        relative_path="index.html",
        file_type="html",
        size=0,
    )

    document = make_html_document()

    result = analyze_selector_usage(
        ".card .title .missing",
        [],
        {html_file: document},
    )

    assert result.state is UsageState.UNKNOWN
    assert result.semantic_matches == ()
    assert result.matched_files == ()

def test_matched_files_contains_evidence_sources(
    tmp_path: Path,
):
    first = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.CERTAIN,
    )

    second_path = tmp_path / "app.js"
    second_file = File(
        path=second_path,
        relative_path="app.js",
        file_type="javascript",
        size=0,
    )
    second = Observation(
        source=second_file,
        kind=ReferenceKind.CLASS,
        value="card",
        confidence=Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        ".card",
        [first, second],
    )

    assert result.matched_files == (
        first.source,
        second.source,
    )


def test_matched_files_are_deduplicated(
    tmp_path: Path,
):
    first = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.CERTAIN,
    )

    second = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        ".card",
        [first, second],
    )

    assert result.matched_files == (first.source,)


def test_no_match_has_no_matched_files(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "other",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        ".card",
        [observation],
    )

    assert result.matched_files == ()


def test_unknown_selector_has_no_matched_files(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        ".card .title",
        [observation],
    )

    assert result.state is UsageState.UNKNOWN
    assert result.matched_files == ()

def test_class_selector_is_definitely_used_when_dom_matches(
    tmp_path: Path,
):
    html_file = File(
        path=tmp_path / "index.html",
        relative_path="index.html",
        file_type="html",
        size=0,
    )

    document = make_html_document()

    result = analyze_selector_usage(
        ".card",
        [],
        {html_file: document},
    )

    assert result.state is UsageState.DEFINITELY_USED
    assert result.evidence == ()
    assert len(result.semantic_matches) == 1
    assert result.matched_files == (html_file,)

def test_element_selector_is_definitely_used_when_dom_matches(
    tmp_path: Path,
):
    html_file = File(
        path=tmp_path / "index.html",
        relative_path="index.html",
        file_type="html",
        size=0,
    )

    document = make_html_document()

    result = analyze_selector_usage(
        "h2",
        [],
        {html_file: document},
    )

    assert result.state is UsageState.DEFINITELY_USED
    assert len(result.semantic_matches) == 1
    assert result.matched_files == (html_file,)

def test_complex_selector_is_definitely_used_when_dom_matches(
    tmp_path: Path,
):
    html_file = File(
        path=tmp_path / "index.html",
        relative_path="index.html",
        file_type="html",
        size=0,
    )

    document = make_html_document()

    result = analyze_selector_usage(
        ".card > .title",
        [],
        {html_file: document},
    )

    assert result.state is UsageState.DEFINITELY_USED
    assert len(result.semantic_matches) == 1
    assert result.matched_files == (html_file,)

def test_element_selector_is_unknown_when_dom_analysis_is_unavailable():
    result = analyze_selector_usage(
        "button",
        [],
        None,
    )

    assert result.state is UsageState.UNKNOWN

def test_element_selector_is_statically_unused_when_dom_is_empty():
    result = analyze_selector_usage(
        "button",
        [],
        {},
    )

    assert result.state is UsageState.STATICALLY_UNUSED

def test_unsupported_selector_remains_unknown_with_dom(
    tmp_path: Path,
):
    html_file = File(
        path=tmp_path / "index.html",
        relative_path="index.html",
        file_type="html",
        size=0,
    )

    document = make_html_document()

    result = analyze_selector_usage(
        '[data-state="open"]',
        [],
        {html_file: document},
    )

    assert result.state is UsageState.UNKNOWN
    assert result.semantic_matches == ()
    assert result.matched_files == ()

def test_semantic_matches_include_all_matching_html_files(
    tmp_path: Path,
):
    first_file = File(
        path=tmp_path / "index.html",
        relative_path="index.html",
        file_type="html",
        size=0,
    )

    second_file = File(
        path=tmp_path / "about.html",
        relative_path="about.html",
        file_type="html",
        size=0,
    )

    first_document = make_html_document()
    second_document = make_html_document()

    result = analyze_selector_usage(
        ".card",
        [],
        {
            first_file: first_document,
            second_file: second_document,
        },
    )

    assert result.state is UsageState.DEFINITELY_USED
    assert len(result.semantic_matches) == 2
    assert result.matched_files == (
        first_file,
        second_file,
    )


def test_class_selector_matches_each_class_token(
    tmp_path: Path,
):
    html_file = File(
        path=tmp_path / "index.html",
        relative_path="index.html",
        file_type="html",
        size=0,
    )

    document = make_html_document()

    card_result = analyze_selector_usage(
        ".card",
        [],
        {html_file: document},
    )

    active_result = analyze_selector_usage(
        ".active",
        [],
        {html_file: document},
    )

    assert card_result.state is UsageState.DEFINITELY_USED
    assert active_result.state is UsageState.DEFINITELY_USED

def test_malformed_selector_does_not_crash_with_dom(
    tmp_path: Path,
):
    html_file = File(
        path=tmp_path / "index.html",
        relative_path="index.html",
        file_type="html",
        size=0,
    )

    document = make_html_document()

    for selector in (
        "",
        ".",
        "#",
        ".card[",
        ".card:",
        ".card + .title",
        ".card ~ .title",
        "*",
    ):
        result = analyze_selector_usage(
            selector,
            [],
            {html_file: document},
        )

        assert result.state is UsageState.UNKNOWN


def make_dom_selector_observation(
    tmp_path: Path,
    value: str,
    confidence: Confidence,
) -> Observation:
    path = tmp_path / "app.js"

    file = File(
        path=path,
        relative_path="app.js",
        file_type="javascript",
        size=0,
    )

    return Observation(
        source=file,
        kind=ReferenceKind.DOM_SELECTOR,
        value=value,
        confidence=confidence,
    )


def test_css_selector_is_definitely_used_by_js_dom_selector(
    tmp_path: Path,
):
    observation = make_dom_selector_observation(
        tmp_path,
        ".card",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        ".card",
        [observation],
    )

    assert result.state is UsageState.DEFINITELY_USED
    assert result.evidence == (observation,)
    assert result.matched_files == (observation.source,)


def test_unrelated_js_dom_selector_does_not_match(
    tmp_path: Path,
):
    observation = make_dom_selector_observation(
        tmp_path,
        ".other",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        ".card",
        [observation],
    )

    assert result.state is UsageState.STATICALLY_UNUSED
    assert result.evidence == ()
    assert result.matched_files == ()


def test_unknown_js_dom_selector_does_not_prove_specific_css_usage(
    tmp_path: Path,
):
    observation = make_dom_selector_observation(
        tmp_path,
        ".card",
        Confidence.UNKNOWN,
    )

    result = analyze_selector_usage(
        ".card",
        [observation],
    )

    assert result.state is UsageState.UNKNOWN


def test_js_dom_selector_evidence_is_combined_with_class_evidence(
    tmp_path: Path,
):
    class_observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.CERTAIN,
    )

    js_observation = make_dom_selector_observation(
        tmp_path,
        ".card",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        ".card",
        [class_observation, js_observation],
    )

    assert result.state is UsageState.DEFINITELY_USED
    assert result.evidence == (
        class_observation,
        js_observation,
    )
    assert result.matched_files == (
        class_observation.source,
        js_observation.source,
    )


def test_js_dom_selector_confidence_is_preserved_with_class_evidence(
    tmp_path: Path,
):
    class_observation = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.HIGH,
    )

    js_observation = make_dom_selector_observation(
        tmp_path,
        ".card",
        Confidence.CERTAIN,
    )

    result = analyze_selector_usage(
        ".card",
        [class_observation, js_observation],
    )

    assert result.state is UsageState.DEFINITELY_USED
    assert result.evidence == (
        class_observation,
        js_observation,
    )


def dynamic_class(tmp_path: Path, value: str) -> Observation:
    return make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        value,
        Confidence.UNKNOWN,
    )


def test_unconstrained_dynamic_class_blocks_statically_unused(
    tmp_path: Path,
):
    observation = dynamic_class(tmp_path, "")

    result = analyze_selector_usage(
        ".card",
        [observation],
        dynamic_evidence=DynamicEvidence.from_observations(
            [observation],
        ),
    )

    assert result.state is UsageState.UNKNOWN
    assert result.dynamic_evidence == (observation,)
    assert result.evidence == (observation,)


def test_dynamic_prefix_makes_matching_selector_possibly_used(
    tmp_path: Path,
):
    observation = dynamic_class(tmp_path, "btn-<?= $size ?>")
    evidence = DynamicEvidence.from_observations([observation])

    matching = analyze_selector_usage(
        ".btn-large",
        [observation],
        dynamic_evidence=evidence,
    )
    other = analyze_selector_usage(
        ".card",
        [observation],
        dynamic_evidence=evidence,
    )

    assert matching.state is UsageState.POSSIBLY_USED
    assert other.state is UsageState.STATICALLY_UNUSED
    assert other.dynamic_evidence == ()


def test_dynamic_id_makes_matching_id_selector_possibly_used(
    tmp_path: Path,
):
    observation = make_observation(
        tmp_path,
        ReferenceKind.ID,
        "item-<?= $n ?>",
        Confidence.UNKNOWN,
    )

    result = analyze_selector_usage(
        "#item-1",
        [observation],
        dynamic_evidence=DynamicEvidence.from_observations(
            [observation],
        ),
    )

    assert result.state is UsageState.POSSIBLY_USED


def test_dynamic_class_does_not_affect_id_selectors(tmp_path: Path):
    observation = dynamic_class(tmp_path, "")

    result = analyze_selector_usage(
        "#hero",
        [observation],
        dynamic_evidence=DynamicEvidence.from_observations(
            [observation],
        ),
    )

    assert result.state is UsageState.STATICALLY_UNUSED


def test_static_evidence_still_wins_over_dynamic_evidence(
    tmp_path: Path,
):
    static = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.CERTAIN,
    )
    dynamic = dynamic_class(tmp_path, "")

    result = analyze_selector_usage(
        ".card",
        [static, dynamic],
        dynamic_evidence=DynamicEvidence.from_observations(
            [static, dynamic],
        ),
    )

    assert result.state is UsageState.DEFINITELY_USED
    assert result.dynamic_evidence == ()


def test_element_selector_is_not_affected_by_dynamic_classes(
    tmp_path: Path,
):
    observation = dynamic_class(tmp_path, "")

    result = analyze_selector_usage(
        "button",
        [observation],
        {},
        dynamic_evidence=DynamicEvidence.from_observations(
            [observation],
        ),
    )

    assert result.state is UsageState.STATICALLY_UNUSED


def test_complex_selector_with_dynamic_component_is_not_unused(
    tmp_path: Path,
):
    observation = dynamic_class(tmp_path, "")

    with_dynamic = analyze_selector_usage(
        ".card .title",
        [observation],
        {},
        dynamic_evidence=DynamicEvidence.from_observations(
            [observation],
        ),
    )
    without_dynamic = analyze_selector_usage(
        ".card .title",
        [],
        {},
    )

    assert with_dynamic.state is UsageState.UNKNOWN
    assert without_dynamic.state is UsageState.STATICALLY_UNUSED

def test_string_token_makes_class_possibly_used(tmp_path: Path):
    source = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "x",
        Confidence.LOW,
    ).source
    index = StringTokenIndex()
    index.add_text(source, "el.className = 'card active';", "js")

    used = analyze_selector_usage(
        ".card",
        [],
        string_tokens=index,
    )
    missing = analyze_selector_usage(
        ".other",
        [],
        string_tokens=index,
    )

    assert used.state is UsageState.POSSIBLY_USED
    assert used.evidence[0].confidence is Confidence.LOW
    assert used.matched_files == (source,)
    assert missing.state is UsageState.STATICALLY_UNUSED


def test_string_token_does_not_affect_id_selectors(tmp_path: Path):
    source = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "x",
        Confidence.LOW,
    ).source
    index = StringTokenIndex()
    index.add_text(source, "x = 'hero';", "js")

    result = analyze_selector_usage(
        "#hero",
        [],
        string_tokens=index,
    )

    assert result.state is UsageState.STATICALLY_UNUSED


def test_static_evidence_beats_string_token(tmp_path: Path):
    static = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "card",
        Confidence.CERTAIN,
    )
    index = StringTokenIndex()
    index.add_text(static.source, "x = 'card';", "js")

    result = analyze_selector_usage(
        ".card",
        [static],
        string_tokens=index,
    )

    assert result.state is UsageState.DEFINITELY_USED


def test_string_token_beats_unknown_dynamic_evidence(tmp_path: Path):
    dynamic = make_observation(
        tmp_path,
        ReferenceKind.CLASS,
        "",
        Confidence.UNKNOWN,
    )
    index = StringTokenIndex()
    index.add_text(dynamic.source, "x = 'card';", "js")

    result = analyze_selector_usage(
        ".card",
        [dynamic],
        string_tokens=index,
    )

    assert result.state is UsageState.POSSIBLY_USED

def test_required_names_ignores_groups_and_attributes():
    assert _required_names(".a.b > #c .d") == [
        (ReferenceKind.CLASS, "a"),
        (ReferenceKind.CLASS, "b"),
        (ReferenceKind.ID, "c"),
        (ReferenceKind.CLASS, "d"),
    ]
    assert _required_names(
        ".a:not(.b) [class~=x] :is(.c, #d)"
    ) == [(ReferenceKind.CLASS, "a")]


def test_document_level_detection():
    assert _is_document_level("body")
    assert _is_document_level("html")
    assert _is_document_level("html body")
    assert _is_document_level(":root")
    assert _is_document_level("body:hover")

    assert not _is_document_level("body .x")
    assert not _is_document_level(".x")
    assert not _is_document_level("ul li")
    assert not _is_document_level("")


def test_body_selector_is_never_statically_unused():
    body = analyze_selector_usage("body", [], {})
    nested = analyze_selector_usage("html body", [], {})
    other = analyze_selector_usage("div", [], {})

    assert body.state is UsageState.POSSIBLY_USED
    assert nested.state is UsageState.POSSIBLY_USED
    assert other.state is UsageState.STATICALLY_UNUSED


def test_complex_selector_with_every_class_used_separately(
    tmp_path: Path,
):
    observations = [
        make_observation(
            tmp_path,
            ReferenceKind.CLASS,
            "menu",
            Confidence.CERTAIN,
        ),
        make_observation(
            tmp_path,
            ReferenceKind.CLASS,
            "item",
            Confidence.CERTAIN,
        ),
    ]

    descendant = analyze_selector_usage(
        ".menu .item",
        observations,
        {},
    )
    child = analyze_selector_usage(
        ".menu > .item",
        observations,
        {},
    )

    assert descendant.state is UsageState.POSSIBLY_USED
    assert len(descendant.evidence) == 2
    assert child.state is UsageState.POSSIBLY_USED


def test_complex_selector_with_one_unused_class_is_unused(
    tmp_path: Path,
):
    observations = [
        make_observation(
            tmp_path,
            ReferenceKind.CLASS,
            "menu",
            Confidence.CERTAIN,
        ),
    ]

    result = analyze_selector_usage(
        ".menu .ghost",
        observations,
        {},
    )

    assert result.state is UsageState.STATICALLY_UNUSED
