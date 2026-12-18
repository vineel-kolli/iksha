"""Human-readable terminal report."""

from __future__ import annotations

from collections import Counter

from iksha.analysis.pipeline import AnalysisResult
from iksha.domain.project import Project
from iksha.domain.states import Severity
from iksha.findings.model import Finding


def render_text(
    result: AnalysisResult,
    project: Project,
    *,
    explain: bool = False,
) -> str:
    """Return the report as text. ``explain`` adds full explanations."""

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

    for finding in result.findings:
        lines.append("")
        lines.extend(_finding_lines(finding, explain))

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


def _finding_lines(
    finding: Finding,
    explain: bool,
) -> list[str]:
    where = finding.source.relative_path

    if finding.location is not None:
        where += f":{finding.location.line}:{finding.location.column}"

    percent = finding.confidence.percent
    sure = (
        f"{finding.confidence.band.value.upper()} {percent:.0f}%"
        if percent is not None
        else finding.confidence.band.value.upper()
    )

    lines = [
        f"[{finding.severity.value.upper()}] {finding.type.value}  "
        f"{where}  (confidence {sure})  {finding.id}",
        f"    {finding.message}",
    ]

    if explain:
        lines.extend(
            f"    {line}" for line in finding.explanation.splitlines()
        )

    return lines
