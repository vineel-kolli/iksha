"""
Reachability analysis for IKSHA.

Find PHP candidates that may be loaded by reachable dynamic includes.

Conservatively classify PHP candidates when a reachable include is dynamic.

Without a resolvable target, any otherwise-unreachable PHP file may be loaded.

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
    ) -> ReachabilityResult:
        """
        Classify every supplied project file.

        When no entry points are known, reachability cannot be established,
        so every file receives UNKNOWN rather than UNREACHABLE.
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

        classifications = [
            FileReachability(
                file=file,
                state=(
                    ReachabilityState.REACHABLE
                    if file in reachable
                    else (
                        ReachabilityState.POTENTIALLY_REACHABLE
                        if file in potentially_reachable
                        else ReachabilityState.UNREACHABLE
                    )
                ),
            )
            for file in sorted_files
        ]

        return ReachabilityResult(
            entry_points=entry_points,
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
        """Find PHP candidates that may be loaded by reachable dynamic includes.

        Conservatively classify PHP candidates when a reachable include is dynamic.

        Without a resolvable target, any otherwise-unreachable PHP file may be loaded."""

        dynamic_sources = {
            reference.source
            for reference in references
            if (
                reference.source in reachable
                and reference.kind in {
                    ReferenceKind.INCLUDE,
                    ReferenceKind.REQUIRE,
                }
                and reference.status is ResolutionStatus.DYNAMIC
            )
        }

        return {
            file
            for file in files
            if (
                file not in reachable
                and file.file_type == "php"
                and dynamic_sources
            )
        }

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