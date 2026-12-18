from pathlib import Path

from iksha.analysis.factory import create_analysis_pipeline
from iksha.config.loader import load_config
from iksha.domain.states import DeadCodeState
from iksha.inventory.project_inventory import ProjectInventory


def run(
    tmp_path: Path,
    files: dict[str, str],
    entry_points: list[str] | None = None,
):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    project = ProjectInventory(tmp_path).scan()

    config = None

    if entry_points is not None:
        config = load_config(
            tmp_path,
            cli_overrides={"entryPoints": entry_points},
        ).config

    result = create_analysis_pipeline(project, config=config).run()

    return project, result


def state(project, result, name: str) -> DeadCodeState:
    file = project.get_by_relative_path(name)
    assert file is not None

    return result.dead_code.state_for(file)


def test_unlinked_unused_stylesheet_is_definitely_dead_with_real_entry(
    tmp_path: Path,
) -> None:
    project, result = run(
        tmp_path,
        {
            "index.php": "<?php echo 1; ?><p>hi</p>",
            "old.css": ".legacy { color: red; }",
        },
        entry_points=["index.php"],
    )

    assert state(project, result, "old.css") is DeadCodeState.DEFINITELY_DEAD


def test_guessed_entry_points_never_give_definitely_dead(
    tmp_path: Path,
) -> None:
    project, result = run(
        tmp_path,
        {
            "index.php": "<?php echo 1; ?><p>hi</p>",
            "old.css": ".legacy { color: red; }",
        },
    )

    assert state(project, result, "old.css") is DeadCodeState.PROBABLY_DEAD


def test_linked_stylesheet_is_not_dead_even_if_selectors_unused(
    tmp_path: Path,
) -> None:
    project, result = run(
        tmp_path,
        {
            "index.php": '<link rel="stylesheet" href="site.css"><p>x</p>',
            "site.css": ".never { color: red; }",
        },
        entry_points=["index.php"],
    )

    assert state(project, result, "site.css") is DeadCodeState.NOT_DEAD


def test_stylesheet_without_selectors_is_unknown(
    tmp_path: Path,
) -> None:
    project, result = run(
        tmp_path,
        {
            "index.php": "<p>x</p>",
            "fonts.css": "@font-face { font-family: X; src: url(x.woff); }",
        },
        entry_points=["index.php"],
    )

    assert state(project, result, "fonts.css") is DeadCodeState.UNKNOWN


def test_dynamic_class_blocks_definitely_dead(
    tmp_path: Path,
) -> None:
    project, result = run(
        tmp_path,
        {
            "index.php": '<p class="<?= $cls ?>">x</p>',
            "old.css": ".card { color: red; }",
        },
        entry_points=["index.php"],
    )

    assert state(project, result, "old.css") is DeadCodeState.POSSIBLY_DEAD


def test_dynamic_stylesheet_loader_blocks_definitely_dead(
    tmp_path: Path,
) -> None:
    project, result = run(
        tmp_path,
        {
            "index.php": '<link rel="stylesheet" href="<?= $theme ?>.css">',
            "dark.css": ".dark { color: white; }",
        },
        entry_points=["index.php"],
    )

    assert state(project, result, "dark.css") is DeadCodeState.POSSIBLY_DEAD


def test_results_are_sorted_by_path(
    tmp_path: Path,
) -> None:
    _, result = run(
        tmp_path,
        {
            "index.php": "<p>x</p>",
            "b.css": ".b{}",
            "a.css": ".a{}",
        },
        entry_points=["index.php"],
    )

    assert [item.file.relative_path for item in result.dead_code.files] == [
        "a.css",
        "b.css",
    ]
