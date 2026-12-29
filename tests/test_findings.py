import re
from dataclasses import replace
from pathlib import Path

from iksha.analysis.dead_code import DeadCodeResult
from iksha.analysis.factory import create_analysis_pipeline
from iksha.config.loader import load_config
from iksha.domain.states import (
    Confidence,
    DeadCodeState,
    ReachabilityState,
    Severity,
    UsageState,
)
from iksha.findings.engine import generate_findings
from iksha.findings.model import FindingType
from iksha.inventory.project_inventory import ProjectInventory

ID_PATTERN = re.compile(r"^IKSHA-DEADCSS-[0-9a-f]{8}$")


def run(
    tmp_path: Path,
    files: dict[str, str],
    entry_points: list[str] | None = None,
):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    project = ProjectInventory(tmp_path).scan()

    config = None

    if entry_points is not None:
        config = load_config(
            tmp_path,
            cli_overrides={"entryPoints": entry_points},
        ).config

    return create_analysis_pipeline(project, config=config).run()


def types(result) -> list[FindingType]:
    return [finding.type for finding in result.findings]


def test_dead_file_finding_has_id_severity_confidence_and_explanation(
    tmp_path: Path,
) -> None:
    result = run(
        tmp_path,
        {
            "index.php": "<p>hi</p>",
            "old.css": ".legacy { color: red; }",
        },
        entry_points=["index.php"],
    )

    assert types(result) == [FindingType.DEFINITELY_DEAD_FILE]

    finding = result.findings[0]

    assert ID_PATTERN.match(finding.id)
    assert finding.severity is Severity.MEDIUM
    assert finding.confidence.percent == 90.0
    assert finding.confidence.band is Confidence.HIGH
    assert finding.source.relative_path == "old.css"
    assert "What:" in finding.explanation
    assert "Where: old.css" in finding.explanation
    assert "Why:" in finding.explanation
    assert "How sure: HIGH (90%)" in finding.explanation


def test_dead_file_reports_one_finding_not_one_per_selector(
    tmp_path: Path,
) -> None:
    result = run(
        tmp_path,
        {
            "index.php": "<p>hi</p>",
            "old.css": ".a{} .b{} .c{}",
        },
        entry_points=["index.php"],
    )

    assert types(result) == [FindingType.DEFINITELY_DEAD_FILE]


def test_unused_selector_in_live_stylesheet_is_reported_with_location(
    tmp_path: Path,
) -> None:
    result = run(
        tmp_path,
        {
            "index.php": (
                '<link rel="stylesheet" href="site.css">'
                '<p class="used">x</p>'
            ),
            "site.css": ".used { color: red; }\n.never { color: blue; }",
        },
        entry_points=["index.php"],
    )

    assert types(result) == [FindingType.UNUSED_SELECTOR]

    finding = result.findings[0]

    assert finding.related_entities == (".never",)
    assert finding.severity is Severity.LOW
    assert finding.confidence.band is Confidence.MEDIUM
    assert finding.location is not None
    assert finding.location.line == 2
    assert "Where: site.css:2:" in finding.explanation
    assert "How sure: MEDIUM (75%)" in finding.explanation


def test_used_selectors_produce_no_findings(
    tmp_path: Path,
) -> None:
    result = run(
        tmp_path,
        {
            "index.php": (
                '<link rel="stylesheet" href="site.css">'
                '<p class="used">x</p>'
            ),
            "site.css": ".used { color: red; }",
        },
        entry_points=["index.php"],
    )

    assert result.findings == []


def test_dynamic_class_never_produces_definite_or_unused_findings(
    tmp_path: Path,
) -> None:
    result = run(
        tmp_path,
        {
            "index.php": '<p class="<?= $cls ?>">x</p>',
            "old.css": ".card { color: red; }",
        },
        entry_points=["index.php"],
    )

    assert types(result) == [FindingType.POSSIBLY_DEAD_FILE]
    assert result.findings[0].confidence.band is Confidence.LOW
    assert result.findings[0].severity is Severity.LOW


def test_stylesheet_without_selectors_produces_no_finding(
    tmp_path: Path,
) -> None:
    result = run(
        tmp_path,
        {
            "index.php": "<p>x</p>",
            "fonts.css": "@font-face { font-family: X; src: url(x.woff); }",
        },
        entry_points=["index.php"],
    )

    assert result.findings == []


