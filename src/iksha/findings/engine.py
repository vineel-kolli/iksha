"""
Finding engine for IKSHA.

Turns analysis results into findings. It only reads results; it never
re-parses or re-analyzes anything. Confidence values here are version
0.1 of the weighting and are pinned by tests; PRD section 60.1 requires
changes to them to be deliberate.
"""

from __future__ import annotations

from collections.abc import Iterable

from iksha.analysis.dead_code import CssFileDeadCode, DeadCodeResult
from iksha.analysis.selector_usage import SelectorUsage
from iksha.analysis.selector_usage_result import SelectorUsageResult
from iksha.domain.confidence import ConfidenceScore
from iksha.domain.file import File
from iksha.domain.states import (
    DeadCodeState,
    ReachabilityState,
    Severity,
    UsageState,
)
from iksha.findings.ids import DEAD_CSS_CATEGORY, finding_id
from iksha.findings.model import Finding, FindingType

CONFIDENCE_WEIGHTS_VERSION = "0.1"

# Percent confidence per finding kind (see CONFIDENCE_WEIGHTS_VERSION).
DEFINITELY_DEAD_PERCENT = 90.0
PROBABLY_DEAD_PERCENT = 65.0
POSSIBLY_DEAD_PERCENT = 35.0
UNUSED_SELECTOR_PERCENT = 75.0

# Used instead when the stylesheet is not proven to be loaded, or the
# project has dynamic code that could add the class: the selector claim
# is then only as strong as that uncertainty.
UNPROVEN_SELECTOR_PERCENT = 45.0

LARGE_FILE_SELECTORS = 20

_SEVERITY_ORDER = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}

_DEAD_FILE_TYPES = {
    DeadCodeState.DEFINITELY_DEAD: FindingType.DEFINITELY_DEAD_FILE,
    DeadCodeState.PROBABLY_DEAD: FindingType.PROBABLY_DEAD_FILE,
    DeadCodeState.POSSIBLY_DEAD: FindingType.POSSIBLY_DEAD_FILE,
}


def generate_findings(
    dead_code: DeadCodeResult,
    selector_usage: SelectorUsageResult,
) -> list[Finding]:
    """Return all findings in a stable order (severity, path, line, id)."""

    findings: list[Finding] = []
    dead_files: set[File] = set()

    for item in dead_code.files:
        finding = _dead_file_finding(item)

        if finding is None:
            continue

        findings.append(finding)

        if item.state in {
            DeadCodeState.DEFINITELY_DEAD,
            DeadCodeState.PROBABLY_DEAD,
        }:
            dead_files.add(item.file)

    for file, usages in selector_usage.by_file.items():
        # A file already reported as dead covers its selectors.
        if file in dead_files:
            continue

        findings.extend(
            _unused_selector_findings(
                file,
                usages,
                dead_code.for_file(file),
            )
        )

    return sorted(findings, key=_sort_key)


def _sort_key(finding: Finding) -> tuple[int, str, int, int, str]:
    location = finding.location

    return (
        _SEVERITY_ORDER[finding.severity],
        finding.source.relative_path,
        location.line if location is not None else 0,
        location.column if location is not None else 0,
        finding.id,
    )


def _dead_file_finding(item: CssFileDeadCode) -> Finding | None:
    finding_type = _DEAD_FILE_TYPES.get(item.state)

    if finding_type is None:
        return None
    
    if (
        item.state is DeadCodeState.POSSIBLY_DEAD
        and not _has_death_evidence(item)
    ):
        return None
    percent, severity = _dead_file_rating(item)
    path = item.file.relative_path

    wording = {
        FindingType.DEFINITELY_DEAD_FILE: "is dead",
        FindingType.PROBABLY_DEAD_FILE: "is probably dead",
        FindingType.POSSIBLY_DEAD_FILE: "may be dead",
    }[finding_type]

    unused = item.count(UsageState.STATICALLY_UNUSED)
    confidence = ConfidenceScore.from_percent(percent)

    explanation = "\n".join(
        (
            f"What: {path} {wording}: "
            f"{_load_phrase(item.reachability)}, and {unused} of its "
            f"{item.selector_total} selectors are unused.",
            f"Where: {path}",
            "Why: "
            + "; ".join(item.reasons)
            + ".",
            f"How sure: {confidence.band.value.upper()} "
            f"({percent:.0f}%). "
            + _dead_file_caveat(finding_type),
        )
    )

    return Finding(
        id=finding_id(
            DEAD_CSS_CATEGORY,
            finding_type.value,
            path,
            None,
            path,
        ),
        type=finding_type,
        severity=severity,
        confidence=confidence,
        source=item.file,
        message=(
            f"{path} {wording} "
            f"({unused} of {item.selector_total} selectors unused)"
        ),
        explanation=explanation,
        evidence=item.reasons,
        related_entities=(path,),
    )


