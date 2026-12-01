import pytest

from app.pipeline.normalize import canonicalize_url, clean_text


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("HTTPS://Example.COM/a?b=1#top", "https://example.com/a?b=1"),
        ("https://example.com:443/a", "https://example.com/a"),
        ("http://example.com:8080", "http://example.com:8080/"),
        ("https://user:pw@example.com/a", "https://example.com/a"),
        ("https://example.com/a?utm_source=x&id=7&UTM_Medium=y&fbclid=z", "https://example.com/a?id=7"),
        ("  https://example.com/a  ", "https://example.com/a"),
    ],
)
def testUrlIsCanonicalized(raw, expected):
    assert canonicalize_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["javascript:alert(1)", "ftp://example.com/a", "/relative/path", "", "https://example.com:99999/"],
)
def testUnsafeOrBrokenUrlIsRejected(raw):
    assert canonicalize_url(raw) is None


def testMarkupBecomesPlainText():
    markup = "<p>Motor <b>5.4</b> &amp; araçlar</p><p>çıktı&nbsp;</p><script>alert(1)</script>"

    assert clean_text(markup) == "Motor 5.4 & araçlar çıktı"


def testLongTextIsCutAtWordBoundary():
    assert clean_text("bir iki üç dört", max_length=9) == "bir iki…"


def testEmptyMarkupGivesEmptyText():
    assert clean_text(None) == ""
    assert clean_text("<br/>") == ""
