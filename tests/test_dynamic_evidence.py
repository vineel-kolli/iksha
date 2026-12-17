from pathlib import Path

from iksha.analysis.dynamic_evidence import DynamicEvidence
from iksha.analysis.selector_usage import SelectorUsage
from iksha.domain.file import File
from iksha.domain.reference import (
    Reference,
    ReferenceKind,
    ResolutionStatus,
)
from iksha.domain.states import Confidence, UsageState
from iksha.parsing.result import Observation


def make_file(name: str = "index.php") -> File:
    return File(
        path=Path(name),
        relative_path=name,
        file_type=Path(name).suffix.lstrip("."),
    )


def dynamic(
    kind: ReferenceKind,
    value: str,
    confidence: Confidence = Confidence.UNKNOWN,
) -> Observation:
    return Observation(
        source=make_file(),
        kind=kind,
        value=value,
        confidence=confidence,
    )


def evidence_for(*observations: Observation) -> DynamicEvidence:
    return DynamicEvidence.from_observations(observations)


def test_php_dynamic_class_is_unconstrained():
    evidence = evidence_for(
        dynamic(ReferenceKind.CLASS, "<?= $c ?>"),
    )

    match = evidence.match(ReferenceKind.CLASS, "card")

    assert match is not None
    assert match.state is UsageState.UNKNOWN


def test_js_dynamic_class_with_empty_value_is_unconstrained():
    evidence = evidence_for(dynamic(ReferenceKind.CLASS, ""))

    match = evidence.match(ReferenceKind.CLASS, "anything")

    assert match is not None
    assert match.state is UsageState.UNKNOWN


def test_prefix_constrains_the_names_that_can_match():
    evidence = evidence_for(
        dynamic(ReferenceKind.CLASS, "btn-<?= $size ?>"),
    )

    match = evidence.match(ReferenceKind.CLASS, "btn-large")

    assert match is not None
    assert match.state is UsageState.POSSIBLY_USED
    assert evidence.match(ReferenceKind.CLASS, "card") is None
    assert evidence.match(ReferenceKind.CLASS, "btn") is None


def test_suffix_constrains_the_names_that_can_match():
    evidence = evidence_for(
        dynamic(ReferenceKind.CLASS, "<?= $n ?>-item"),
    )

    match = evidence.match(ReferenceKind.CLASS, "big-item")

    assert match is not None
    assert match.state is UsageState.POSSIBLY_USED
    assert evidence.match(ReferenceKind.CLASS, "item") is None


def test_prefix_and_suffix_must_both_fit():
    evidence = evidence_for(
        dynamic(ReferenceKind.CLASS, "a-<?= $x ?>-b"),
    )

    assert evidence.match(ReferenceKind.CLASS, "a-zz-b") is not None
    assert evidence.match(ReferenceKind.CLASS, "a-b") is None
    assert evidence.match(ReferenceKind.CLASS, "a-zz") is None


def test_unconstrained_entry_wins_over_nothing_but_constrained_is_possible():
    evidence = evidence_for(
        dynamic(ReferenceKind.CLASS, "<?= $c ?>"),
        dynamic(ReferenceKind.CLASS, "btn-<?= $s ?>"),
    )

    constrained = evidence.match(ReferenceKind.CLASS, "btn-x")
    other = evidence.match(ReferenceKind.CLASS, "card")

    assert constrained.state is UsageState.POSSIBLY_USED
    assert other.state is UsageState.UNKNOWN


def test_ids_and_classes_are_tracked_separately():
    evidence = evidence_for(
        dynamic(ReferenceKind.ID, "item-<?= $n ?>"),
    )

    assert evidence.match(ReferenceKind.ID, "item-1") is not None
    assert evidence.match(ReferenceKind.CLASS, "item-1") is None


def test_plain_unknown_value_is_left_to_exact_matching():
    evidence = evidence_for(dynamic(ReferenceKind.CLASS, "card"))

    assert evidence.classes == ()


def test_confident_and_low_observations_are_not_dynamic_evidence():
    evidence = evidence_for(
        dynamic(ReferenceKind.CLASS, "btn-", Confidence.LOW),
        dynamic(ReferenceKind.CLASS, "card", Confidence.CERTAIN),
    )

    assert evidence.classes == ()


def test_unknown_kind_observation_could_set_class_or_id():
    evidence = evidence_for(dynamic(ReferenceKind.UNKNOWN, ""))

    assert evidence.match(ReferenceKind.CLASS, "x") is not None
    assert evidence.match(ReferenceKind.ID, "x") is not None


def test_dynamic_dom_queries_are_not_class_evidence():
    evidence = evidence_for(
        dynamic(ReferenceKind.DOM_SELECTOR, ""),
    )

    assert evidence.classes == ()
    assert evidence.ids == ()


def test_dynamic_stylesheet_loaders_are_recorded():
    source = make_file()

    references = [
        Reference(
            source=source,
            kind=ReferenceKind.STYLESHEET,
            raw_target="<?= $t ?>.css",
            status=ResolutionStatus.DYNAMIC,
        ),
        Reference(
            source=source,
            kind=ReferenceKind.INCLUDE,
            raw_target="$x",
            status=ResolutionStatus.DYNAMIC,
        ),
        Reference(
            source=source,
            kind=ReferenceKind.STYLESHEET,
            raw_target="a.css",
            status=ResolutionStatus.RESOLVED,
        ),
    ]

    evidence = DynamicEvidence.from_observations([], references)

    assert len(evidence.stylesheet_loaders) == 1
    assert evidence.stylesheet_loaders[0] is references[0]


def test_stylesheet_flag_from_selector_usage():
    evidence = DynamicEvidence()
    clean = SelectorUsage(
        selector=".a",
        state=UsageState.STATICALLY_UNUSED,
    )
    affected = SelectorUsage(
        selector=".b",
        state=UsageState.UNKNOWN,
        dynamic_evidence=(dynamic(ReferenceKind.CLASS, ""),),
    )

    assert evidence.stylesheet_has_dynamic_evidence([clean]) is False
    assert evidence.stylesheet_has_dynamic_evidence(
        [clean, affected],
    ) is True


def test_stylesheet_flag_from_dynamic_loader():
    reference = Reference(
        source=make_file(),
        kind=ReferenceKind.IMPORT,
        raw_target="$x",
        status=ResolutionStatus.DYNAMIC,
    )

    evidence = DynamicEvidence.from_observations([], [reference])

    assert evidence.stylesheet_has_dynamic_evidence([]) is True
