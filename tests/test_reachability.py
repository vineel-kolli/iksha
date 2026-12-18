from pathlib import Path

from iksha.analysis.reachability import ReachabilityAnalyzer
from iksha.domain.file import File
from iksha.domain.states import ReachabilityState
from iksha.graph.dependency import DependencyGraph
from iksha.parsing.result import Observation

from iksha.domain.reference import (
    Reference,
    ReferenceKind,
    ResolutionStatus,
    ResolutionStrategy,
)


def make_file(
    relative_path: str,
) -> File:
    """Create a test File."""

    return File(
        path=Path(relative_path),
        relative_path=relative_path,
        file_type=Path(relative_path).suffix.lstrip("."),
    )


def make_observation(
    source: File,
) -> Observation:
    """Create a minimal dependency observation."""

    return Observation(
        source=source,
        kind=ReferenceKind.IMPORT,
        value="dependency",
    )


def test_reachability_includes_entry_points() -> None:
    entry = make_file("index.php")

    graph = DependencyGraph()
    analyzer = ReachabilityAnalyzer(graph)

    result = analyzer.analyze(
        entry_points=(entry,),
        files=[entry],
    )

    assert result.state_for(entry) is ReachabilityState.REACHABLE


def test_reachability_follows_dependency_edges() -> None:
    entry = make_file("index.php")
    header = make_file("header.php")
    config = make_file("config.php")

    graph = DependencyGraph()

    graph.add(
        source=entry,
        target=header,
        observation=make_observation(entry),
    )

    graph.add(
        source=header,
        target=config,
        observation=make_observation(header),
    )

    analyzer = ReachabilityAnalyzer(graph)

    result = analyzer.analyze(
        entry_points=(entry,),
        files=[
            entry,
            header,
            config,
        ],
    )

    assert result.state_for(entry) is ReachabilityState.REACHABLE
    assert result.state_for(header) is ReachabilityState.REACHABLE
    assert result.state_for(config) is ReachabilityState.REACHABLE


def test_reachability_marks_disconnected_files_unreachable() -> None:
    entry = make_file("index.php")
    used = make_file("used.php")
    unused = make_file("unused.php")

    graph = DependencyGraph()

    graph.add(
        source=entry,
        target=used,
        observation=make_observation(entry),
    )

    analyzer = ReachabilityAnalyzer(graph)

    result = analyzer.analyze(
        entry_points=(entry,),
        files=[
            entry,
            used,
            unused,
        ],
    )

    assert result.state_for(used) is ReachabilityState.REACHABLE
    assert result.state_for(unused) is ReachabilityState.UNREACHABLE


def test_reachability_supports_multiple_entry_points() -> None:
    first = make_file("index.php")
    second = make_file("admin.php")
    first_dep = make_file("layout.php")
    second_dep = make_file("admin-layout.php")

    graph = DependencyGraph()

    graph.add(
        source=first,
        target=first_dep,
        observation=make_observation(first),
    )

    graph.add(
        source=second,
        target=second_dep,
        observation=make_observation(second),
    )

    analyzer = ReachabilityAnalyzer(graph)

    result = analyzer.analyze(
        entry_points=(first, second),
        files=[
            first,
            second,
            first_dep,
            second_dep,
        ],
    )

    assert result.state_for(first) is ReachabilityState.REACHABLE
    assert result.state_for(second) is ReachabilityState.REACHABLE
    assert result.state_for(first_dep) is ReachabilityState.REACHABLE
    assert result.state_for(second_dep) is ReachabilityState.REACHABLE


def test_is_reachable_returns_expected_result() -> None:
    entry = make_file("index.php")
    dependency = make_file("header.php")
    disconnected = make_file("unused.php")

    graph = DependencyGraph()

    graph.add(
        source=entry,
        target=dependency,
        observation=make_observation(entry),
    )

    analyzer = ReachabilityAnalyzer(graph)

    assert analyzer.is_reachable(
        dependency,
        [entry],
    ) is True

    assert analyzer.is_reachable(
        disconnected,
        [entry],
    ) is False


