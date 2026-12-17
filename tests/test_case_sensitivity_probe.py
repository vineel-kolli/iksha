from pathlib import Path

from iksha.config.case_sensitivity import (
    detect_filesystem_case_sensitivity,
)
from iksha.config.model import CaseSensitivity


def test_same_file_under_toggled_name_is_insensitive(
    tmp_path: Path,
    monkeypatch,
):
    project = tmp_path / "Project"
    project.mkdir()

    monkeypatch.setattr(Path, "exists", lambda self, **kw: True)
    monkeypatch.setattr(Path, "samefile", lambda self, other: True)

    assert (
        detect_filesystem_case_sensitivity(project)
        is CaseSensitivity.INSENSITIVE
    )


def test_distinct_files_differing_by_case_are_sensitive(
    tmp_path: Path,
    monkeypatch,
):
    project = tmp_path / "Project"
    project.mkdir()

    monkeypatch.setattr(Path, "exists", lambda self, **kw: True)
    monkeypatch.setattr(Path, "samefile", lambda self, other: False)

    assert (
        detect_filesystem_case_sensitivity(project)
        is CaseSensitivity.SENSITIVE
    )


def test_missing_toggled_name_is_sensitive(tmp_path: Path):
    project = tmp_path / "Project"
    project.mkdir()

    # On a case-sensitive filesystem (Linux CI) "pROJECT" does not
    # exist; on a case-insensitive one the result is INSENSITIVE.
    expected = (
        CaseSensitivity.INSENSITIVE
        if (tmp_path / "pROJECT").exists()
        else CaseSensitivity.SENSITIVE
    )

    assert detect_filesystem_case_sensitivity(project) is expected


def test_digit_only_name_probes_the_parent(
    tmp_path: Path,
    monkeypatch,
):
    project = tmp_path / "2024"
    project.mkdir()

    base = tmp_path.resolve()
    parent_alternate = base.with_name(base.name.swapcase())
    real_exists = Path.exists

    def fake_exists(self, **kwargs):
        return self == parent_alternate or real_exists(self, **kwargs)

    monkeypatch.setattr(Path, "exists", fake_exists)
    monkeypatch.setattr(
        Path,
        "samefile",
        lambda self, other: self == parent_alternate,
    )

    assert (
        detect_filesystem_case_sensitivity(project)
        is CaseSensitivity.INSENSITIVE
    )
