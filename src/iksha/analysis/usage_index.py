"""
Lookup indexes for selector usage analysis.

Selector usage used to search every HTML document once per CSS
selector, which is quadratic in project size. This index is built once
per analysis and lets each selector skip documents that cannot match.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from iksha.domain.file import File
from iksha.parsing.html_document import HtmlDocument


@dataclass(frozen=True)
class DocumentIndex:
    """Tags, classes and IDs present in one HTML document."""

    tags: frozenset[str]
    classes: frozenset[str]
    ids: frozenset[str]

    @classmethod
    def from_document(cls, document: HtmlDocument) -> DocumentIndex:
        tags: set[str] = set()
        classes: set[str] = set()
        ids: set[str] = set()

        for element in document.all_elements():
            tags.add(element.tag)
            classes.update(element.classes)

            if element.element_id is not None:
                ids.add(element.element_id)

        return cls(
            tags=frozenset(tags),
            classes=frozenset(classes),
            ids=frozenset(ids),
        )


@dataclass(frozen=True)
class HtmlIndex:
    """Per-document indexes plus the tags present anywhere."""

    documents: Mapping[File, DocumentIndex]
    tags: frozenset[str]

    @classmethod
    def from_documents(
        cls,
        html_documents: Mapping[File, HtmlDocument],
    ) -> HtmlIndex:
        documents = {
            file: DocumentIndex.from_document(document)
            for file, document in html_documents.items()
        }

        tags: set[str] = set()

        for index in documents.values():
            tags.update(index.tags)

        return cls(
            documents=documents,
            tags=frozenset(tags),
        )

    def candidates(
        self,
        tags: Iterable[str],
        classes: Iterable[str],
        ids: Iterable[str],
    ) -> tuple[File, ...]:
        """
        Return documents that contain every required tag, class and ID.

        A document missing any of them cannot contain a matching
        element, so it never needs to be searched.
        """

        required_tags = frozenset(tags)
        required_classes = frozenset(classes)
        required_ids = frozenset(ids)

        return tuple(
            file
            for file, index in self.documents.items()
            if (
                required_tags <= index.tags
                and required_classes <= index.classes
                and required_ids <= index.ids
            )
        )
