"""
CSS file dead-code analysis for IKSHA.

Combines file reachability, selector usage and dynamic evidence into one
file-level DeadCodeState per stylesheet, using the exact rule in
iksha.domain.dead_code. This is the only place that turns evidence into
a "dead" claim, so the product's core promise (never claim dead code
that cannot be proven) is enforced here.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from iksha.analysis.dynamic_evidence import DynamicEvidence
from iksha.analysis.reachability_result import ReachabilityResult
from iksha.analysis.selector_usage_result import SelectorUsageResult
from iksha.domain.dead_code import derive_dead_code_state
from iksha.domain.file import File
from iksha.domain.states import (
    DeadCodeState,
    ReachabilityState,
    UsageState,
)


@dataclass(frozen=True)
class CssFileDeadCode:
    """Dead-code classification for one stylesheet, with its reasons."""

    file: File
    state: DeadCodeState
    reachability: ReachabilityState
    selector_total: int = 0
    selector_counts: tuple[tuple[UsageState, int], ...] = ()
    dynamic_evidence_present: bool = False
    reasons: tuple[str, ...] = ()

    def count(self, state: UsageState) -> int:
        """Return how many selectors are in the given usage state."""

        for key, value in self.selector_counts:
            if key is state:
                return value

        return 0


@dataclass
class DeadCodeResult:
    """Dead-code classification for every CSS file, in path order."""

    files: list[CssFileDeadCode] = field(default_factory=list)

    def for_file(self, file: File) -> CssFileDeadCode | None:
        """Return the result for a stylesheet, if it was analyzed."""

        for item in self.files:
            if item.file is file:
                return item

        return None

    def state_for(self, file: File) -> DeadCodeState:
        """Return the dead-code state, UNKNOWN when not analyzed."""

        item = self.for_file(file)

        return item.state if item is not None else DeadCodeState.UNKNOWN


def analyze_dead_code(
    files: Iterable[File],
    reachability: ReachabilityResult | None,
    selector_usage: SelectorUsageResult,
    dynamic_evidence: DynamicEvidence,
    incomplete_files: set[File],
) -> DeadCodeResult:
    """Classify every stylesheet. Output is sorted for determinism."""

    stylesheets = sorted(
        (file for file in files if file.file_type == "css"),
        key=lambda file: file.relative_path,
    )

    return DeadCodeResult(
        files=[
            _analyze_file(
                file,
                reachability,
                selector_usage,
                dynamic_evidence,
                incomplete_files,
            )
            for file in stylesheets
        ]
    )


def _analyze_file(
    file: File,
    reachability: ReachabilityResult | None,
    selector_usage: SelectorUsageResult,
    dynamic_evidence: DynamicEvidence,
    incomplete_files: set[File],
) -> CssFileDeadCode:
    state_of_reach = (
        reachability.state_for(file)
        if reachability is not None
        else ReachabilityState.UNKNOWN
    )
    usages = selector_usage.usages_for(file)

    if file in incomplete_files:
        return CssFileDeadCode(
            file=file,
            state=DeadCodeState.UNKNOWN,
            reachability=state_of_reach,
            reasons=("the file could not be fully read or parsed",),
        )

    if not usages:
        # No selector evidence either way (only @font-face, @keyframes,
        # @import, ...). Nothing here proves the file is unused.
        return CssFileDeadCode(
            file=file,
            state=DeadCodeState.UNKNOWN,
            reachability=state_of_reach,
            reasons=("the file has no selectors to judge",),
        )

    states = [usage.state for usage in usages]
    dynamic = dynamic_evidence.stylesheet_has_dynamic_evidence(usages)
    counts = Counter(states)

    return CssFileDeadCode(
        file=file,
        state=derive_dead_code_state(
            state_of_reach,
            states,
            dynamic_evidence_present=dynamic,
        ),
        reachability=state_of_reach,
        selector_total=len(states),
        selector_counts=tuple(
            (state, counts[state])
            for state in UsageState
            if counts[state]
        ),
        dynamic_evidence_present=dynamic,
        reasons=_reasons(
            state_of_reach,
            counts,
            len(states),
            dynamic,
        ),
    )


def _reasons(
    reachability: ReachabilityState,
    counts: Counter[UsageState],
    total: int,
    dynamic: bool,
) -> tuple[str, ...]:
    reasons = [f"reachability: {reachability.value}"]

    unused = counts[UsageState.STATICALLY_UNUSED]
    reasons.append(f"{unused} of {total} selectors statically unused")

    uncertain = (
        counts[UsageState.POSSIBLY_USED] + counts[UsageState.UNKNOWN]
    )

    if uncertain:
        reasons.append(
            f"{uncertain} selectors possibly used or unknown"
        )

    if dynamic:
        reasons.append("dynamic evidence present in the project")

    return tuple(reasons)
