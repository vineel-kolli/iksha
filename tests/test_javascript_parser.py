from pathlib import Path

from iksha.domain.file import File
from iksha.domain.reference import Confidence, ReferenceKind
from iksha.parsing.javascript import JavascriptParser
from iksha.source.document import SourceDocument


def make_js(tmp_path: Path, content: str):
    path = tmp_path / "app.js"
    path.write_text(content, encoding="utf-8")

    file = File(
        path=path,
        relative_path="app.js",
        file_type="javascript",
        size=path.stat().st_size,
    )
    document = SourceDocument(
        path=file.path,
        text=content,
        encoding="utf-8",
        byte_size=file.size,
        success=True,
        language="javascript",
    )
    return file, document


def test_extracts_js_imports_and_dom_usage(tmp_path: Path):
    file, document = make_js(
        tmp_path,
        """
import helper from "./utils.js";
import("./lazy.js");
document.querySelector(".sidebar-open");
document.getElementById("modal");
element.classList.add("active");
element.className = "hero";
element.setAttribute("class", "card");
""",
    )

    result = JavascriptParser().parse(file, document)
    kinds = {
        (item.kind, item.value)
        for item in result.observations
    }

    assert (ReferenceKind.IMPORT, "./utils.js") in kinds
    assert (ReferenceKind.IMPORT, "./lazy.js") in kinds
    assert (ReferenceKind.DOM_SELECTOR, ".sidebar-open") in kinds
    assert (ReferenceKind.ID, "modal") in kinds
    assert (ReferenceKind.CLASS, "active") in kinds
    assert (ReferenceKind.CLASS, "hero") in kinds
    assert (ReferenceKind.CLASS, "card") in kinds


def test_dynamic_classlist_is_preserved(tmp_path: Path):
    file, document = make_js(
        tmp_path,
        "element.classList.add(className);",
    )

    result = JavascriptParser().parse(file, document)

    assert len(result.observations) == 1
    observation = result.observations[0]
    assert observation.kind is ReferenceKind.CLASS
    assert observation.confidence is Confidence.UNKNOWN


def test_ternary_class_names_are_both_recorded(tmp_path: Path):
    file, document = make_js(
        tmp_path,
        'element.classList.add(on ? "active" : "hidden");',
    )

    result = JavascriptParser().parse(file, document)
    values = [item.value for item in result.observations]

    assert values == ["active", "hidden"]
    assert all(
        item.confidence is Confidence.LOW
        for item in result.observations
    )


def test_comments_are_ignored(tmp_path: Path):
    file, document = make_js(
        tmp_path,
        """
// document.querySelector(".nope")
/* classList.add("nope") */
document.querySelector(".yes");
""",
    )

    result = JavascriptParser().parse(file, document)

    assert [
        item.value for item in result.observations
    ] == [".yes"]


def observed(tmp_path: Path, code: str):
    file, document = make_js(tmp_path, code)
    result = JavascriptParser().parse(file, document)

    return [
        (item.kind, item.value, item.confidence)
        for item in result.observations
    ]


def test_classname_string_is_split_into_atomic_classes(tmp_path: Path):
    assert observed(
        tmp_path,
        'element.className = "hero card";',
    ) == [
        (ReferenceKind.CLASS, "hero", Confidence.CERTAIN),
        (ReferenceKind.CLASS, "card", Confidence.CERTAIN),
    ]


def test_classlist_add_with_several_literals_is_certain(
    tmp_path: Path,
):
    assert observed(
        tmp_path,
        'el.classList.add("a", "b");',
    ) == [
        (ReferenceKind.CLASS, "a", Confidence.CERTAIN),
        (ReferenceKind.CLASS, "b", Confidence.CERTAIN),
    ]


def test_concatenated_class_is_dynamic_not_certain(tmp_path: Path):
    assert observed(
        tmp_path,
        'el.classList.add("btn-" + size);',
    ) == [
        (ReferenceKind.CLASS, "", Confidence.UNKNOWN),
        (ReferenceKind.CLASS, "btn-", Confidence.LOW),
    ]


def test_template_literal_class_is_dynamic(tmp_path: Path):
    assert observed(
        tmp_path,
        "el.classList.add(`btn-${size}`);",
    ) == [
        (ReferenceKind.CLASS, "", Confidence.UNKNOWN),
        (ReferenceKind.CLASS, "btn-", Confidence.LOW),
    ]


def test_strings_in_nested_calls_are_not_class_names(tmp_path: Path):
    assert observed(
        tmp_path,
        'el.classList.add(helper("x"));',
    ) == [
        (ReferenceKind.CLASS, "", Confidence.UNKNOWN),
    ]


def test_toggle_force_argument_is_not_a_class(tmp_path: Path):
    assert observed(
        tmp_path,
        'el.classList.toggle("open", isOpen);',
    ) == [
        (ReferenceKind.CLASS, "open", Confidence.CERTAIN),
    ]


def test_classname_comparison_is_not_an_assignment(tmp_path: Path):
    assert observed(
        tmp_path,
        'if (el.className == "x") { go(); }',
    ) == []


def test_classname_append_is_class_evidence(tmp_path: Path):
    assert observed(
        tmp_path,
        'el.className += " active";',
    ) == [
        (ReferenceKind.CLASS, "active", Confidence.CERTAIN),
    ]


def test_classname_concatenation_is_dynamic(tmp_path: Path):
    assert observed(
        tmp_path,
        'el.className = "a " + size;',
    ) == [
        (ReferenceKind.CLASS, "", Confidence.UNKNOWN),
        (ReferenceKind.CLASS, "a", Confidence.LOW),
    ]


def test_multiline_concatenation_is_dynamic(tmp_path: Path):
    assert observed(
        tmp_path,
        'el.className = "a " +\n    size;',
    ) == [
        (ReferenceKind.CLASS, "", Confidence.UNKNOWN),
        (ReferenceKind.CLASS, "a", Confidence.LOW),
    ]


def test_assignment_without_semicolon_ends_at_newline(tmp_path: Path):
    assert observed(
        tmp_path,
        'el.className = "hero"\nnext();',
    ) == [
        (ReferenceKind.CLASS, "hero", Confidence.CERTAIN),
    ]


def test_jsx_class_attribute_is_still_class_evidence(tmp_path: Path):
    assert observed(
        tmp_path,
        'const a = <div className="card" id="x"></div>;',
    ) == [
        (ReferenceKind.CLASS, "card", Confidence.CERTAIN),
    ]


def test_dynamic_set_attribute_value_is_unknown(tmp_path: Path):
    assert observed(
        tmp_path,
        'el.setAttribute("class", cls);',
    ) == [
        (ReferenceKind.CLASS, "", Confidence.UNKNOWN),
    ]


def test_dynamic_import_path_is_not_a_certain_fragment(tmp_path: Path):
    assert observed(
        tmp_path,
        'import("./" + name + ".js");',
    ) == [
        (ReferenceKind.IMPORT, "", Confidence.UNKNOWN),
    ]
