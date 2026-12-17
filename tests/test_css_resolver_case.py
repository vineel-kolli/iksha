from pathlib import Path

import pytest

from iksha.dependency.css_resolver import CSSDependencyResolver
from iksha.domain.reference import ReferenceKind
from iksha.domain.states import Confidence
from iksha.inventory.project_inventory import ProjectInventory
from iksha.parsing.result import Observation


def build(tmp_path: Path):
    (tmp_path / "main.css").write_text(
        '@import "Base.css";',
        encoding="utf-8",
    )
    (tmp_path / "base.css").write_text(
        ".x { color: red; }",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    main = project.get_by_relative_path("main.css")
    base = project.get_by_relative_path("base.css")

    assert main is not None
    assert base is not None

    observation = Observation(
        source=main,
        kind=ReferenceKind.IMPORT,
        value="Base.css",
        confidence=Confidence.CERTAIN,
    )

    return project, base, observation


def test_case_insensitive_import_resolves_to_authoritative_file(
    tmp_path: Path,
):
    project, base, observation = build(tmp_path)

    resolver = CSSDependencyResolver(project, case_sensitive=False)
    resolver.index_files(list(project.files.values()))

    assert resolver.resolve(observation).target is base


def test_case_sensitive_import_with_wrong_case_stays_unresolved(
    tmp_path: Path,
):
    project, _, observation = build(tmp_path)

    if (tmp_path / "Base.css").exists():
        pytest.skip("host filesystem is case-insensitive")

    resolver = CSSDependencyResolver(project, case_sensitive=True)
    resolver.index_files(list(project.files.values()))

    assert resolver.resolve(observation).target is None