def _has_death_evidence(item: CssFileDeadCode) -> bool:
    """
    Return whether a "possibly dead" file has any evidence of being dead.

    The state rule reports POSSIBLY_DEAD for any file that dynamic code
    might touch, even when its selectors are in use. That is not worth
    reporting. A hint needs either no entry point reaching the file, or
    most of its selectors being statically unused.
    """

    if item.reachability is ReachabilityState.UNREACHABLE:
        return True

    unused = item.count(UsageState.STATICALLY_UNUSED)

    return unused * 2 > item.selector_total


def _dead_file_rating(item: CssFileDeadCode) -> tuple[float, Severity]:
    large = item.selector_total >= LARGE_FILE_SELECTORS

    if item.state is DeadCodeState.DEFINITELY_DEAD:
        return DEFINITELY_DEAD_PERCENT, (
            Severity.HIGH if large else Severity.MEDIUM
        )

    if item.state is DeadCodeState.PROBABLY_DEAD:
        return PROBABLY_DEAD_PERCENT, (
            Severity.MEDIUM if large else Severity.LOW
        )

    return POSSIBLY_DEAD_PERCENT, Severity.LOW


def _load_phrase(reachability: ReachabilityState) -> str:
    if reachability is ReachabilityState.REACHABLE:
        return "a page IKSHA can reach loads it"

    if reachability is ReachabilityState.POTENTIALLY_REACHABLE:
        return (
            "IKSHA found no page that definitely loads it, only code "
            "that might"
        )

    if reachability is ReachabilityState.UNREACHABLE:
        return "no entry point reaches it"

    return "IKSHA could not tell whether any entry point reaches it"


def _dead_file_caveat(finding_type: FindingType) -> str:
    if finding_type is FindingType.DEFINITELY_DEAD_FILE:
        return (
            "No entry point reaches it and no dynamic code could "
            "load it. Check for use outside this project before "
            "deleting."
        )

    if finding_type is FindingType.PROBABLY_DEAD_FILE:
        return (
            "Reachability could not be fully proven (for example the "
            "entry points were not configured). Not a deletion "
            "recommendation."
        )

    return (
        "Dynamic code in the project could load or use it, so this "
        "is only a hint. Not a deletion recommendation."
    )


def _unused_selector_findings(
    file: File,
    usages: Iterable[SelectorUsage],
    context: CssFileDeadCode | None = None,
) -> list[Finding]:
    findings: list[Finding] = []
    path = file.relative_path
    proven = (
        context is not None
        and context.reachability is ReachabilityState.REACHABLE
        and not context.dynamic_evidence_present
    )
    percent = (
        UNUSED_SELECTOR_PERCENT if proven else UNPROVEN_SELECTOR_PERCENT
    )
    confidence = ConfidenceScore.from_percent(percent)
    why = _selector_why(context)

    for usage in usages:
        if usage.state is not UsageState.STATICALLY_UNUSED:
            continue

        where = path

        if usage.location is not None:
            where = (
                f"{path}:{usage.location.line}:{usage.location.column}"
            )

        explanation = "\n".join(
            (
                f"What: the selector `{usage.selector}` is not used "
                "by any HTML, PHP or JavaScript IKSHA can see.",
                f"Where: {where}",
                f"Why: {why}",
                f"How sure: {confidence.band.value.upper()} "
                f"({percent:.0f}%). Classes added by "
                "third-party scripts or by code outside the project "
                "cannot be seen.",
            )
        )

        findings.append(
            Finding(
                id=finding_id(
                    DEAD_CSS_CATEGORY,
                    FindingType.UNUSED_SELECTOR.value,
                    path,
                    usage.location,
                    usage.selector,
                ),
                type=FindingType.UNUSED_SELECTOR,
                severity=Severity.LOW,
                confidence=confidence,
                source=file,
                location=usage.location,
                message=f"Selector `{usage.selector}` appears unused",
                explanation=explanation,
                evidence=("statically unused",),
                related_entities=(usage.selector,),
            )
        )

    return findings


def _selector_why(context: CssFileDeadCode | None) -> str:
    text = "no element, class, ID or script in the project matches it"

    caveats: list[str] = []

    if (
        context is None
        or context.reachability is not ReachabilityState.REACHABLE
    ):
        caveats.append(
            "IKSHA could not confirm that this stylesheet is loaded"
        )

    if context is not None and context.dynamic_evidence_present:
        caveats.append(
            "the project has dynamic code that may still produce it"
        )

    if not caveats:
        return text + ", and no dynamic code could produce it."

    return text + ", but " + " and ".join(caveats) + "."
