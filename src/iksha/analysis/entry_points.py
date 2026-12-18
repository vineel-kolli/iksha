"""
Entry-point resolution for IKSHA.
"""

import posixpath

from iksha.domain.file import File
from iksha.domain.project import Project

GUESSED_ENTRY_POINTS = ("index.php", "index.html")
class EntryPointResolver:
    """
    Resolve configured project entry points to authoritative File objects.

    Entry-point discovery is configuration-driven. resolve() never
    guesses. guess() is a separate, explicit fallback for projects with
    no usable configuration.
    """

    def __init__(
        self,
        project: Project,
    ) -> None:
        self.project = project

    def resolve(
        self,
        entry_points: tuple[str, ...],
    ) -> tuple[File, ...]:
        """
        Resolve configured entry-point paths.

        Paths are interpreted relative to the project root. Only files
        already present in the authoritative Project inventory are returned.
        Invalid or missing paths are ignored.
        """

        resolved: list[File] = []
        seen: set[File] = set()

        for raw in entry_points:
            normalized = self._normalize(raw)

            if not normalized:
                continue

            file = self.project.get_by_relative_path(
                normalized,
            )

            if file is None or file in seen:
                continue

            seen.add(file)
            resolved.append(file)

        return tuple(resolved)
    def guess(self) -> tuple[File, ...]:
        """
        Guess entry points when none are configured.

        Only index.php and index.html at the project root are tried.
        The caller must report the result as guessed.
        """

        return self.resolve(GUESSED_ENTRY_POINTS)
    @staticmethod
    def _normalize(
        value: str,
    ) -> str:
        """
        Normalize a configured entry-point path to a root-relative one.

        Paths that point outside the project are rejected (empty).
        """

        path = value.strip().replace("\\", "/")

        while path.startswith("./"):
            path = path[2:]

        path = path.lstrip("/")

        if not path:
            return ""

        path = posixpath.normpath(path)

        if path in {".", ".."} or path.startswith("../"):
            return ""

        return path
