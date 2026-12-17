"""
Project-level dynamic evidence for IKSHA.

Dynamic class/ID construction (class="<?= $c ?>", classList.add(x),
className = "btn-" + size) means "some name is applied here, but we
cannot tell which". That must stop selector usage from concluding
STATICALLY_UNUSED for any name the dynamic code could plausibly produce
(PRD sections 15 and 31), without ever marking everything as used.

Each dynamic observation becomes an entry with an optional static
prefix and suffix:

    <?= $c ?>              unconstrained (could be any name)
    btn-<?= $size ?>       prefix 'btn-'
    <?= $n ?>-item         suffix '-item'
    JS dynamic value ('')  unconstrained

Dynamic DOM *queries* (querySelector(x)) are not recorded: querying
an element does not make any class appear on it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from iksha.domain.reference import (
    Reference,
    ReferenceKind,
    ResolutionStatus,
)
from iksha.domain.states import Confidence, UsageState
from iksha.parsing.result import Observation
from iksha.parsing.support import looks_dynamic

if TYPE_CHECKING:
    from iksha.analysis.selector_usage import SelectorUsage

_DYNAMIC_MARKERS = ("<?", "${", "$", "`")

_LOADER_KINDS = frozenset(
    {
        ReferenceKind.STYLESHEET,
        ReferenceKind.IMPORT,
    }
)


@dataclass(frozen=True)
class DynamicEntry:
    """One dynamic class/ID observation with its static envelope."""

    observation: Observation
    prefix: str = ""
    suffix: str = ""

    @property
    def constrained(self) -> bool:
        """Return whether the entry knows part of the name."""

        return bool(self.prefix or self.suffix)

    def could_produce(self, name: str) -> bool:
        """Return whether this dynamic value could yield ``name``."""

        return (
            len(name) >= len(self.prefix) + len(self.suffix)
            and name.startswith(self.prefix)
            and name.endswith(self.suffix)
        )


@dataclass(frozen=True)
class DynamicMatch:
    """Dynamic evidence that could produce one specific name."""

    state: UsageState
    observations: tuple[Observation, ...]


@dataclass(frozen=True)
class DynamicEvidence:
    """Summary of every dynamic class/ID source in the project."""

    classes: tuple[DynamicEntry, ...] = ()
    ids: tuple[DynamicEntry, ...] = ()
    stylesheet_loaders: tuple[Reference, ...] = ()

    @classmethod
    def from_observations(
        cls,
        observations: Iterable[Observation],
        references: Iterable[Reference] = (),
    ) -> DynamicEvidence:
        """Collect dynamic evidence from parser output."""

        classes: list[DynamicEntry] = []
        ids: list[DynamicEntry] = []

        for observation in observations:
            if observation.confidence is not Confidence.UNKNOWN:
                continue

            if observation.kind is ReferenceKind.UNKNOWN:
                # e.g. setAttribute(name, ...) with a dynamic name:
                # it might be setting a class or an id.
                entry = DynamicEntry(observation)
                classes.append(entry)
                ids.append(entry)
                continue

            if observation.kind not in (
                ReferenceKind.CLASS,
                ReferenceKind.ID,
            ):
                continue

            value = observation.value

            # An UNKNOWN observation with a plain value is matched by
            # exact value in selector_usage; only genuinely dynamic
            # values are summarized here.
            if value and not looks_dynamic(value):
                continue

            entry = _entry_for(observation)

            if observation.kind is ReferenceKind.CLASS:
                classes.append(entry)
            else:
                ids.append(entry)

        loaders = tuple(
            reference
            for reference in references
            if (
                reference.status is ResolutionStatus.DYNAMIC
                and reference.kind in _LOADER_KINDS
            )
        )

        return cls(
            classes=tuple(classes),
            ids=tuple(ids),
            stylesheet_loaders=loaders,
        )

    def match(
        self,
        kind: ReferenceKind,
        name: str,
    ) -> DynamicMatch | None:
        """
        Return dynamic evidence that could produce a class or ID name.

        POSSIBLY_USED when a matching entry knows part of the name,
        UNKNOWN when every matching entry is unconstrained.
        """

        if kind is ReferenceKind.CLASS:
            entries = self.classes
        elif kind is ReferenceKind.ID:
            entries = self.ids
        else:
            return None

        hits = [
            entry
            for entry in entries
            if entry.could_produce(name)
        ]

        if not hits:
            return None

        state = (
            UsageState.POSSIBLY_USED
            if any(entry.constrained for entry in hits)
            else UsageState.UNKNOWN
        )

        return DynamicMatch(
            state=state,
            observations=tuple(
                dict.fromkeys(entry.observation for entry in hits)
            ),
        )

    def stylesheet_has_dynamic_evidence(
        self,
        usages: Iterable[SelectorUsage],
    ) -> bool:
        """
        Return the file-level ``dynamic_evidence_present`` flag for one
        stylesheet, as needed by derive_dead_code_state.

        True when any dynamic stylesheet loader exists in the project,
        or when dynamic class/ID evidence affected any of the file's
        selectors.
        """

        if self.stylesheet_loaders:
            return True

        return any(usage.dynamic_evidence for usage in usages)


def _entry_for(observation: Observation) -> DynamicEntry:
    """Derive the static prefix/suffix of a dynamic value."""

    value = observation.value

    if not value:
        return DynamicEntry(observation)

    positions = [
        position
        for position in (
            value.find(marker) for marker in _DYNAMIC_MARKERS
        )
        if position >= 0
    ]

    prefix = value[:min(positions)] if positions else ""

    suffix = ""
    close = value.rfind("?>")

    if close != -1:
        candidate = value[close + 2:]

        if not any(marker in candidate for marker in _DYNAMIC_MARKERS):
            suffix = candidate

    return DynamicEntry(
        observation=observation,
        prefix=prefix,
        suffix=suffix,
    )
