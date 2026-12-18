from pathlib import Path

from iksha.domain.file import File
from iksha.domain.reference import Confidence, ReferenceKind
from iksha.parsing.html import HtmlParser
from iksha.source.document import SourceDocument


def make_html(tmp_path: Path, content: str):
    path = tmp_path / "index.html"
    path.write_text(content, encoding="utf-8")

    file = File(
        path=path,
        relative_path="index.html",
        file_type="html",
        size=path.stat().st_size,
    )
    document = SourceDocument(
        path=file.path,
        text=content,
        encoding="utf-8",
        byte_size=file.size,
        success=True,
        language="html",
    )
    return file, document


def test_extracts_stylesheet_script_class_and_id(tmp_path: Path):
    file, document = make_html(
        tmp_path,
        """
<link rel="stylesheet" href="css/main.css">
<script src="js/app.js"></script>
<div id="hero" class="card panel"></div>
""",
    )

    result = HtmlParser().parse(file, document)
    kinds = {
        (item.kind, item.value, item.confidence)
        for item in result.observations
    }

    assert (
        ReferenceKind.STYLESHEET,
        "css/main.css",
        Confidence.CERTAIN,
    ) in kinds
    assert (
        ReferenceKind.SCRIPT,
        "js/app.js",
        Confidence.CERTAIN,
    ) in kinds
    assert (ReferenceKind.ID, "hero", Confidence.CERTAIN) in kinds
    assert (ReferenceKind.CLASS, "card", Confidence.CERTAIN) in kinds
    assert (ReferenceKind.CLASS, "panel", Confidence.CERTAIN) in kinds


def test_dynamic_class_is_not_certain(tmp_path: Path):
    file, document = make_html(
        tmp_path,
        '<div class="<?= $class ?>"></div>',
    )

    result = HtmlParser().parse(file, document)

    assert len(result.observations) == 1
    observation = result.observations[0]
    assert observation.kind is ReferenceKind.CLASS
    assert observation.confidence is Confidence.UNKNOWN
    assert "<?=" in observation.value

from iksha.parsing.support import split_class_value


def class_observations(tmp_path: Path, markup: str):
    file, document = make_html(tmp_path, markup)
    result = HtmlParser().parse(file, document)

    return [
        (item.value, item.confidence)
        for item in result.observations
        if item.kind is ReferenceKind.CLASS
    ]


def test_static_class_next_to_dynamic_part_stays_certain(
    tmp_path: Path,
):
    assert class_observations(
        tmp_path,
        '<div class="btn <?= $x ?>"></div>',
    ) == [
        ("btn", Confidence.CERTAIN),
        ("<?= $x ?>", Confidence.UNKNOWN),
    ]


def test_partially_dynamic_token_keeps_static_fragment_as_low(
    tmp_path: Path,
):
    assert class_observations(
        tmp_path,
        '<div class="btn-<?= $size ?>"></div>',
    ) == [
        ("btn-<?= $size ?>", Confidence.UNKNOWN),
        ("btn-", Confidence.LOW),
    ]


def test_conditional_php_class_is_possible_evidence(tmp_path: Path):
    assert class_observations(
        tmp_path,
        '<div class="card <?php if ($a): ?>active<?php endif; ?> panel">'
        "</div>",
    ) == [
        ("card", Confidence.CERTAIN),
        (
            "<?php if ($a): ?>active<?php endif; ?>",
            Confidence.UNKNOWN,
        ),
        ("active", Confidence.LOW),
        ("panel", Confidence.CERTAIN),
    ]


def test_extra_whitespace_between_classes_is_ignored(tmp_path: Path):
    assert class_observations(
        tmp_path,
        '<div class="  card   panel  "></div>',
    ) == [
        ("card", Confidence.CERTAIN),
        ("panel", Confidence.CERTAIN),
    ]


def test_php_ternary_with_spaces_is_one_dynamic_token():
    tokens = split_class_value(
        "card <?= $a ? 'x' : 'y' ?>"
    )

    assert [(t.text, t.dynamic) for t in tokens] == [
        ("card", False),
        ("<?= $a ? 'x' : 'y' ?>", True),
    ]
