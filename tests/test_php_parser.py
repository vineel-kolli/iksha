from pathlib import Path

from iksha.domain.file import File
from iksha.domain.reference import Confidence, ReferenceKind
from iksha.parsing.php import PHPParser
from iksha.source.document import SourceDocument


def make_source(tmp_path: Path, content: str):
    path = tmp_path / "index.php"
    path.write_text(content, encoding="utf-8")

    file = File(
        path=path,
        relative_path="index.php",
        file_type="php",
        size=path.stat().st_size,
    )

    document = SourceDocument(
        path=file.path,
        text=content,
        encoding="utf-8",
        byte_size=path.stat().st_size,
        success=True,
    )

    return file, document


def test_finds_include(tmp_path: Path):
    file, document = make_source(
        tmp_path,
        '<?php include "header.php"; ?>',
    )

    result = PHPParser().parse(file, document)

    assert result.success is True
    assert len(result.observations) == 1

    observation = result.observations[0]

    assert observation.kind == ReferenceKind.INCLUDE
    assert observation.value == "header.php"
    assert observation.source is file
    assert observation.confidence == Confidence.CERTAIN


def test_finds_include_once(tmp_path: Path):
    file, document = make_source(
        tmp_path,
        "<?php include_once 'header.php'; ?>",
    )

    result = PHPParser().parse(file, document)

    assert len(result.observations) == 1

    observation = result.observations[0]

    assert observation.kind == ReferenceKind.INCLUDE
    assert observation.value == "header.php"


def test_finds_require(tmp_path: Path):
    file, document = make_source(
        tmp_path,
        '<?php require "config.php"; ?>',
    )

    result = PHPParser().parse(file, document)

    assert len(result.observations) == 1

    observation = result.observations[0]

    assert observation.kind == ReferenceKind.REQUIRE
    assert observation.value == "config.php"


def test_finds_require_once(tmp_path: Path):
    file, document = make_source(
        tmp_path,
        "<?php require_once 'bootstrap.php'; ?>",
    )

    result = PHPParser().parse(file, document)

    assert len(result.observations) == 1

    observation = result.observations[0]

    assert observation.kind == ReferenceKind.REQUIRE
    assert observation.value == "bootstrap.php"


def test_finds_multiple_php_references(tmp_path: Path):
    content = """<?php
include "header.php";
include_once "nav.php";
require "config.php";
require_once "bootstrap.php";
?>"""

    file, document = make_source(
        tmp_path,
        content,
    )

    result = PHPParser().parse(file, document)

    assert len(result.observations) == 4

    assert [
        observation.kind
        for observation in result.observations
    ] == [
        ReferenceKind.INCLUDE,
        ReferenceKind.INCLUDE,
        ReferenceKind.REQUIRE,
        ReferenceKind.REQUIRE,
    ]

    assert [
        observation.value
        for observation in result.observations
    ] == [
        "header.php",
        "nav.php",
        "config.php",
        "bootstrap.php",
    ]


def test_preserves_source_location(tmp_path: Path):
    content = """<?php

echo "Hello";

include "header.php";

?>"""

    file, document = make_source(
        tmp_path,
        content,
    )

    result = PHPParser().parse(file, document)

    assert len(result.observations) == 1

    observation = result.observations[0]

    assert observation.location is not None
    assert observation.location.line == 5
    assert observation.location.column > 0


def test_handles_double_and_single_quotes(tmp_path: Path):
    content = """<?php
include "header.php";
require 'config.php';
?>"""

    file, document = make_source(
        tmp_path,
        content,
    )

    result = PHPParser().parse(file, document)

    assert len(result.observations) == 2

    assert result.observations[0].value == "header.php"
    assert result.observations[1].value == "config.php"


def test_ignores_similar_words_inside_strings(tmp_path: Path):
    content = """<?php
echo 'include "fake.php";';
echo "require 'fake2.php';";
?>"""

    file, document = make_source(
        tmp_path,
        content,
    )

    result = PHPParser().parse(file, document)

    assert result.observations == []


def test_ignores_comments(tmp_path: Path):
    content = """<?php
// include "fake.php";
/* require "fake2.php"; */

include "real.php";
?>"""

    file, document = make_source(
        tmp_path,
        content,
    )

    result = PHPParser().parse(file, document)

    assert len(result.observations) == 1
    assert result.observations[0].value == "real.php"


