"""
Finding model for IKSHA.

A finding is the final, user-facing statement about one issue. It
always carries severity and confidence as two independent values, a
stable ID, and an explanation a developer can read without knowing how
the engine works.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from iksha.domain.confidence import ConfidenceScore
from iksha.domain.file import File
from iksha.domain.source_location import SourceLocation
from iksha.domain.states import Severity


class FindingType(str, Enum):
    """Kinds of finding the engine can produce."""

    DEFINITELY_DEAD_FILE = "DEFINITELY_DEAD_FILE"
    PROBABLY_DEAD_FILE = "PROBABLY_DEAD_FILE"
    POSSIBLY_DEAD_FILE = "POSSIBLY_DEAD_FILE"
    UNUSED_SELECTOR = "UNUSED_SELECTOR"


@dataclass(frozen=True)
class Finding:
    """One reported issue, with its evidence and explanation."""

    id: str
    type: FindingType
    severity: Severity
    confidence: ConfidenceScore
    source: File
    message: str
    explanation: str
    location: SourceLocation | None = None
    evidence: tuple[str, ...] = ()
    related_files: tuple[File, ...] = ()
    related_entities: tuple[str, ...] = ()
