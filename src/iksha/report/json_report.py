"""
Machine-readable JSON report.

The output never contains absolute paths, timestamps or other values
that change between machines or runs, so identical projects and
configuration give byte-identical output (PRD section 54).
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from iksha.analysis.pipeline import AnalysisResult
from iksha.domain.file import File
from iksha.domain.project import Project
from iksha.domain.source_location import SourceLocation
from iksha.findings.model import Finding


def build_report(
    result: AnalysisResult,
    project: Project,
) -> dict[str, Any]:
    """Return the report as plain JSON-serializable data."""

    reachability = result.reachability

    return {
        "project": {
            "totalFiles": project.total_files,
            "files": dict(
                sorted(
                    Counter(
                        file.file_type
                        for file in project.files.values()
                    ).items()
                )
            ),
        },
        "config": (
            result.config.to_dict()
            if result.config is not None
            else None
        ),
        "entryPoints": {
            "files": [
                file.relative_path
                for file in (
                    reachability.entry_points
                    if reachability is not None
                    else ()
                )
            ],
            "guessed": (
                reachability.entry_points_guessed
                if reachability is not None
                else False
            ),
        },
        "diagnostics": [
            {
                "severity": diagnostic.severity,
                "message": diagnostic.message,
                "file": _path(diagnostic.source),
                "location": _location(diagnostic.location),
            }
            for diagnostic in result.diagnostics
        ],
        "deadCode": [
            {
                "file": item.file.relative_path,
                "state": item.state.value,
                "reachability": item.reachability.value,
                "selectors": {
                    "total": item.selector_total,
                    "byState": {
                        state.value: count
                        for state, count in item.selector_counts
                    },
                },
                "dynamicEvidence": item.dynamic_evidence_present,
                "reasons": list(item.reasons),
            }
            for item in result.dead_code.files
        ],
        "findings": [
            _finding(finding) for finding in result.findings
        ],
        "summary": {
            "findings": len(result.findings),
            "bySeverity": dict(
                sorted(
                    Counter(
                        finding.severity.value
                        for finding in result.findings
                    ).items()
                )
            ),
            "byType": dict(
                sorted(
                    Counter(
                        finding.type.value
                        for finding in result.findings
                    ).items()
                )
            ),
        },
    }


def render_json(
    result: AnalysisResult,
    project: Project,
) -> str:
    """Return the report as stable, indented JSON text."""

    return json.dumps(
        build_report(result, project),
        indent=2,
        sort_keys=True,
        ensure_ascii=False,
    )


def _finding(finding: Finding) -> dict[str, Any]:
    return {
        "id": finding.id,
        "type": finding.type.value,
        "severity": finding.severity.value,
        "confidence": {
            "percent": finding.confidence.percent,
            "band": finding.confidence.band.value,
            "mappingVersion": finding.confidence.mapping_version,
        },
        "file": finding.source.relative_path,
        "location": _location(finding.location),
        "message": finding.message,
        "explanation": finding.explanation,
        "evidence": list(finding.evidence),
        "relatedFiles": [
            file.relative_path for file in finding.related_files
        ],
        "relatedEntities": list(finding.related_entities),
    }


def _path(file: File | None) -> str | None:
    return file.relative_path if file is not None else None


def _location(
    location: SourceLocation | None,
) -> dict[str, int] | None:
    if location is None:
        return None

    return {"line": location.line, "column": location.column}
