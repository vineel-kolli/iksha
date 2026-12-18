"""Stable finding identifiers."""

from __future__ import annotations

import hashlib

from iksha.domain.source_location import SourceLocation

DEAD_CSS_CATEGORY = "DEADCSS"


def finding_id(
    category: str,
    finding_type: str,
    source_path: str,
    location: SourceLocation | None,
    target: str = "",
) -> str:
    """
    Return IKSHA-<CATEGORY>-<short-hash>.

    The hash covers the finding type, the project-relative source path,
    the line and column, and the target identity, so the same input
    always gives the same ID (needed for CI diffing and `explain`).
    """

    line = location.line if location is not None else 0
    column = location.column if location is not None else 0

    material = "\x1f".join(
        (
            finding_type,
            source_path.replace("\\", "/"),
            str(line),
            str(column),
            target,
        )
    )

    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()

    return f"IKSHA-{category}-{digest[:8]}"
