from pathlib import Path

from iksha.config.loader import load_config


def test_entry_points_keep_leading_dots_in_names(tmp_path: Path):
    (tmp_path / "iksha.config.json").write_text(
        '{"entryPoints": ['
        '".hidden/index.php", "./a.php", "sub//b.php",'
        ' "\\\\win\\\\c.php", ".", "./a.php"]}',
        encoding="utf-8",
    )

    config = load_config(tmp_path).config

    assert config.entry_points == (
        ".hidden/index.php",
        "a.php",
        "sub/b.php",
        "win/c.php",
    )


def test_non_finite_max_file_size_is_rejected(tmp_path: Path):
    baseline = load_config(tmp_path).config.max_file_size_mb

    (tmp_path / "iksha.config.json").write_text(
        '{"maxFileSizeMB": NaN}',
        encoding="utf-8",
    )

    loaded = load_config(tmp_path)

    assert loaded.config.max_file_size_mb == baseline
    assert any(
        "maxFileSizeMB" in diagnostic.message
        for diagnostic in loaded.diagnostics
    )

    (tmp_path / "iksha.config.json").write_text(
        '{"maxFileSizeMB": Infinity}',
        encoding="utf-8",
    )

    assert load_config(tmp_path).config.max_file_size_mb == baseline
