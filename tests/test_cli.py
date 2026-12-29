import json
from pathlib import Path

from iksha.cli import EXIT_FINDINGS, EXIT_OK, EXIT_USAGE, main

DEAD_PROJECT = {
    "index.php": "<p>hi</p>",
    "old.css": ".legacy { color: red; }",
}

CLEAN_PROJECT = {
    "index.php": (
        '<link rel="stylesheet" href="site.css">'
        '<p class="used">x</p>'
    ),
    "site.css": ".used { color: red; }",
}


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    return root


def test_clean_project_exits_zero_and_reports_no_findings(
    tmp_path: Path,
    capsys,
) -> None:
    write(tmp_path, CLEAN_PROJECT)

    code = main(["scan", str(tmp_path), "--entry-point", "index.php"])

    out = capsys.readouterr().out

    assert code == EXIT_OK
    assert "Findings: 0" in out
    assert "Files: 2" in out


def test_text_report_shows_guessed_entry_points_and_finding(
    tmp_path: Path,
    capsys,
) -> None:
    write(tmp_path, DEAD_PROJECT)

    main(["scan", str(tmp_path)])

    out = capsys.readouterr().out

    assert "guessed" in out
    assert "PROBABLY_DEAD_FILE" in out
    assert "old.css" in out
    assert "IKSHA-DEADCSS-" in out


def test_explain_flag_prints_full_explanation(
    tmp_path: Path,
    capsys,
) -> None:
    write(tmp_path, DEAD_PROJECT)

    main(["scan", str(tmp_path), "--explain"])

    out = capsys.readouterr().out

    assert "What:" in out
    assert "How sure:" in out


def test_json_report_is_valid_and_has_findings(
    tmp_path: Path,
    capsys,
) -> None:
    write(tmp_path, DEAD_PROJECT)

    main(
        [
            "scan",
            str(tmp_path),
            "--format",
            "json",
            "--entry-point",
            "index.php",
        ]
    )

    report = json.loads(capsys.readouterr().out)

    assert report["entryPoints"] == {
        "files": ["index.php"],
        "guessed": False,
    }
    assert report["summary"]["findings"] == 1

    finding = report["findings"][0]

    assert finding["type"] == "DEFINITELY_DEAD_FILE"
    assert finding["id"].startswith("IKSHA-DEADCSS-")
    assert finding["confidence"]["band"] == "high"
    assert finding["file"] == "old.css"
    assert str(tmp_path) not in json.dumps(report)


def test_json_report_is_identical_across_runs_and_folders(
    tmp_path: Path,
    capsys,
) -> None:
    outputs = []

    for name in ("one", "two"):
        root = write(tmp_path / name, DEAD_PROJECT)
        main(["scan", str(root), "--format", "json"])
        outputs.append(capsys.readouterr().out)

    assert outputs[0] == outputs[1]


def test_default_threshold_ignores_medium_findings(
    tmp_path: Path,
    capsys,
) -> None:
    write(tmp_path, DEAD_PROJECT)

    code = main(["scan", str(tmp_path), "--entry-point", "index.php"])
    capsys.readouterr()

    # One MEDIUM finding, default threshold is HIGH.
    assert code == EXIT_OK


def test_fail_on_medium_exits_with_findings_code(
    tmp_path: Path,
    capsys,
) -> None:
    write(tmp_path, DEAD_PROJECT)

    code = main(
        [
            "scan",
            str(tmp_path),
            "--entry-point",
            "index.php",
            "--fail-on",
            "medium",
        ]
    )
    capsys.readouterr()

    assert code == EXIT_FINDINGS


def test_missing_directory_is_a_usage_error(
    tmp_path: Path,
    capsys,
) -> None:
    code = main(["scan", str(tmp_path / "missing")])

    captured = capsys.readouterr()

    assert code == EXIT_USAGE
    assert "is not a directory" in captured.err
    assert captured.out == ""


def test_scan_never_writes_into_the_project(
    tmp_path: Path,
    capsys,
) -> None:
    write(tmp_path, DEAD_PROJECT)
    before = sorted(
        (path.relative_to(tmp_path).as_posix(), path.stat().st_mtime_ns)
        for path in tmp_path.rglob("*")
        if path.is_file()
    )

    main(["scan", str(tmp_path), "--format", "json"])
    capsys.readouterr()

    after = sorted(
        (path.relative_to(tmp_path).as_posix(), path.stat().st_mtime_ns)
        for path in tmp_path.rglob("*")
        if path.is_file()
    )

    assert before == after


MANY_UNUSED = {
    "index.php": (
        '<link rel="stylesheet" href="site.css">'
        '<p class="used">x</p>'
    ),
    "site.css": ".used { color: red; }\n"
    + "\n".join(f".gone{index} {{ color: blue; }}" for index in range(8)),
}


def test_text_report_groups_unused_selectors_by_file_and_truncates(
    tmp_path: Path,
    capsys,
) -> None:
    write(tmp_path, MANY_UNUSED)

    main(["scan", str(tmp_path), "--entry-point", "index.php"])

    out = capsys.readouterr().out

    assert out.count("site.css") == 1
    assert "8 unused selectors" in out
    assert ".gone0" in out
    assert ".gone4" in out
    assert ".gone5" not in out
    assert "... and 3 more (use --all to list them)" in out


def test_all_flag_lists_every_selector(
    tmp_path: Path,
    capsys,
) -> None:
    write(tmp_path, MANY_UNUSED)

    main(["scan", str(tmp_path), "--entry-point", "index.php", "--all"])

    out = capsys.readouterr().out

    assert ".gone7" in out
    assert "more (use --all" not in out
