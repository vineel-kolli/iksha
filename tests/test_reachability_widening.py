from pathlib import Path

from iksha.analysis.reachability import ReachabilityAnalyzer
from iksha.domain.file import File
from iksha.domain.reference import (
    Reference,
    ReferenceKind,
    ResolutionStatus,
)
from iksha.domain.states import Confidence, ReachabilityState
from iksha.graph.dependency import DependencyGraph
from iksha.parsing.result import Observation


def make_file(name: str) -> File:
    return File(
        path=Path(name),
        relative_path=name,
        file_type=Path(name).suffix.lstrip("."),
    )


def link(graph: DependencyGraph, source: File, target: File) -> None:
    graph.add(
        source=source,
        target=target,
        observation=Observation(
            source=source,
            kind=ReferenceKind.INCLUDE,
            value=target.relative_path,
            confidence=Confidence.CERTAIN,
        ),
    )


def dynamic(
    source: File,
    kind: ReferenceKind,
    status: ResolutionStatus = ResolutionStatus.DYNAMIC,
) -> Reference:
    return Reference(
        source=source,
        kind=kind,
        raw_target="$x",
        status=status,
    )


def classify(graph, entry, files, references):
    result = ReachabilityAnalyzer(graph).analyze(
        entry_points=(entry,),
        files=files,
        references=references,
    )

    return {file.relative_path: result.state_for(file) for file in files}


def test_dynamic_stylesheet_makes_css_potentially_reachable():
    index = make_file("index.php")
    css = make_file("theme.css")
    other_php = make_file("other.php")

    states = classify(
        DependencyGraph(),
        index,
        [index, css, other_php],
        [dynamic(index, ReferenceKind.STYLESHEET)],
    )

    assert states["index.php"] is ReachabilityState.REACHABLE
    assert states["theme.css"] is ReachabilityState.POTENTIALLY_REACHABLE
    assert states["other.php"] is ReachabilityState.UNREACHABLE


def test_dynamic_script_only_widens_javascript():
    index = make_file("index.php")
    script = make_file("app.js")
    css = make_file("theme.css")

    states = classify(
        DependencyGraph(),
        index,
        [index, script, css],
        [dynamic(index, ReferenceKind.SCRIPT)],
    )

    assert states["app.js"] is ReachabilityState.POTENTIALLY_REACHABLE
    assert states["theme.css"] is ReachabilityState.UNREACHABLE


def test_ambiguous_include_widens_like_dynamic():
    index = make_file("index.php")
    page = make_file("page.php")

    states = classify(
        DependencyGraph(),
        index,
        [index, page],
        [
            dynamic(
                index,
                ReferenceKind.INCLUDE,
                ResolutionStatus.AMBIGUOUS,
            )
        ],
    )

    assert states["page.php"] is ReachabilityState.POTENTIALLY_REACHABLE


def test_dynamic_include_can_load_html_but_not_css():
    index = make_file("index.php")
    fragment = make_file("header.html")
    css = make_file("theme.css")

    states = classify(
        DependencyGraph(),
        index,
        [index, fragment, css],
        [dynamic(index, ReferenceKind.INCLUDE)],
    )

    assert states["header.html"] is (
        ReachabilityState.POTENTIALLY_REACHABLE
    )
    assert states["theme.css"] is ReachabilityState.UNREACHABLE


def test_static_dependencies_of_candidates_are_potentially_reachable():
    index = make_file("index.php")
    admin = make_file("admin.php")
    admin_css = make_file("admin.css")
    graph = DependencyGraph()
    link(graph, admin, admin_css)

    states = classify(
        graph,
        index,
        [index, admin, admin_css],
        [dynamic(index, ReferenceKind.INCLUDE)],
    )

    assert states["admin.php"] is ReachabilityState.POTENTIALLY_REACHABLE
    assert states["admin.css"] is ReachabilityState.POTENTIALLY_REACHABLE


def test_dynamic_reference_in_candidate_widens_again():
    index = make_file("index.php")
    admin = make_file("admin.php")
    theme = make_file("theme.css")

    states = classify(
        DependencyGraph(),
        index,
        [index, admin, theme],
        [
            dynamic(index, ReferenceKind.INCLUDE),
            dynamic(admin, ReferenceKind.STYLESHEET),
        ],
    )

    assert states["theme.css"] is ReachabilityState.POTENTIALLY_REACHABLE


def test_dynamic_reference_in_unreachable_file_does_not_widen():
    index = make_file("index.php")
    orphan = make_file("orphan.php")
    theme = make_file("theme.css")

    states = classify(
        DependencyGraph(),
        index,
        [index, orphan, theme],
        [dynamic(orphan, ReferenceKind.STYLESHEET)],
    )

    assert states["orphan.php"] is ReachabilityState.UNREACHABLE
    assert states["theme.css"] is ReachabilityState.UNREACHABLE


def test_statically_reachable_files_stay_reachable():
    index = make_file("index.php")
    header = make_file("header.php")
    graph = DependencyGraph()
    link(graph, index, header)

    states = classify(
        graph,
        index,
        [index, header],
        [dynamic(index, ReferenceKind.INCLUDE)],
    )

    assert states["header.php"] is ReachabilityState.REACHABLE


def test_ambiguous_reference_only_widens_its_candidates():
    index = make_file("index.php")
    first = make_file("a/app.js")
    second = make_file("b/app.js")
    unrelated = make_file("other.js")

    reference = Reference(
        source=index,
        kind=ReferenceKind.SCRIPT,
        raw_target="app.js",
        status=ResolutionStatus.AMBIGUOUS,
        candidates=(first, second),
    )

    states = classify(
        DependencyGraph(),
        index,
        [index, first, second, unrelated],
        [reference],
    )

    assert states["a/app.js"] is ReachabilityState.POTENTIALLY_REACHABLE
    assert states["b/app.js"] is ReachabilityState.POTENTIALLY_REACHABLE
    assert states["other.js"] is ReachabilityState.UNREACHABLE