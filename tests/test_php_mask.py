from iksha.parsing.php_mask import DYNAMIC_ATTRIBUTE, mask_php_for_html


def test_text_without_php_is_unchanged():
    text = "<p class='a'>hi</p>"

    assert mask_php_for_html(text) is text


def test_php_in_text_is_blanked_keeping_length_and_newlines():
    text = "<?php\necho '<ul><li>x</li></ul>';\n?>\n<p>y</p>"
    masked = mask_php_for_html(text)

    assert len(masked) == len(text)
    assert masked.count("\n") == text.count("\n")
    assert "<ul>" not in masked
    assert masked.endswith("<p>y</p>")


def test_php_inside_quoted_attribute_is_kept():
    text = '<p class="btn <?= $c ?>">'

    assert mask_php_for_html(text) == text


def test_php_containing_the_quote_becomes_placeholder():
    text = '<a href="<?= "x" ?>">'
    masked = mask_php_for_html(text)

    assert len(masked) == len(text)
    assert masked == '<a href="<?______?>">'


def test_bare_php_in_tag_becomes_marker_attribute():
    masked = mask_php_for_html("<body <?php body_class(); ?>>")

    assert DYNAMIC_ATTRIBUTE in masked
    assert "body_class" not in masked


def test_php_in_comment_and_script_is_blanked():
    masked = mask_php_for_html(
        "<!-- <?php echo '<b>'; ?> --><script>a='<?= $x ?>';</script>"
    )

    assert "<b>" not in masked
    assert "$x" not in masked