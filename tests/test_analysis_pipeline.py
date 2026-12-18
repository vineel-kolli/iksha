from pathlib import Path

from iksha.analysis.factory import create_analysis_pipeline
from iksha.analysis.pipeline import AnalysisPipeline
from iksha.config.loader import load_config
from iksha.domain.project import Project
from iksha.domain.reference import ReferenceKind, ResolutionStatus
from iksha.inventory.project_inventory import ProjectInventory
from iksha.parsing.php import PHPParser
from iksha.parsing.registry import ParserRegistry
from iksha.source.loader import SourceLoader
from iksha.domain.states import ReachabilityState, UsageState, Confidence


def create_project(tmp_path: Path) -> Project:
    """Create a project containing a simple PHP dependency."""

    (tmp_path / "index.php").write_text(
        '<?php include "header.php"; ?>',
        encoding="utf-8",
    )

    (tmp_path / "header.php").write_text(
        "<?php echo 1; ?>",
        encoding="utf-8",
    )

    return ProjectInventory(
        tmp_path,
    ).scan()


def make_pipeline(
    project: Project,
    *,
    source_loader: SourceLoader | None = None,
) -> AnalysisPipeline:
    return create_analysis_pipeline(
        project,
        source_loader=source_loader,
    )


def test_pipeline_builds_php_dependency_graph(
    tmp_path: Path,
) -> None:
    project = create_project(
        tmp_path,
    )

    pipeline = make_pipeline(
        project,
    )

    result = pipeline.run()

    index_file = project.get_by_relative_path(
        "index.php",
    )
    header_file = project.get_by_relative_path(
        "header.php",
    )

    assert index_file is not None
    assert header_file is not None

    edges = list(
        result.graph.edges()
    )

    assert len(edges) == 1
    assert edges[0].source is index_file
    assert edges[0].target is header_file


