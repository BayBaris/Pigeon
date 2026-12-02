import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import UTC, datetime, timedelta

import pytest
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton

from app.ui import popup as popup_module
from app.ui.popup import Popup, Row, _set_clamped, is_safe_url

DAY = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def rows(prefix: str, count: int, start: int = 1) -> list[Row]:
    return [Row(start + n, f"{prefix} {n}", f"https://a.example/{start + n}", "src", 0, 2) for n in range(count)]


@pytest.fixture
def sections():
    return {"game": rows("Oyun", 3, 1), "engineering": rows("Müh", 2, 10), "ai": rows("AI", 1, 20)}


def row_titles(widget: Popup) -> list[str]:
    frames = [f for f in widget.findChildren(QFrame) if f.objectName() == "row" and not f.isHidden()]
    return [next(l for l in f.findChildren(QLabel) if l.objectName() == "title").text() for f in frames]


def testPanelShowsFirstCategoryWithCounts(app, sections):
    widget = Popup(sections, DAY, "panel")

    tabs = [b.text() for b in widget.findChildren(QPushButton) if b.objectName() == "tab"]
    assert tabs == ["Oyun 3", "Mühendislik 2", "Yapay zekâ 1"]
    assert row_titles(widget) == ["Oyun 0", "Oyun 1", "Oyun 2"]


def testSelectingTabSwapsRows(app, sections):
    widget = Popup(sections, DAY, "panel")

    widget.select("engineering")

    assert row_titles(widget) == ["Müh 0", "Müh 1"]


def testModeToggleRebuildsAndAnnounces(app, sections):
    widget = Popup(sections, DAY, "panel")
    changes = []
    widget.mode_changed.connect(changes.append)

    widget.set_mode("compact")

    labels = [label.text() for label in widget.findChildren(QLabel)]
    assert changes == ["compact"]
    assert "Günün bülteni hazır" in labels
    assert not [b for b in widget.findChildren(QPushButton) if b.objectName() == "tab"]


def testCompactShowsTopItemPerCategory(app, sections):
    widget = Popup(sections, DAY, "compact")

    assert row_titles(widget) == ["Oyun 0", "Müh 0", "AI 0"]


def testNotInterestedRemovesRow(app, sections):
    widget = Popup(sections, DAY, "panel")
    hidden = []
    widget.not_interested.connect(hidden.append)

    widget._hide(sections["game"][1])

    assert hidden == [2]
    assert row_titles(widget) == ["Oyun 0", "Oyun 2"]


def testUnsafeLinkIsNeverOpened(app, monkeypatch):
    opened = []
    monkeypatch.setattr(popup_module.QDesktopServices, "openUrl", lambda url: opened.append(url))
    widget = Popup({"game": [Row(1, "x", "javascript:alert(1)", "src", 0, 1)]}, DAY, "panel")
    emitted = []
    widget.opened.connect(emitted.append)

    widget._open(widget.sections["game"][0])

    assert opened == emitted == []


@pytest.mark.parametrize(("url", "safe"), [("https://a.example/x", True), ("file:///C:/x", False), ("mailto:a@b", False)])
def testOnlyWebLinksAreSafe(url, safe):
    assert is_safe_url(url) is safe


def testLongTitleIsClampedWithTooltip(app):
    label = QLabel()
    text = " ".join(["kelime"] * 60)

    _set_clamped(label, text, 200, 2)

    lines = label.text().split("\n")
    assert len(lines) == 2
    assert lines[1].endswith("…")
    assert label.toolTip() == text


def testShortTitleKeepsNoTooltip(app):
    label = QLabel()

    _set_clamped(label, "Kısa başlık", 200, 1)

    assert label.text() == "Kısa başlık"
    assert label.toolTip() == ""


@pytest.mark.parametrize(("hours", "also", "meta"), [(0, 0, "src · az önce"), (5, 3, "src +3 · 5 sa")])
def testRowMetaReadsNaturally(hours, also, meta):
    assert Row(1, "t", "https://a.example", "src", also, hours).meta == meta


@pytest.mark.parametrize("change", ["tab", "mode"])
def testBottomEdgeStaysPutWhenContentChanges(app, sections, change):
    widget = Popup(sections, DAY, "panel")
    widget.show_at_corner()
    bottom = widget.geometry().bottom()

    if change == "tab":
        widget.select("ai")
    else:
        widget.set_mode("compact")
    app.processEvents()

    assert widget.geometry().bottom() == bottom
    assert widget.height() == widget.sizeHint().height() > 100
    widget.close()


def testRefreshButtonShowsBusyState(app, sections):
    widget = Popup(sections, DAY, "panel")

    widget.set_busy(True)

    button = next(b for b in widget.findChildren(QPushButton) if b.text().startswith("Yenile"))
    assert (button.text(), button.isEnabled()) == ("Yenileniyor…", False)


def testStatusViewHasNoTabs(app):
    widget = Popup(None, DAY, "panel", status="Bülten hazırlanıyor…")

    labels = [label.text() for label in widget.findChildren(QLabel)]
    assert "Bülten hazırlanıyor…" in labels
    assert not [b for b in widget.findChildren(QPushButton) if b.objectName() == "tab"]


def testOpenedRowIsDimmedAndMarked(app, sections, monkeypatch):
    monkeypatch.setattr(popup_module.QDesktopServices, "openUrl", lambda url: True)
    widget = Popup(sections, DAY, "panel")

    widget._open(sections["game"][0])

    read = [l for l in widget.findChildren(QLabel) if l.objectName() == "titleRead"]
    assert [l.text() for l in read] == ["Oyun 0"]
    assert widget.sections["game"][0].meta.endswith("· okundu")


def testSaveTogglesBackAndForth(app, sections):
    widget = Popup(sections, DAY, "panel")
    events = []
    widget.saved.connect(lambda i: events.append(("saved", i)))
    widget.unsaved.connect(lambda i: events.append(("unsaved", i)))

    widget._toggle_save(widget.sections["game"][0])
    widget._toggle_save(widget.sections["game"][0])

    assert events == [("saved", 1), ("unsaved", 1)]
    assert widget.sections["game"][0].saved is False


def testSavedViewGroupsByAgeAndGoesBack(app, sections):
    widget = Popup(sections, DAY, "panel")
    saved = [(Row(30, "Yeni", "https://a.example/30", "src", 0, 1, saved=True), DAY),
             (Row(31, "Eski", "https://a.example/31", "src", 0, 99, saved=True), DAY - timedelta(days=10))]

    widget.show_saved(saved)
    labels = [l.text() for l in widget.findChildren(QLabel)]
    widget.back()

    assert "Kaydedilenler (2)" in labels and "Bugün" in labels and "Daha önce" in labels
    assert row_titles(widget) == ["Oyun 0", "Oyun 1", "Oyun 2"]


def testUnsavingInSavedViewRemovesRow(app, sections):
    widget = Popup(sections, DAY, "panel")
    widget.show_saved([(Row(30, "Yeni", "https://a.example/30", "src", 0, 1, saved=True), DAY)])

    widget._toggle_save(widget.saved_entries[0][0])

    assert widget.saved_entries == []
    assert any("Henüz kaydettiğin" in l.text() for l in widget.findChildren(QLabel))