def test_guessed_entry_points_give_probably_dead_not_definitely(
    tmp_path: Path,
) -> None:
    result = run(
        tmp_path,
        {
            "index.php": "<p>hi</p>",
            "old.css": ".legacy { color: red; }",
        },
    )

    assert types(result) == [FindingType.PROBABLY_DEAD_FILE]
    assert result.findings[0].confidence.band is Confidence.MEDIUM


def test_finding_ids_are_stable_across_projects_and_runs(
    tmp_path: Path,
) -> None:
    files = {
        "index.php": "<p>hi</p>",
        "old.css": ".legacy { color: red; }",
    }

    first = run(tmp_path / "one", files, entry_points=["index.php"])
    second = run(tmp_path / "two", files, entry_points=["index.php"])

    assert [f.id for f in first.findings] == [f.id for f in second.findings]


def test_findings_are_ordered_by_severity_then_path(
    tmp_path: Path,
) -> None:
    many = " ".join(f".c{index}{{}}" for index in range(25))

    result = run(
        tmp_path,
        {
            "index.php": (
                '<link rel="stylesheet" href="live.css"><p>x</p>'
            ),
            "live.css": ".gone { color: red; }",
            "big.css": many,
            "small.css": ".s{}",
        },
        entry_points=["index.php"],
    )

    assert [
        (finding.severity, finding.source.relative_path)
        for finding in result.findings
    ] == [
        (Severity.HIGH, "big.css"),
        (Severity.MEDIUM, "small.css"),
        (Severity.LOW, "live.css"),
    ]


def test_selector_confidence_is_lower_when_entry_points_are_guessed(
    tmp_path: Path,
) -> None:
    result = run(
        tmp_path,
        {
            "index.php": "<p>home</p>",
            "about.php": (
                '<link rel="stylesheet" href="site.css">'
                '<p class="used">x</p>'
            ),
            "site.css": ".used { color: red; }\n.never { color: blue; }",
        },
    )

    selector = [
        finding
        for finding in result.findings
        if finding.type is FindingType.UNUSED_SELECTOR
    ]

    assert len(selector) == 1
    assert selector[0].confidence.percent == 45.0
    assert selector[0].confidence.band is Confidence.LOW
    assert "How sure: LOW (45%)" in selector[0].explanation


def test_selector_text_admits_dynamic_code_when_it_exists(
    tmp_path: Path,
) -> None:
    result = run(
        tmp_path,
        {
            "index.php": (
                '<link rel="stylesheet" href="site.css">'
                '<p class="<?= $cls ?>">x</p>'
            ),
            "site.css": ".never { color: blue; }",
        },
        entry_points=["index.php"],
    )

    explanations = " ".join(
        finding.explanation
        for finding in result.findings
        if finding.type is FindingType.UNUSED_SELECTOR
    )

    assert "no dynamic code could produce it" not in explanations


def test_possibly_dead_text_does_not_claim_nothing_loads_the_file(
    tmp_path: Path,
) -> None:
    result = run(
        tmp_path,
        {
            "index.php": '<p class="<?= $cls ?>">x</p>',
            "old.css": ".card { color: red; }",
        },
        entry_points=["index.php"],
    )

    finding = result.findings[0]

    assert "nothing in the project appears" not in finding.explanation
    assert "no entry point reaches it" in finding.explanation


def test_possibly_dead_file_without_evidence_is_not_reported(
    tmp_path: Path,
) -> None:
    result = run(
        tmp_path,
        {
            "index.php": "<p>x</p>",
            "old.css": ".a{} .b{} .c{}",
        },
        entry_points=["index.php"],
    )

    item = result.dead_code.files[0]

    weak = replace(
        item,
        state=DeadCodeState.POSSIBLY_DEAD,
        reachability=ReachabilityState.UNKNOWN,
        selector_total=3,
        selector_counts=((UsageState.POSSIBLY_USED, 3),),
    )
    strong = replace(
        weak,
        selector_counts=((UsageState.STATICALLY_UNUSED, 3),),
    )

    def kinds(candidate):
        return [
            finding.type
            for finding in generate_findings(
                DeadCodeResult(files=[candidate]),
                result.selector_usage,
            )
        ]

    assert FindingType.POSSIBLY_DEAD_FILE not in kinds(weak)
    assert FindingType.POSSIBLY_DEAD_FILE in kinds(strong)
