from pathlib import Path

from iksha.analysis.factory import create_analysis_pipeline
from iksha.domain.project import Project
from iksha.inventory.project_inventory import ProjectInventory
from iksha.parsing.defaults import register_default_parsers
from iksha.source.loader import SourceLoader
from dataclasses import replace

from iksha.config.loader import load_config
from iksha.parsing.result import Diagnostic

def create_project(tmp_path: Path) -> Project:
    """Create a minimal project for factory tests."""

    (tmp_path / "index.php").write_text(
        '<?php include "header.php"; ?>',
        encoding="utf-8",
    )

    (tmp_path / "header.php").write_text(
        "<?php echo 1; ?>",
        encoding="utf-8",
    )

    return ProjectInventory(
        tmp_path,
    ).scan()


def test_factory_creates_analysis_pipeline(
    tmp_path: Path,
) -> None:
    project = create_project(
        tmp_path,
    )

    pipeline = create_analysis_pipeline(
        project,
    )

    result = pipeline.run()

    assert result.config is not None
    assert len(result.references) == 1

    edge_list = list(
        result.graph.edges()
    )

    assert len(edge_list) == 1


def test_factory_accepts_custom_components(
    tmp_path: Path,
) -> None:
    project = create_project(
        tmp_path,
    )

    parser_registry = register_default_parsers()
    source_loader = SourceLoader(
        max_file_size_mb=1,
    )

    pipeline = create_analysis_pipeline(
        project,
        parser_registry=parser_registry,
        source_loader=source_loader,
    )

    assert pipeline.project is project
    assert pipeline.parser_registry is parser_registry
    assert pipeline.source_loader is source_loader


def test_factory_applies_configured_max_file_size(
    tmp_path: Path,
) -> None:

    project = create_project(tmp_path)
    config = load_config(project.root).config

    config = replace(
        config,
        max_file_size_mb=1 / (1024 * 1024),
    )

    pipeline = create_analysis_pipeline(
        project,
        config=config,
    )

    assert pipeline.source_loader.max_file_size_bytes == 1



def test_factory_reports_config_diagnostics(tmp_path: Path) -> None:
    (tmp_path / "iksha.config.json").write_text(
        '{"bogusKey": 1, "maxFileSizeMB": -5}',
        encoding="utf-8",
    )
    (tmp_path / "index.php").write_text(
        "<p>hi</p>",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    result = create_analysis_pipeline(project).run()

    messages = [diagnostic.message for diagnostic in result.diagnostics]

    assert any("bogusKey" in message for message in messages)
    assert any("maxFileSizeMB" in message for message in messages)


def test_factory_passes_through_supplied_config_diagnostics(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.php").write_text(
        "<p>hi</p>",
        encoding="utf-8",
    )

    project = ProjectInventory(tmp_path).scan()
    config = load_config(tmp_path).config

    result = create_analysis_pipeline(
        project,
        config=config,
        config_diagnostics=[
            Diagnostic(message="from caller", severity="warning"),
        ],
    ).run()

    assert any(
        diagnostic.message == "from caller"
        for diagnostic in result.diagnostics
    )
