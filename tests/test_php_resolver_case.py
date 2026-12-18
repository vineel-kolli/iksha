from pathlib import Path

from iksha.dependency.php_resolver import PHPDependencyResolver
from iksha.domain.reference import ReferenceKind
from iksha.domain.states import Confidence
from iksha.inventory.project_inventory import ProjectInventory
from iksha.parsing.result import Observation


def build(tmp_path: Path):
    (tmp_path / "index.php").write_text("<?php ?>", encoding="utf-8")
    (tmp_path / "header.php").write_text("<?php ?>", encoding="utf-8")

    project = ProjectInventory(tmp_path).scan()
    index = project.get_by_relative_path("index.php")
    header = project.get_by_relative_path("header.php")

    assert index is not None
    assert header is not None

    observation = Observation(
        source=index,
        kind=ReferenceKind.INCLUDE,
        value="Header.php",
        confidence=Confidence.CERTAIN,
    )

    return project, header, observation


def test_case_insensitive_include_resolves_to_authoritative_file(
    tmp_path: Path,
):
    project, header, observation = build(tmp_path)

    resolver = PHPDependencyResolver(tmp_path, case_sensitive=False)
    resolver.index_files(list(project.files.values()))

    assert resolver.resolve(observation).target is header


def test_case_sensitive_include_with_wrong_case_does_not_resolve(
    tmp_path: Path,
):
    project, _, observation = build(tmp_path)

    resolver = PHPDependencyResolver(tmp_path, case_sensitive=True)
    resolver.index_files(list(project.files.values()))

    assert resolver.resolve(observation).target is None
