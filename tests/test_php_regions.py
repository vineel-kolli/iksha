from iksha.php.regions import scan_php_regions


def test_plain_html_has_no_regions():
    assert scan_php_regions("<p>Don't panic</p>") == ()


def test_single_closed_region():
    text = "<p>a</p><?php echo 1; ?><p>b</p>"
    (region,) = scan_php_regions(text)

    assert region.closed is True
    assert region.is_echo is False
    assert text[region.start:region.end] == " echo 1; "


def test_echo_tag_is_marked():
    (region,) = scan_php_regions("<?= $x ?>")

    assert region.is_echo is True


def test_xml_declaration_is_output_not_php():
    assert scan_php_regions('<?xml version="1.0"?><p>x</p>') == ()


def test_short_open_tag_is_not_php():
    assert scan_php_regions("<? include 'a.php'; ?>") == ()


def test_close_tag_inside_string_does_not_end_region():
    text = '<?php echo "?>"; ?>tail'
    (region,) = scan_php_regions(text)

    assert region.end == text.rindex("?>")


def test_line_comment_is_ended_by_close_tag():
    text = "<?php // note ?>after"
    (region,) = scan_php_regions(text)

    assert region.closed is True
    assert text[region.end:region.end + 2] == "?>"


def test_heredoc_body_may_contain_close_tag():
    text = "<?php $a = <<<EOT\n?>\nEOT;\necho 1; ?>"
    (region,) = scan_php_regions(text)

    assert region.end == text.rindex("?>")


def test_unclosed_region_runs_to_end_of_text():
    text = "<?php include 'a.php';"
    (region,) = scan_php_regions(text)

    assert region.closed is False
    assert region.end == len(text)


def test_one_newline_after_close_tag_is_swallowed():
    text = "<?php ?>\nrest"
    (region,) = scan_php_regions(text)

    assert text[region.close_end:] == "rest"


def test_multiple_regions_in_order():
    text = "<?php a(); ?>x<?= $b ?>y<?php c();"
    regions = scan_php_regions(text)

    assert [r.is_echo for r in regions] == [False, True, False]
    assert [r.closed for r in regions] == [True, True, False]
