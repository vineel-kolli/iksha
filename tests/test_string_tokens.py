from pathlib import Path

from iksha.domain.file import File
from iksha.domain.states import Confidence
from iksha.parsing.string_tokens import (
    MAX_SAMPLES_PER_TOKEN,
    StringTokenIndex,
    inline_blocks,
    iter_string_literals,
    mask_outside_blocks
)

def make_file(name: str = "app.js") -> File:
    return File(
        path=Path(name),
        relative_path=name,
        file_type=Path(name).suffix.lstrip("."),
    )


def contents(text: str, language: str) -> list[str]:
    return [c for c, _ in iter_string_literals(text, language)]


def test_js_string_literals_of_all_quote_styles():
    assert contents("a('x'); b(\"y\"); c(`z`);", "js") == ["x", "y", "z"]


def test_js_comments_are_skipped():
    text = "// 'no'\n/* 'no' */ 'yes'"

    assert contents(text, "js") == ["yes"]


def test_js_template_with_interpolation_is_skipped():
    assert contents("`a-${x}` + `b`", "js") == ["b"]


def test_unterminated_string_is_ignored():
    assert contents("x = 'oops", "js") == []


def test_escaped_quote_does_not_end_string():
    assert contents(r"x = 'it\'s card';", "js") == [r"it\'s card"]


def test_php_only_scans_inside_php_regions():
    text = "<p class=\"html\">'outside'</p><?php $a = 'btn primary'; ?>"

    assert contents(text, "php") == ["btn primary"]


def test_php_hash_and_line_comments_are_skipped():
    text = "<?php # 'no'\n// 'no'\n$a = 'yes'; ?>"

    assert contents(text, "php") == ["yes"]


def test_php_heredoc_is_not_scanned_as_strings():
    text = "<?php $a = <<<EOT\n'no'\nEOT;\n$b = 'yes'; ?>"

    assert contents(text, "php") == ["yes"]


def test_index_records_class_like_words_at_low_confidence():
    index = StringTokenIndex()
    index.add_text(make_file(), "el.className = 'card is-open';", "js")

    hits = index.lookup("card")

    assert len(hits) == 1
    assert hits[0].confidence is Confidence.LOW
    assert index.lookup("is-open")
    assert index.lookup("missing") == ()


def test_index_ignores_non_class_words():
    index = StringTokenIndex()
    index.add_text(
        make_file(),
        "x = 'a.b 12px $var {x} http://z';",
        "js",
    )

    assert len(index) == 0


def test_index_keeps_one_sample_per_file_and_caps_samples():
    index = StringTokenIndex()

    index.add_text(make_file("one.js"), "a('card'); b('card');", "js")

    assert len(index.lookup("card")) == 1

    for number in range(MAX_SAMPLES_PER_TOKEN + 3):
        index.add_text(
            make_file(f"f{number}.js"),
            "a('card');",
            "js",
        )

    assert len(index.lookup("card")) == MAX_SAMPLES_PER_TOKEN


def test_index_uses_locator_with_base_offset():
    index = StringTokenIndex()
    seen: list[int] = []

    def locate(offset: int):
        seen.append(offset)
        return None

    index.add_text(
        make_file(),
        "'card'",
        "js",
        locate=locate,
        base_offset=100,
    )

    assert seen == [101]


def test_inline_blocks_extracts_script_and_style_content():
    text = (
        "<style>.a{}</style><p></p>"
        "<script src='x.js'></script>"
        "<SCRIPT type='module'>go('card');</SCRIPT>"
    )

    scripts = [content for content, _ in inline_blocks(text, "script")]
    styles = [content for content, _ in inline_blocks(text, "style")]

    assert scripts == ["", "go('card');"]
    assert styles == [".a{}"]


def test_class_attribute_inside_string_is_indexed():
    index = StringTokenIndex()
    index.add_text(
        make_file(),
        "html = '<li class=\"item hot\">' + \"<b class='x'>\";",
        "js",
    )

    assert index.lookup("item")
    assert index.lookup("hot")
    assert index.lookup("x")
    assert index.lookup("li") == ()


def test_escaped_class_attribute_in_php_string_is_indexed():
    index = StringTokenIndex()
    index.add_text(
        make_file("a.php"),
        '<?php echo "<div class=\\"card wide\\">"; ?>',
        "php",
    )

    assert index.lookup("card")
    assert index.lookup("wide")


def test_non_javascript_script_blocks_are_skipped():
    text = (
        '<script type="application/ld+json">{"a":"b"}</script>'
        "<script>go('card');</script>"
    )

    assert [c for c, _ in inline_blocks(text, "script")] == [
        "go('card');",
    ]


def test_mask_outside_blocks_preserves_offsets_and_lines():
    text = "<p>\nhi</p>\n<script>\nrun('x');\n</script>\n<b></b>"

    masked = mask_outside_blocks(text, "script")

    assert masked is not None
    assert len(masked) == len(text)
    assert masked.count("\n") == text.count("\n")
    assert masked.index("run('x');") == text.index("run('x');")
    assert "<p>" not in masked


def test_mask_returns_none_without_blocks():
    assert mask_outside_blocks("<p>hi</p>", "script") is None




def test_tags_and_ids_in_strings_are_indexed_at_low_confidence():
    index = StringTokenIndex()
    source = make_file("app.js")

    index.add_text(
        source,
        "a.innerHTML = '<ul><li id=\"row\">x</li></ul>';"
        " document.createElement('span');",
        "js",
    )

    for tag in ("ul", "li", "span"):
        assert index.lookup_tag(tag)[0].confidence is Confidence.LOW

    assert index.lookup_id("row")
    assert not index.lookup_tag("table")