def test_dynamic_reference_is_not_claimed_as_resolved(
    tmp_path: Path,
):
    content = """<?php
$template = "header.php";
include $template;
?>"""

    file, document = make_source(
        tmp_path,
        content,
    )

    result = PHPParser().parse(file, document)

    assert len(result.observations) == 1

    observation = result.observations[0]

    assert observation.kind == ReferenceKind.INCLUDE
    assert observation.value == "$template"
    assert observation.confidence != Confidence.CERTAIN


def test_parser_does_not_resolve_files(tmp_path: Path):
    content = '<?php include "missing.php"; ?>'

    file, document = make_source(
        tmp_path,
        content,
    )

    result = PHPParser().parse(file, document)

    observation = result.observations[0]

    assert observation.value == "missing.php"
    assert observation.source is file


def test_parser_handles_empty_document(tmp_path: Path):
    file, document = make_source(
        tmp_path,
        "",
    )

    result = PHPParser().parse(file, document)

    assert result.success is True
    assert result.observations == []
    assert result.diagnostics == []


def test_parser_handles_php_and_html_mixed_content(
    tmp_path: Path,
):
    content = """<!DOCTYPE html>
<html>
<body>
<?php include "header.php"; ?>
<h1>Hello</h1>
<?php require_once "footer.php"; ?>
</body>
</html>"""

    file, document = make_source(
        tmp_path,
        content,
    )

    result = PHPParser().parse(file, document)

    assert len(result.observations) == 2

    assert result.observations[0].value == "header.php"
    assert result.observations[1].value == "footer.php"


def test_apostrophe_in_html_does_not_hide_later_include(
    tmp_path: Path,
):
    file, document = make_source(
        tmp_path,
        "<p>Don't panic</p> <?php include 'a.php'; ?>",
    )

    result = PHPParser().parse(file, document)

    assert [o.value for o in result.observations] == ["a.php"]


def test_hash_in_html_does_not_hide_later_include(tmp_path: Path):
    file, document = make_source(
        tmp_path,
        "<a href=#top>Top</a> <?php include 'a.php'; ?>",
    )

    result = PHPParser().parse(file, document)

    assert [o.value for o in result.observations] == ["a.php"]


def test_double_slash_in_html_does_not_hide_later_include(
    tmp_path: Path,
):
    file, document = make_source(
        tmp_path,
        "<p>see http://example.com</p> <?php include 'a.php'; ?>",
    )

    result = PHPParser().parse(file, document)

    assert [o.value for o in result.observations] == ["a.php"]


def test_include_word_in_html_text_is_not_a_reference(
    tmp_path: Path,
):
    file, document = make_source(
        tmp_path,
        '<p>Prices include tax</p><p>require "x.php"</p>',
    )

    result = PHPParser().parse(file, document)

    assert result.observations == []


def test_variable_or_method_named_include_is_not_a_reference(
    tmp_path: Path,
):
    file, document = make_source(
        tmp_path,
        "<?php $include = 1; echo $include; "
        "$obj->include('x.php'); Foo::require('y.php'); ?>",
    )

    result = PHPParser().parse(file, document)

    assert result.observations == []


def test_close_tag_in_comment_returns_to_html(tmp_path: Path):
    file, document = make_source(
        tmp_path,
        '<?php // note ?>\n<p>include "x.php"</p>',
    )

    result = PHPParser().parse(file, document)

    assert result.observations == []


def test_dynamic_include_stops_at_close_tag(tmp_path: Path):
    file, document = make_source(
        tmp_path,
        "<?php include $page ?><p>after</p>",
    )

    result = PHPParser().parse(file, document)

    assert [o.value for o in result.observations] == ["$page"]


def test_location_line_accounts_for_html_before_php(tmp_path: Path):
    file, document = make_source(
        tmp_path,
        "<h1>Hi</h1>\n<p>x</p>\n<?php include 'a.php'; ?>",
    )

    result = PHPParser().parse(file, document)

    assert result.observations[0].location.line == 3


def test_file_without_php_tags_has_no_references(tmp_path: Path):
    file, document = make_source(
        tmp_path,
        'include "a.php";',
    )

    result = PHPParser().parse(file, document)

    assert result.observations == []

