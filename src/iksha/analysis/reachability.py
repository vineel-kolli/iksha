"""
Reachability analysis for IKSHA.

Files are REACHABLE when a static dependency path leads to them from an
entry point. A reachable DYNAMIC or AMBIGUOUS include, stylesheet,
script or import may load any compatible file, so those candidates (and
their static dependencies) are POTENTIALLY_REACHABLE instead of
UNREACHABLE.
"""

from collections import deque

from iksha.analysis.reachability_result import (
    FileReachability,
    ReachabilityResult,
)
from iksha.domain.file import File
from iksha.domain.reference import (
    Reference,
    ReferenceKind,
    ResolutionStatus,
)
from iksha.domain.states import ReachabilityState
from iksha.graph.dependency import DependencyGraph

_JS_TYPES = frozenset({"js", "javascript", "mjs", "jsx"})

_WIDENING_KINDS = frozenset(
    {
        ReferenceKind.INCLUDE,
        ReferenceKind.REQUIRE,
        ReferenceKind.STYLESHEET,
        ReferenceKind.SCRIPT,
        ReferenceKind.IMPORT,
    }
)

_WIDENING_STATUSES = frozenset(
    {
        ResolutionStatus.DYNAMIC,
        ResolutionStatus.AMBIGUOUS,
    }
)

class ReachabilityAnalyzer:
    """
    Determine file reachability from known entry points.

    Entry-point discovery remains separate from graph traversal.
    """

    def __init__(
        self,
        graph: DependencyGraph,
    ) -> None:
        self.graph = graph

    def analyze(
        self,
        entry_points: tuple[File, ...],
        files: list[File],
        references: list[Reference] | None = None,
        entry_points_guessed: bool = False,
    ) -> ReachabilityResult:
        """
        Classify every supplied project file.

        When no entry points are known, reachability cannot be established,
        so every file receives UNKNOWN rather than UNREACHABLE.

        When the entry points were only guessed, a file that no guessed
        entry point reaches is UNKNOWN, never UNREACHABLE: another page
        may be opened directly by URL.
        """

        sorted_files = self._sorted_files(files)

        if not entry_points:
            return ReachabilityResult(
                entry_points=(),
                files=[
                    FileReachability(
                        file=file,
                        state=ReachabilityState.UNKNOWN,
                    )
                    for file in sorted_files
                ],
            )

        reachable = self._reachable_files(
            entry_points,
        )
        potentially_reachable = self._potentially_reachable_files(
            reachable,
            files,
            references or [],
        )

        unproven = (
            ReachabilityState.UNKNOWN
            if entry_points_guessed
            else ReachabilityState.UNREACHABLE
        )

        classifications = [
            FileReachability(
                file=file,
                state=(
                    ReachabilityState.REACHABLE
                    if file in reachable
                    else (
                        ReachabilityState.POTENTIALLY_REACHABLE
                        if file in potentially_reachable
                        else unproven
                    )
                ),
            )
            for file in sorted_files
        ]

        return ReachabilityResult(
            entry_points=entry_points,
            entry_points_guessed=entry_points_guessed,
            files=classifications,
        )

    def reachable_from(
        self,
        entry_points: list[File],
    ) -> set[File]:
        """
        Return all files reachable from the supplied entry points.

        This lower-level traversal API is retained for graph algorithms
        that need the raw reachable set.
        """

        return self._reachable_files(
            tuple(entry_points),
        )

    def is_reachable(
        self,
        file: File,
        entry_points: list[File],
    ) -> bool:
        """Return whether a file is reachable from the entry points."""

        return file in self._reachable_files(
            tuple(entry_points),
        )

    def _potentially_reachable_files(
        self,
        reachable: set[File],
        files: list[File],
        references: list[Reference],
    ) -> set[File]:
        """
        Find files that a dynamic or ambiguous reference may load.

        A DYNAMIC or AMBIGUOUS include, stylesheet, script or import
        whose source is reachable (or itself potentially reachable)
        may load any compatible file. Whatever a potentially reachable
        file statically depends on is potentially reachable too. The
        two steps repeat until nothing new is found.
        """

        widening = [
            reference
            for reference in references
            if (
                reference.kind in _WIDENING_KINDS
                and reference.status in _WIDENING_STATUSES
            )
        ]

        if not widening:
            return set()

        potential: set[File] = set()

        while True:
            live = reachable | potential

            added = {
                candidate
                for reference in widening
                if reference.source in live
                for candidate in files
                if (
                    candidate not in live
                    and self._could_load(reference, candidate)
                )
            }

            queue: deque[File] = deque(
                self._sorted_files(list(added)),
            )

            while queue:
                current = queue.popleft()

                for dependency in self.graph.dependencies_of(current):
                    if dependency not in live and dependency not in added:
                        added.add(dependency)
                        queue.append(dependency)

            if not added:
                return potential

            potential |= added

    @staticmethod
    def _could_load(
        reference: Reference,
        candidate: File,
    ) -> bool:
        """Return whether an unresolved reference could load a file."""
        if reference.candidates and candidate not in reference.candidates:
            return False
        kind = reference.kind
        file_type = candidate.file_type

        if kind in {ReferenceKind.INCLUDE, ReferenceKind.REQUIRE}:
            return file_type in {"php", "html"}

        if kind is ReferenceKind.STYLESHEET:
            return file_type == "css"

        if kind is ReferenceKind.SCRIPT:
            return file_type in _JS_TYPES

        if kind is ReferenceKind.IMPORT:
            return file_type == "css" or file_type in _JS_TYPES

        return False
    def _reachable_files(
        self,
        entry_points: tuple[File, ...],
    ) -> set[File]:
        """Traverse the dependency graph from the supplied entry points."""

        reachable: set[File] = set()

        queue: deque[File] = deque(
            self._sorted_files(
                list(entry_points),
            )
        )

        while queue:
            current = queue.popleft()

            if current in reachable:
                continue

            reachable.add(current)

            neighbors = self._sorted_files(
                list(
                    self.graph.dependencies_of(
                        current,
                    )
                )
            )

            for neighbor in neighbors:
                if neighbor not in reachable:
                    queue.append(neighbor)

        return reachable

    @staticmethod
    def _sorted_files(
        files: list[File],
    ) -> list[File]:
        """Return files in deterministic order."""

        return sorted(
            files,
            key=ReachabilityAnalyzer._file_sort_key,
        )

    @staticmethod
    def _file_sort_key(
        file: File,
    ) -> tuple[str, str]:
        """Return a deterministic file ordering key."""

        return (
            file.relative_path.lower(),
            file.relative_path,
        )