def test_pipeline_resolves_nested_relative_reference(
    tmp_path: Path,
) -> None:
    (tmp_path / "pages").mkdir()
    (tmp_path / "includes").mkdir()

    (tmp_path / "pages" / "index.php").write_text(
        '<?php include "../includes/header.php"; ?>',
        encoding="utf-8",
    )

    (tmp_path / "includes" / "header.php").write_text(
        "<?php echo 1; ?>",
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    pipeline = make_pipeline(
        project,
    )

    result = pipeline.run()

    page_file = project.get_by_relative_path(
        "pages/index.php",
    )
    header_file = project.get_by_relative_path(
        "includes/header.php",
    )

    assert page_file is not None
    assert header_file is not None

    edges = list(
        result.graph.edges()
    )

    assert len(edges) == 1
    assert edges[0].source is page_file
    assert edges[0].target is header_file


def test_pipeline_preserves_authoritative_file_objects(
    tmp_path: Path,
) -> None:
    project = create_project(
        tmp_path,
    )

    pipeline = make_pipeline(
        project,
    )

    result = pipeline.run()

    index_file = project.get_by_relative_path(
        "index.php",
    )
    header_file = project.get_by_relative_path(
        "header.php",
    )

    assert index_file is not None
    assert header_file is not None

    reference = result.references[0]

    assert reference.source is index_file
    assert reference.target is header_file


def test_pipeline_collects_unresolved_references(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        '<?php include "missing.php"; ?>',
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    pipeline = make_pipeline(
        project,
    )

    result = pipeline.run()

    assert len(result.unresolved) == 1
    assert result.unresolved[0].observation.kind in {
        ReferenceKind.INCLUDE,
        ReferenceKind.REQUIRE,
    }

    assert result.unresolved[0].target is None


def test_pipeline_does_not_create_edges_for_dynamic_paths(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        '<?php include $template; ?>',
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    pipeline = make_pipeline(
        project,
    )

    result = pipeline.run()

    assert list(
        result.graph.edges()
    ) == []


def test_pipeline_ignores_unsupported_file_types(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        '<?php include "header.php"; ?>',
        encoding="utf-8",
    )

    (tmp_path / "header.php").write_text(
        "<?php echo 1; ?>",
        encoding="utf-8",
    )

    (tmp_path / "README.txt").write_text(
        "documentation",
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    pipeline = make_pipeline(
        project,
    )

    result = pipeline.run()

    assert len(result.references) == 1
    assert len(result.graph.edges()) == 1
        # The only allowed diagnostic is the guessed-entry-point warning.
    assert [
        diagnostic
        for diagnostic in result.diagnostics
        if "guessed" not in diagnostic.message
    ] == []


def test_pipeline_is_repeatable(
    tmp_path: Path,
) -> None:
    project = create_project(
        tmp_path,
    )

    pipeline = make_pipeline(
        project,
    )

    first = pipeline.run()
    second = pipeline.run()

    assert first.observations == second.observations
    assert first.references == second.references
    assert first.unresolved == second.unresolved
    assert list(first.graph.edges()) == list(
        second.graph.edges()
    )
    assert first.diagnostics == second.diagnostics


def test_pipeline_records_resolved_config(
    tmp_path: Path,
) -> None:
    project = create_project(
        tmp_path,
    )

    loaded = load_config(
        tmp_path,
        cli_overrides={
            "maxFileSizeMB": 7,
        },
    )

    pipeline = create_analysis_pipeline(
        project,
        config=loaded.config,
    )

    result = pipeline.run()

    assert result.config == loaded.config
    assert result.config.max_file_size_mb == 7
        # The only allowed diagnostic is the guessed-entry-point warning.
    assert [
        diagnostic
        for diagnostic in result.diagnostics
        if "guessed" not in diagnostic.message
    ] == []


def test_pipeline_keeps_html_observations_without_php_unresolved(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text(
        '<link rel="stylesheet" href="css/main.css">',
        encoding="utf-8",
    )

    (tmp_path / "css").mkdir()

    (tmp_path / "css" / "main.css").write_text(
        "body {}",
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    pipeline = make_pipeline(
        project,
    )

    result = pipeline.run()

    assert any(
        observation.kind
        is ReferenceKind.STYLESHEET
        for observation in result.observations
    )

    assert not any(
        unresolved.observation.kind
        in {
            ReferenceKind.INCLUDE,
            ReferenceKind.REQUIRE,
        }
        for unresolved in result.unresolved
    )


def test_pipeline_warns_when_source_is_truncated(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        '<?php include "header.php"; ?>',
        encoding="utf-8",
    )

    (tmp_path / "header.php").write_text(
        "<?php echo 1; ?>",
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    registry = ParserRegistry()
    registry.register(
        "php",
        PHPParser(),
    )

    source_loader = SourceLoader(
        max_file_size_mb=1 / (1024 * 1024),
    )

    pipeline = create_analysis_pipeline(
        project,
        parser_registry=registry,
        source_loader=source_loader,
    )

    result = pipeline.run()

    assert any(
        diagnostic.severity == "warning"
        and "truncated" in diagnostic.message.lower()
        for diagnostic in result.diagnostics
    )


def test_pipeline_records_reachability_for_configured_entry_points(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        '<?php include "header.php"; ?>',
        encoding="utf-8",
    )

    (tmp_path / "header.php").write_text(
        "<?php echo 1; ?>",
        encoding="utf-8",
    )

    (tmp_path / "unused.php").write_text(
        "<?php echo 2; ?>",
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    loaded = load_config(
        tmp_path,
        cli_overrides={
            "entryPoints": [
                "index.php",
            ],
        },
    )

    pipeline = create_analysis_pipeline(
        project,
        config=loaded.config,
    )

    result = pipeline.run()

    assert result.reachability is not None

    index_file = project.get_by_relative_path(
        "index.php",
    )
    header_file = project.get_by_relative_path(
        "header.php",
    )
    unused_file = project.get_by_relative_path(
        "unused.php",
    )

    assert index_file is not None
    assert header_file is not None
    assert unused_file is not None

    assert result.reachability.state_for(
        index_file,
    ) is ReachabilityState.REACHABLE

    assert result.reachability.state_for(
        header_file,
    ) is ReachabilityState.REACHABLE

    assert result.reachability.state_for(
        unused_file,
    ) is ReachabilityState.UNREACHABLE


def test_pipeline_marks_php_candidates_potentially_reachable_for_dynamic_include(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        "<?php include $template; ?>",
        encoding="utf-8",
    )

    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "dashboard.php").write_text(
        "<?php echo 1; ?>",
        encoding="utf-8",
    )

    (tmp_path / "orphan.php").write_text(
        "<?php echo 2; ?>",
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    loaded = load_config(
        tmp_path,
        cli_overrides={
            "entryPoints": [
                "index.php",
            ],
        },
    )

    pipeline = create_analysis_pipeline(
        project,
        config=loaded.config,
    )

    result = pipeline.run()

    assert result.reachability is not None

    index_file = project.get_by_relative_path("index.php")
    dashboard_file = project.get_by_relative_path(
        "templates/dashboard.php",
    )
    orphan_file = project.get_by_relative_path("orphan.php")

    assert index_file is not None
    assert dashboard_file is not None
    assert orphan_file is not None

    assert result.reachability.state_for(
        index_file,
    ) is ReachabilityState.REACHABLE

    assert result.reachability.state_for(
        dashboard_file,
    ) is ReachabilityState.POTENTIALLY_REACHABLE

    assert result.reachability.state_for(
        orphan_file,
    ) is ReachabilityState.POTENTIALLY_REACHABLE

    assert list(result.graph.edges()) == []

def test_pipeline_guesses_entry_points_and_never_proves_unreachable(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        "<?php echo 1; ?>",
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        "body {}",
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    pipeline = create_analysis_pipeline(
        project,
    )

    result = pipeline.run()

    assert result.reachability is not None
    assert result.reachability.entry_points_guessed is True

    index_file = project.get_by_relative_path("index.php")
    css_file = project.get_by_relative_path("style.css")

    assert index_file is not None
    assert css_file is not None

    assert result.reachability.entry_points == (index_file,)
    assert result.reachability.state_for(
        index_file,
    ) is ReachabilityState.REACHABLE

    # Not reached from the guessed entry point, but never "dead".
    assert result.reachability.state_for(
        css_file,
    ) is ReachabilityState.UNKNOWN

    assert any(
        "guessed index.php" in diagnostic.message
        for diagnostic in result.diagnostics
    )

def test_pipeline_correlates_css_selector_with_html_class_usage(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text(
        '<div class="card"></div>',
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        ".card { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    pipeline = make_pipeline(
        project,
    )

    result = pipeline.run()

    css_file = project.get_by_relative_path(
        "style.css",
    )

    assert css_file is not None

    usages = result.selector_usage.usages_for(
        css_file,
    )

    assert len(usages) == 1
    assert usages[0].selector == ".card"
    assert usages[0].state.value == "definitely_used"
    assert len(usages[0].evidence) == 1
    assert usages[0].evidence[0].kind is ReferenceKind.CLASS
    assert usages[0].evidence[0].value == "card"
def test_pipeline_retains_parsed_html_documents(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text(
        '<main><div id="hero" class="card"></div></main>',
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    pipeline = make_pipeline(
        project,
    )

    result = pipeline.run()

    html_file = project.get_by_relative_path(
        "index.html",
    )

    assert html_file is not None
    assert html_file in result.html_documents

    document = result.html_documents[html_file]
    elements = document.all_elements()

    assert [element.tag for element in elements] == [
        "main",
        "div",
    ]

    assert elements[1].element_id == "hero"
    assert elements[1].classes == frozenset({"card"})
    assert elements[1].parent is elements[0]
def test_pipeline_correlates_css_selector_with_html_dom(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text(
        '<main><div class="card"></div></main>',
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        ".card { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    pipeline = make_pipeline(
        project,
    )

    result = pipeline.run()

    css_file = project.get_by_relative_path(
        "style.css",
    )

    html_file = project.get_by_relative_path(
        "index.html",
    )

    assert css_file is not None
    assert html_file is not None
    assert html_file in result.html_documents

    document = result.html_documents[html_file]
    elements = document.all_elements()

    assert len(elements) == 2
    assert elements[1].tag == "div"
    assert elements[1].classes == frozenset({"card"})
    assert len(elements) == 2
    assert elements[1].tag == "div"
    assert elements[1].classes == frozenset({"card"})

    usages = result.selector_usage.usages_for(
        css_file,
    )

    assert len(usages) == 1

    usage = usages[0]

    assert usage.selector == ".card"
    assert usage.state.value == "definitely_used"
    assert len(usage.semantic_matches) == 1
    assert usage.semantic_matches[0].source is html_file
    assert usage.semantic_matches[0].element_tag == "div"
    assert usage.semantic_matches[0].element_classes == ("card",)
    assert usage.matched_files == (html_file,)


def test_pipeline_does_not_mark_selector_unused_when_html_is_truncated(
    tmp_path: Path,
) -> None:
    html_prefix = '<main><div class="other"></div>'
    html_tail = '<div class="card"></div></main>'
    html = html_prefix + html_tail

    (tmp_path / "index.html").write_text(
        html,
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        ".card { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    max_file_size_mb = (
        len(html_prefix.encode("utf-8"))
        / (1024 * 1024)
    )

    pipeline = make_pipeline(
        project,
        source_loader=SourceLoader(
            max_file_size_mb=max_file_size_mb,
        ),
    )

    result = pipeline.run()

    css_file = project.get_by_relative_path(
        "style.css",
    )

    html_file = project.get_by_relative_path(
        "index.html",
    )

    assert css_file is not None
    assert html_file is not None

    assert any(
        diagnostic.severity == "warning"
        and "truncated" in diagnostic.message.lower()
        and diagnostic.source is html_file
        for diagnostic in result.diagnostics
    )

    usages = result.selector_usage.usages_for(
        css_file,
    )

    assert len(usages) == 1
    assert usages[0].selector == ".card"
    assert usages[0].state is UsageState.UNKNOWN


def test_pipeline_keeps_selector_usage_found_before_html_truncation(
    tmp_path: Path,
) -> None:
    html_prefix = '<main><div class="card"></div>'
    html_tail = '<div class="other"></div></main>'
    html = html_prefix + html_tail

    (tmp_path / "index.html").write_text(
        html,
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        ".card { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(
        tmp_path,
    ).scan()

    max_file_size_mb = (
        len(html_prefix.encode("utf-8"))
        / (1024 * 1024)
    )

    pipeline = make_pipeline(
        project,
        source_loader=SourceLoader(
            max_file_size_mb=max_file_size_mb,
        ),
    )

    result = pipeline.run()

    css_file = project.get_by_relative_path(
        "style.css",
    )

    html_file = project.get_by_relative_path(
        "index.html",
    )

    assert css_file is not None
    assert html_file is not None

    assert any(
        diagnostic.severity == "warning"
        and "truncated" in diagnostic.message.lower()
        and diagnostic.source is html_file
        for diagnostic in result.diagnostics
    )

    usages = result.selector_usage.usages_for(
        css_file,
    )

    assert len(usages) == 1

    usage = usages[0]

    assert usage.selector == ".card"
    assert usage.state is UsageState.DEFINITELY_USED
    assert usage.matched_files == (html_file,)


def test_pipeline_correlates_css_selector_with_javascript_dom_selector(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.js").write_text(
        'document.querySelector(".card");',
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        ".card { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    pipeline = make_pipeline(project)

    result = pipeline.run()

    css_file = project.get_by_relative_path("style.css")
    js_file = project.get_by_relative_path("app.js")

    assert css_file is not None
    assert js_file is not None

    usages = result.selector_usage.usages_for(css_file)

    assert len(usages) == 1

    usage = usages[0]

    assert usage.selector == ".card"
    assert usage.state is UsageState.DEFINITELY_USED
    assert any(
        evidence.kind is ReferenceKind.DOM_SELECTOR
        and evidence.source is js_file
        and evidence.value == ".card"
        for evidence in usage.evidence
    )


def test_pipeline_correlates_css_selector_with_php_template_usage(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        '<div class="card">Product</div>',
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        ".card { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    pipeline = make_pipeline(project)

    result = pipeline.run()

    css_file = project.get_by_relative_path("style.css")
    php_file = project.get_by_relative_path("index.php")

    assert css_file is not None
    assert php_file is not None

    usages = result.selector_usage.usages_for(css_file)

    assert len(usages) == 1
    assert usages[0].selector == ".card"
    assert usages[0].state is UsageState.DEFINITELY_USED
    assert php_file in usages[0].matched_files



def test_pipeline_preserves_php_dependencies_and_template_usage(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        '<?php require "header.php"; ?>\n'
        '<div class="card">Product</div>',
        encoding="utf-8",
    )

    (tmp_path / "header.php").write_text(
        "<header>Site</header>",
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        ".card { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    pipeline = make_pipeline(project)

    result = pipeline.run()

    css_file = project.get_by_relative_path("style.css")
    php_file = project.get_by_relative_path("index.php")
    header_file = project.get_by_relative_path("header.php")

    assert css_file is not None
    assert php_file is not None
    assert header_file is not None

    usages = result.selector_usage.usages_for(css_file)

    assert len(usages) == 1
    assert usages[0].selector == ".card"
    assert usages[0].state is UsageState.DEFINITELY_USED
    assert php_file in usages[0].matched_files

    assert any(
        reference.source is php_file
        and reference.target is header_file
        and reference.resolved
        for reference in result.references
    )


def test_pipeline_treats_php_string_class_as_possible_usage_only(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        '<?php $template = \'<div class="card">Product</div>\'; ?>',
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        ".card { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    pipeline = make_pipeline(project)

    result = pipeline.run()

    css_file = project.get_by_relative_path("style.css")
    php_file = project.get_by_relative_path("index.php")

    assert css_file is not None
    assert php_file is not None

    usages = result.selector_usage.usages_for(css_file)

    assert len(usages) == 1
    assert usages[0].selector == ".card"

    # A PHP string is weak evidence: possible use, never definite.
    assert usages[0].state is UsageState.POSSIBLY_USED
    assert all(
        observation.confidence is Confidence.LOW
        for observation in usages[0].evidence
    )

    # The string must not be treated as real template markup.
    assert not result.html_documents[php_file].elements

def test_pipeline_returns_unknown_when_html_source_cannot_be_loaded(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text(
        '<div class="card">Product</div>',
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        ".card { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    html_file = project.get_by_relative_path("index.html")
    css_file = project.get_by_relative_path("style.css")

    assert html_file is not None
    assert css_file is not None

    html_file.path.unlink()

    pipeline = make_pipeline(project)
    result = pipeline.run()

    usages = result.selector_usage.usages_for(css_file)

    assert len(usages) == 1
    assert usages[0].selector == ".card"
    assert usages[0].state is UsageState.UNKNOWN


def test_pipeline_marks_html_incomplete_when_parser_reports_error(
    tmp_path: Path,
    monkeypatch,
) -> None:
    from iksha.parsing.html import HtmlParser
    from iksha.parsing.result import Diagnostic

    (tmp_path / "index.html").write_text(
        '<div class="other"></div>',
        encoding="utf-8",
    )
    (tmp_path / "style.css").write_text(
        ".card { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()

    original_parse = HtmlParser.parse

    def parse_with_error(self, file, document):
        result = original_parse(self, file, document)
        result.diagnostics.append(
            Diagnostic(
                message="Simulated HTML parser failure",
                severity="error",
                source=file,
            )
        )
        return result

    monkeypatch.setattr(HtmlParser, "parse", parse_with_error)

    result = make_pipeline(project).run()

    html_file = project.get_by_relative_path("index.html")
    css_file = project.get_by_relative_path("style.css")

    assert html_file is not None
    assert css_file is not None

    assert html_file in result.incomplete_files

    usages = result.selector_usage.usages_for(css_file)

    assert len(usages) == 1
    assert usages[0].selector == ".card"
    assert usages[0].state is UsageState.UNKNOWN

def test_pipeline_treats_concatenated_include_as_dynamic(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        "<?php include 'pages/' . $page . '.php'; ?>",
        encoding="utf-8",
    )

    (tmp_path / "pages").mkdir()
    (tmp_path / "pages" / "home.php").write_text(
        "<?php echo 1; ?>",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()

    loaded = load_config(
        tmp_path,
        cli_overrides={"entryPoints": ["index.php"]},
    )

    result = create_analysis_pipeline(
        project,
        config=loaded.config,
    ).run()

    home = project.get_by_relative_path("pages/home.php")

    assert home is not None
    assert result.reachability.state_for(
        home,
    ) is ReachabilityState.POTENTIALLY_REACHABLE


def test_pipeline_static_class_survives_dynamic_sibling_in_php(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        '<div class="btn <?= $variant ?>">Buy</div>',
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        ".btn { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()

    css_file = project.get_by_relative_path("style.css")

    assert css_file is not None

    usages = result.selector_usage.usages_for(css_file)

    assert len(usages) == 1
    assert usages[0].state is UsageState.DEFINITELY_USED


def test_pipeline_dynamic_php_class_blocks_statically_unused(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        '<div class="<?= $c ?>"></div>',
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        ".promo { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()

    css_file = project.get_by_relative_path("style.css")

    assert css_file is not None

    usages = result.selector_usage.usages_for(css_file)

    assert len(usages) == 1
    assert usages[0].state is UsageState.UNKNOWN
    assert len(result.dynamic_evidence.classes) == 1


def test_pipeline_dynamic_prefix_only_affects_matching_selectors(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        '<div class="btn-<?= $size ?>"></div>',
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        ".btn-large { color: red; }\n.card { color: blue; }",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()

    css_file = project.get_by_relative_path("style.css")

    assert css_file is not None

    usages = result.selector_usage.usages_for(css_file)

    assert [usage.selector for usage in usages] == [
        ".btn-large",
        ".card",
    ]
    assert usages[0].state is UsageState.POSSIBLY_USED
    assert usages[1].state is UsageState.STATICALLY_UNUSED


def test_pipeline_dynamic_javascript_class_blocks_statically_unused(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.js").write_text(
        "el.classList.add(name);",
        encoding="utf-8",
    )

    (tmp_path / "style.css").write_text(
        ".card { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()

    css_file = project.get_by_relative_path("style.css")

    assert css_file is not None

    usages = result.selector_usage.usages_for(css_file)

    assert usages[0].state is UsageState.UNKNOWN


def test_pipeline_records_dynamic_stylesheet_loader(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        '<link rel="stylesheet" href="<?= $theme ?>.css">',
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()

    assert len(result.dynamic_evidence.stylesheet_loaders) == 1


def states_for(result, project, name: str) -> dict[str, UsageState]:
    css_file = project.get_by_relative_path(name)

    assert css_file is not None

    return {
        usage.selector: usage.state
        for usage in result.selector_usage.usages_for(css_file)
    }


def test_pipeline_jquery_selectors_and_class_methods(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.js").write_text(
        '$(".card").addClass("active");\n'
        '$("#main").find(".item");\n',
        encoding="utf-8",
    )
    (tmp_path / "style.css").write_text(
        ".card { color: red; }\n"
        ".active { color: red; }\n"
        ".item { color: red; }\n"
        "#main { color: red; }\n"
        ".unused { color: red; }\n",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()
    states = states_for(result, project, "style.css")

    assert states[".card"] is UsageState.DEFINITELY_USED
    assert states[".active"] is UsageState.DEFINITELY_USED
    assert states[".item"] is UsageState.DEFINITELY_USED
    assert states["#main"] is UsageState.DEFINITELY_USED
    assert states[".unused"] is UsageState.STATICALLY_UNUSED


def test_pipeline_element_id_assignment_is_id_evidence(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.js").write_text(
        'el.id = "hero";\n',
        encoding="utf-8",
    )
    (tmp_path / "style.css").write_text(
        "#hero { color: red; }\n#other { color: red; }\n",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()
    states = states_for(result, project, "style.css")

    assert states["#hero"] is UsageState.DEFINITELY_USED
    assert states["#other"] is UsageState.STATICALLY_UNUSED


def test_pipeline_variable_named_id_is_not_id_evidence(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.js").write_text(
        "var id = 5;\nvar o = {id: 1};\nif (x.id == 'hero') {}\n",
        encoding="utf-8",
    )
    (tmp_path / "style.css").write_text(
        "#hero { color: red; }\n",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()
    states = states_for(result, project, "style.css")

    assert states["#hero"] is UsageState.STATICALLY_UNUSED


def test_pipeline_parses_inline_script_blocks(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text(
        "<div></div>\n"
        "<script>\n"
        'document.querySelector(".box");\n'
        'el.classList.add("on");\n'
        "</script>\n",
        encoding="utf-8",
    )
    (tmp_path / "style.css").write_text(
        ".box { color: red; }\n"
        ".on { color: red; }\n"
        ".zzz { color: red; }\n",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()
    states = states_for(result, project, "style.css")

    assert states[".box"] is UsageState.DEFINITELY_USED
    assert states[".on"] is UsageState.DEFINITELY_USED
    assert states[".zzz"] is UsageState.STATICALLY_UNUSED


def test_pipeline_string_literal_classes_are_possibly_used(
    tmp_path: Path,
) -> None:
    (tmp_path / "app.js").write_text(
        "const t = '<li class=\"item hot\">';\n",
        encoding="utf-8",
    )
    (tmp_path / "index.php").write_text(
        "<?php $c = 'badge new'; ?>",
        encoding="utf-8",
    )
    (tmp_path / "style.css").write_text(
        ".item { color: red; }\n"
        ".badge { color: red; }\n"
        ".cold { color: red; }\n",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()
    states = states_for(result, project, "style.css")

    assert states[".item"] is UsageState.POSSIBLY_USED
    assert states[".badge"] is UsageState.POSSIBLY_USED
    assert states[".cold"] is UsageState.STATICALLY_UNUSED


def test_pipeline_complex_selector_with_js_added_class(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text(
        '<div class="menu"></div>',
        encoding="utf-8",
    )
    (tmp_path / "app.js").write_text(
        'el.classList.add("item");',
        encoding="utf-8",
    )
    (tmp_path / "style.css").write_text(
        ".menu .item { color: red; }\n"
        ".menu .ghost { color: red; }\n",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()
    states = states_for(result, project, "style.css")

    assert states[".menu .item"] is UsageState.POSSIBLY_USED
    assert states[".menu .ghost"] is UsageState.STATICALLY_UNUSED


def test_pipeline_static_complex_match_is_still_definite(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text(
        '<div class="menu"><span class="item"></span></div>',
        encoding="utf-8",
    )
    (tmp_path / "style.css").write_text(
        ".menu .item { color: red; }\n",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()
    states = states_for(result, project, "style.css")

    assert states[".menu .item"] is UsageState.DEFINITELY_USED


def test_pipeline_body_rule_in_php_partial_is_not_unused(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        "<p>partial without a body tag</p>",
        encoding="utf-8",
    )
    (tmp_path / "style.css").write_text(
        "body { margin: 0; }\n",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()
    states = states_for(result, project, "style.css")

    assert states["body"] is UsageState.POSSIBLY_USED


def test_pipeline_keyframe_steps_are_not_selectors(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text(
        '<div class="spinner"></div>',
        encoding="utf-8",
    )
    (tmp_path / "style.css").write_text(
        "@keyframes spin {\n"
        "  from { opacity: 0; }\n"
        "  50% { opacity: 0.5; }\n"
        "  to { opacity: 1; }\n"
        "}\n"
        ".spinner { animation: spin 1s; }\n"
        "@media (min-width: 1px) { .spinner { color: red; } }\n",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()
    states = states_for(result, project, "style.css")

    assert set(states) == {".spinner"}
    assert states[".spinner"] is UsageState.DEFINITELY_USED


def test_pipeline_inline_style_selectors_use_page_evidence(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text(
        "<style>\n"
        ".used { color: red; }\n"
        ".dead { color: blue; }\n"
        "</style>\n"
        '<div class="used"></div>\n',
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()
    states = states_for(result, project, "index.html")

    assert states[".used"] is UsageState.DEFINITELY_USED
    assert states[".dead"] is UsageState.STATICALLY_UNUSED


def test_pipeline_inline_style_does_not_count_as_usage(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text(
        "<style>.dead { color: blue; }</style>",
        encoding="utf-8",
    )
    (tmp_path / "style.css").write_text(
        ".dead { color: red; }\n",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()
    states = states_for(result, project, "style.css")

    assert states[".dead"] is UsageState.STATICALLY_UNUSED


def test_pipeline_inline_style_import_is_a_dependency(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text(
        '<style>@import "base.css";</style>',
        encoding="utf-8",
    )
    (tmp_path / "base.css").write_text(
        ".x { color: red; }\n",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()

    imports = [
        reference
        for reference in result.references
        if reference.kind is ReferenceKind.IMPORT
    ]

    assert len(imports) == 1
    assert imports[0].resolved


def test_pipeline_case_insensitive_config_resolves_include_case(
    tmp_path: Path,
) -> None:
    (tmp_path / "iksha.config.json").write_text(
        '{"caseSensitivity": "insensitive",'
        ' "entryPoints": ["index.php"]}',
        encoding="utf-8",
    )
    (tmp_path / "index.php").write_text(
        "<?php include 'Header.php'; ?>",
        encoding="utf-8",
    )
    (tmp_path / "header.php").write_text(
        "<p>header</p>",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = create_analysis_pipeline(project).run()

    header = project.get_by_relative_path("header.php")

    assert header is not None
    assert (
        result.reachability.state_for(header)
        is ReachabilityState.REACHABLE
    )



def test_pipeline_php_string_markup_does_not_leak_into_dom(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        "<?php echo '<ul><li>a</li></ul>'; $a->b; ?>\n<p>x</p>",
        encoding="utf-8",
    )
    (tmp_path / "style.css").write_text(
        "li { color: red; }\nul li { color: blue; }\nh1 { color: green; }",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()

    css_file = project.get_by_relative_path("style.css")
    assert css_file is not None

    states = {
        usage.selector: usage.state
        for usage in result.selector_usage.usages_for(css_file)
    }

    # Tags written in a PHP string are weak evidence, never "dead".
    assert states["li"] is UsageState.POSSIBLY_USED
    assert states["ul li"] is UsageState.POSSIBLY_USED
    # Nothing anywhere mentions h1.
    assert states["h1"] is UsageState.STATICALLY_UNUSED


def test_pipeline_wordpress_body_class_is_dynamic(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        "<body <?php body_class(); ?>><p>x</p></body>",
        encoding="utf-8",
    )
    (tmp_path / "style.css").write_text(
        ".home { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()

    css_file = project.get_by_relative_path("style.css")
    assert css_file is not None

    usage = result.selector_usage.usages_for(css_file)[0]

    assert usage.state is not UsageState.STATICALLY_UNUSED


def test_pipeline_without_any_index_keeps_everything_unknown(
    tmp_path: Path,
) -> None:
    (tmp_path / "about.php").write_text(
        "<?php echo 1; ?>",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = create_analysis_pipeline(project).run()

    assert result.reachability is not None
    assert result.reachability.entry_points == ()
    assert result.reachability.entry_points_guessed is False

    for file in project.files.values():
        assert result.reachability.state_for(
            file,
        ) is ReachabilityState.UNKNOWN



def test_pipeline_does_not_resolve_reference_that_leaves_project(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text(
        '<link rel="stylesheet" href="../site.css">',
        encoding="utf-8",
    )
    (tmp_path / "site.css").write_text("a{}", encoding="utf-8")

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()

    reference = next(
        item
        for item in result.references
        if item.kind is ReferenceKind.STYLESHEET
    )

    assert reference.status is ResolutionStatus.UNRESOLVED
    assert reference.target is None


def test_pipeline_still_resolves_parent_relative_reference(
    tmp_path: Path,
) -> None:
    (tmp_path / "pages").mkdir()
    (tmp_path / "css").mkdir()
    (tmp_path / "pages" / "b.html").write_text(
        '<link rel="stylesheet" href="../css/base.css?v=2">',
        encoding="utf-8",
    )
    (tmp_path / "css" / "base.css").write_text(
        "a{}",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()

    reference = next(
        item
        for item in result.references
        if item.kind is ReferenceKind.STYLESHEET
    )

    assert reference.status is ResolutionStatus.RESOLVED
    assert reference.target is project.get_by_relative_path(
        "css/base.css"
    )


def test_pipeline_unique_filename_elsewhere_is_only_a_guess(
    tmp_path: Path,
) -> None:
    (tmp_path / "pages").mkdir()
    (tmp_path / "static").mkdir()
    (tmp_path / "pages" / "p.html").write_text(
        '<script src="app.js"></script>',
        encoding="utf-8",
    )
    (tmp_path / "static" / "app.js").write_text("x", encoding="utf-8")

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()

    reference = next(
        item
        for item in result.references
        if item.kind is ReferenceKind.SCRIPT
    )
    app_js = project.get_by_relative_path("static/app.js")

    assert reference.status is ResolutionStatus.AMBIGUOUS
    assert reference.target is None
    assert reference.candidates == (app_js,)


def test_pipeline_php_include_of_url_is_external(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        '<?php include "http://example.com/x.php"; ?>',
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = make_pipeline(project).run()

    reference = next(
        item
        for item in result.references
        if item.kind is ReferenceKind.INCLUDE
    )

    assert reference.status is ResolutionStatus.EXTERNAL


def _php_project(tmp_path: Path, files: dict[str, str]) -> Project:
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    return ProjectInventory(tmp_path).scan()


def test_pipeline_php_include_found_only_from_root_is_ambiguous(
    tmp_path: Path,
) -> None:
    project = _php_project(
        tmp_path,
        {
            "index.php": '<?php include "admin/page.php"; ?>',
            "admin/page.php": '<?php include "includes/db.php"; ?>',
            "includes/db.php": "<?php echo 1; ?>",
        },
    )

    result = create_analysis_pipeline(project).run()

    page = project.get_by_relative_path("admin/page.php")
    db = project.get_by_relative_path("includes/db.php")

    reference = next(
        item
        for item in result.references
        if item.source is page and item.kind is ReferenceKind.INCLUDE
    )

    assert reference.status is ResolutionStatus.AMBIGUOUS
    assert reference.target is None
    assert reference.candidates == (db,)

    # Never reported dead: the include may load it from the root.
    assert result.reachability.state_for(db) in {
        ReachabilityState.REACHABLE,
        ReachabilityState.POTENTIALLY_REACHABLE,
    }


def test_pipeline_php_include_in_two_places_is_ambiguous(
    tmp_path: Path,
) -> None:
    project = _php_project(
        tmp_path,
        {
            "index.php": '<?php include "pages/a.php"; ?>',
            "pages/a.php": '<?php include "lib/util.php"; ?>',
            "pages/lib/util.php": "<?php echo 1; ?>",
            "lib/util.php": "<?php echo 2; ?>",
        },
    )

    result = create_analysis_pipeline(project).run()

    page = project.get_by_relative_path("pages/a.php")
    near = project.get_by_relative_path("pages/lib/util.php")
    root = project.get_by_relative_path("lib/util.php")

    reference = next(
        item
        for item in result.references
        if item.source is page and item.kind is ReferenceKind.INCLUDE
    )

    assert reference.status is ResolutionStatus.AMBIGUOUS
    assert set(reference.candidates) == {near, root}


def test_pipeline_php_include_next_to_file_stays_resolved(
    tmp_path: Path,
) -> None:
    project = _php_project(
        tmp_path,
        {
            "index.php": '<?php include "pages/a.php"; ?>',
            "pages/a.php": '<?php include "util.php"; ?>',
            "pages/util.php": "<?php echo 1; ?>",
        },
    )

    result = create_analysis_pipeline(project).run()

    page = project.get_by_relative_path("pages/a.php")
    util = project.get_by_relative_path("pages/util.php")

    reference = next(
        item
        for item in result.references
        if item.source is page and item.kind is ReferenceKind.INCLUDE
    )

    assert reference.status is ResolutionStatus.RESOLVED
    assert reference.target is util