def parse_one(tmp_path: Path, code: str):
    file, document = make_source(tmp_path, code)
    result = PHPParser().parse(file, document)

    assert len(result.observations) == 1

    return result.observations[0]


def test_concatenated_include_is_dynamic_not_certain(tmp_path: Path):
    observation = parse_one(
        tmp_path,
        "<?php include 'pages/' . $page . '.php'; ?>",
    )

    assert observation.value == "'pages/' . $page . '.php'"
    assert observation.confidence is Confidence.UNKNOWN


def test_dirname_expression_is_read_in_full(tmp_path: Path):
    observation = parse_one(
        tmp_path,
        "<?php include dirname(__FILE__) . '/a.php'; ?>",
    )

    assert observation.value == "dirname(__FILE__) . '/a.php'"
    assert observation.confidence is Confidence.HIGH


def test_multiline_expression_is_read_in_full(tmp_path: Path):
    observation = parse_one(
        tmp_path,
        "<?php\ninclude __DIR__\n    . '/includes/a.php';\n?>",
    )

    assert observation.value == "__DIR__ . '/includes/a.php'"
    assert observation.confidence is Confidence.HIGH


def test_concatenation_spacing_is_normalized(tmp_path: Path):
    observation = parse_one(
        tmp_path,
        "<?php require __DIR__.'/a.php'; ?>",
    )

    assert observation.value == "__DIR__ . '/a.php'"


def test_parenthesized_literal_is_certain(tmp_path: Path):
    observation = parse_one(tmp_path, "<?php include('a.php'); ?>")

    assert observation.value == "a.php"
    assert observation.confidence is Confidence.CERTAIN


def test_parenthesized_static_expression_is_unwrapped(tmp_path: Path):
    observation = parse_one(
        tmp_path,
        "<?php require_once(__DIR__ . '/a.php'); ?>",
    )

    assert observation.value == "__DIR__ . '/a.php'"
    assert observation.confidence is Confidence.HIGH


def test_constant_expression_is_unknown(tmp_path: Path):
    observation = parse_one(
        tmp_path,
        "<?php include BASE_PATH . '/h.php'; ?>",
    )

    assert observation.value == "BASE_PATH . '/h.php'"
    assert observation.confidence is Confidence.UNKNOWN


def test_interpolated_double_quoted_path_is_dynamic(tmp_path: Path):
    observation = parse_one(
        tmp_path,
        '<?php include "$dir/a.php"; ?>',
    )

    assert observation.value == '"$dir/a.php"'
    assert observation.confidence is Confidence.UNKNOWN


def test_escaped_dollar_in_double_quotes_is_still_literal(
    tmp_path: Path,
):
    observation = parse_one(
        tmp_path,
        r'<?php include "price\$.php"; ?>',
    )

    assert observation.confidence is Confidence.CERTAIN


def test_error_suppression_operator_is_ignored(tmp_path: Path):
    observation = parse_one(tmp_path, "<?php @include 'a.php'; ?>")

    assert observation.value == "a.php"


def test_include_followed_by_or_die_keeps_only_the_path(
    tmp_path: Path,
):
    observation = parse_one(
        tmp_path,
        "<?php include 'a.php' or die('missing'); ?>",
    )

    assert observation.value == "a.php"


def test_include_inside_if_condition(tmp_path: Path):
    observation = parse_one(
        tmp_path,
        "<?php if (include 'a.php') { echo 1; } ?>",
    )

    assert observation.value == "a.php"


def test_both_branches_of_ternary_include_are_found(tmp_path: Path):
    file, document = make_source(
        tmp_path,
        "<?php $x ? include 'a.php' : include 'b.php'; ?>",
    )

    result = PHPParser().parse(file, document)

    assert [o.value for o in result.observations] == ["a.php", "b.php"]
    assert all(
        o.confidence is Confidence.CERTAIN
        for o in result.observations
    )


def test_comment_inside_expression_is_dropped(tmp_path: Path):
    observation = parse_one(
        tmp_path,
        "<?php include 'a.php' /* why */; ?>",
    )

    assert observation.value == "a.php"


def test_function_call_arguments_do_not_end_the_expression(
    tmp_path: Path,
):
    observation = parse_one(
        tmp_path,
        "<?php include get_path('a', 'b') . '.php'; ?>",
    )

    assert observation.value == "get_path('a', 'b') . '.php'"
    assert observation.confidence is Confidence.UNKNOWN
