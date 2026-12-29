"""Human-readable terminal report."""

from __future__ import annotations

from collections import Counter

from iksha.analysis.pipeline import AnalysisResult
from iksha.domain.project import Project
from iksha.domain.states import Severity
from iksha.findings.model import Finding, FindingType

# Unused selectors listed per file unless --all or --explain is given.
SELECTOR_PREVIEW = 5


def render_text(
    result: AnalysisResult,
    project: Project,
    *,
    explain: bool = False,
    show_all: bool = False,
) -> str:
    """
    Return the report as text, grouped by file.

    ``explain`` adds the full reasoning for every finding and lists every
    selector. ``show_all`` lists every selector without the reasoning.
    """

    lines: list[str] = []

    counts = Counter(
        file.file_type for file in project.files.values()
    )
    breakdown = ", ".join(
        f"{file_type} {count}"
        for file_type, count in sorted(counts.items())
    )

    lines.append("IKSHA scan")
    lines.append(
        f"Files: {project.total_files}"
        + (f" ({breakdown})" if breakdown else "")
    )

    reachability = result.reachability

    if reachability is not None and reachability.entry_points:
        names = ", ".join(
            file.relative_path for file in reachability.entry_points
        )
        suffix = (
            ' (guessed; set "entryPoints" in iksha.config.json '
            "or pass --entry-point)"
            if reachability.entry_points_guessed
            else ""
        )
        lines.append(f"Entry points: {names}{suffix}")
    else:
        lines.append(
            "Entry points: none found "
            "(file reachability is UNKNOWN)"
        )

    if result.diagnostics:
        lines.append("")
        lines.append("Diagnostics:")

        for diagnostic in result.diagnostics:
            where = (
                f"{diagnostic.source.relative_path}: "
                if diagnostic.source is not None
                else ""
            )
            lines.append(
                f"  [{diagnostic.severity}] {where}{diagnostic.message}"
            )

    lines.append("")
    lines.append(_summary(result.findings))

    for path, group in _group_by_file(result.findings):
        lines.append("")
        lines.append(path)
        lines.extend(_file_lines(group, explain, show_all))

    if result.findings and not explain:
        lines.append("")
        lines.append(
            "Use --explain for the reasoning behind each finding, "
            "or --all to list every selector."
        )

    return "\n".join(lines) + "\n"


def _summary(findings: list[Finding]) -> str:
    if not findings:
        return "Findings: 0"

    counts = Counter(finding.severity for finding in findings)
    parts = ", ".join(
        f"{severity.value.upper()} {counts[severity]}"
        for severity in Severity
        if counts[severity]
    )

    return f"Findings: {len(findings)} ({parts})"


def _group_by_file(
    findings: list[Finding],
) -> list[tuple[str, list[Finding]]]:
    # Findings arrive sorted, so files appear worst-first.
    groups: dict[str, list[Finding]] = {}

    for finding in findings:
        groups.setdefault(finding.source.relative_path, []).append(
            finding
        )

    return list(groups.items())


def _sure(finding: Finding) -> str:
    percent = finding.confidence.percent
    band = finding.confidence.band.value.upper()

    return f"{band} {percent:.0f}%" if percent is not None else band


def _file_lines(
    group: list[Finding],
    explain: bool,
    show_all: bool,
) -> list[str]:
    lines: list[str] = []

    selectors = [
        finding
        for finding in group
        if finding.type is FindingType.UNUSED_SELECTOR
    ]
    others = [
        finding
        for finding in group
        if finding.type is not FindingType.UNUSED_SELECTOR
    ]

    for finding in others:
        lines.append(
            f"  [{finding.severity.value.upper()}] "
            f"{finding.type.value}  "
            f"(confidence {_sure(finding)})  {finding.id}"
        )
        lines.append(f"      {finding.message}")

        if explain:
            lines.extend(
                f"      {line}"
                for line in finding.explanation.splitlines()
            )

    if selectors:
        noun = "selector" if len(selectors) == 1 else "selectors"
        lines.append(
            f"  {len(selectors)} unused {noun} "
            f"(confidence {_sure(selectors[0])})"
        )

        everything = explain or show_all
        shown = selectors if everything else selectors[:SELECTOR_PREVIEW]

        for finding in shown:
            lines.append(
                f"      {_position(finding)}  {_selector(finding)}"
            )

            if explain:
                lines.append(f"        {finding.id}")
                lines.extend(
                    f"        {line}"
                    for line in finding.explanation.splitlines()
                )

        hidden = len(selectors) - len(shown)

        if hidden:
            lines.append(
                f"      ... and {hidden} more (use --all to list them)"
            )

    return lines


def _position(finding: Finding) -> str:
    if finding.location is None:
        return "-"

    return f"{finding.location.line}:{finding.location.column}"


def _selector(finding: Finding) -> str:
    return (
        finding.related_entities[0]
        if finding.related_entities
        else finding.message
    )