def test_analyze_preserves_deterministic_file_order() -> None:
    first = make_file("z.php")
    second = make_file("a.php")

    graph = DependencyGraph()

    analyzer = ReachabilityAnalyzer(graph)

    result = analyzer.analyze(
        entry_points=(first,),
        files=[
            first,
            second,
        ],
    )

    assert [
        item.file.relative_path
        for item in result.files
    ] == [
        "a.php",
        "z.php",
    ]


def test_analyze_marks_files_unknown_without_entry_points() -> None:
    first = make_file("index.php")
    second = make_file("style.css")

    graph = DependencyGraph()
    analyzer = ReachabilityAnalyzer(graph)

    result = analyzer.analyze(
        entry_points=(),
        files=[
            first,
            second,
        ],
    )

    assert result.state_for(first) is ReachabilityState.UNKNOWN
    assert result.state_for(second) is ReachabilityState.UNKNOWN


def test_dynamic_include_from_reachable_entry_makes_php_candidates_potential() -> None:
    entry = make_file("index.php")
    template = make_file("templates/dashboard.php")
    unrelated_css = make_file("assets/site.css")

    dynamic_reference = Reference(
        source=entry,
        kind=ReferenceKind.INCLUDE,
        raw_target="$template",
        resolved=False,
        resolution=ResolutionStrategy.DYNAMIC,
        status=ResolutionStatus.DYNAMIC,
    )

    analyzer = ReachabilityAnalyzer(DependencyGraph())

    result = analyzer.analyze(
        entry_points=(entry,),
        files=[entry, template, unrelated_css],
        references=[dynamic_reference],
    )

    assert result.state_for(entry) is ReachabilityState.REACHABLE
    assert result.state_for(template) is ReachabilityState.POTENTIALLY_REACHABLE
    assert result.state_for(unrelated_css) is ReachabilityState.UNREACHABLE


def test_dynamic_include_from_unreachable_source_does_not_spread_uncertainty() -> None:
    entry = make_file("index.php")
    disconnected = make_file("legacy.php")
    unrelated = make_file("orphan.php")

    dynamic_reference = Reference(
        source=disconnected,
        kind=ReferenceKind.INCLUDE,
        raw_target="$template",
        resolved=False,
        resolution=ResolutionStrategy.DYNAMIC,
        status=ResolutionStatus.DYNAMIC,
    )

    analyzer = ReachabilityAnalyzer(DependencyGraph())

    result = analyzer.analyze(
        entry_points=(entry,),
        files=[entry, disconnected, unrelated],
        references=[dynamic_reference],
    )

    assert result.state_for(entry) is ReachabilityState.REACHABLE
    assert result.state_for(disconnected) is ReachabilityState.UNREACHABLE
    assert result.state_for(unrelated) is ReachabilityState.UNREACHABLE


def test_dynamic_references_do_not_change_unknown_without_entry_points() -> None:
    entry = make_file("index.php")
    template = make_file("templates/dashboard.php")

    dynamic_reference = Reference(
        source=entry,
        kind=ReferenceKind.INCLUDE,
        raw_target="$template",
        resolved=False,
        resolution=ResolutionStrategy.DYNAMIC,
        status=ResolutionStatus.DYNAMIC,
    )

    analyzer = ReachabilityAnalyzer(DependencyGraph())

    result = analyzer.analyze(
        entry_points=(),
        files=[entry, template],
        references=[dynamic_reference],
    )

    assert result.state_for(entry) is ReachabilityState.UNKNOWN
    assert result.state_for(template) is ReachabilityState.UNKNOWN



def test_guessed_entry_points_never_prove_unreachable() -> None:
    entry = make_file("index.php")
    other = make_file("admin.php")

    result = ReachabilityAnalyzer(
        DependencyGraph(),
    ).analyze(
        entry_points=(entry,),
        files=[entry, other],
        entry_points_guessed=True,
    )

    assert result.entry_points_guessed is True
    assert result.state_for(entry) is ReachabilityState.REACHABLE
    assert result.state_for(other) is ReachabilityState.UNKNOWN
    assert result.unreachable_files == ()