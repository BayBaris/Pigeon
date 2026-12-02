"""Sağ altta açılan, odak çalmayan bülten penceresi: sekmeli panel ve küçük bildirim biçimi."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

from PySide6.QtCore import QSettings, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QPainter, QPalette
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.config import CATEGORIES, Category
from app.pipeline.digest import Digest

Mode = Literal["panel", "compact"]

WIDTH = 360
MARGIN = 12
TITLE_LINES = 2
MAX_LIST_HEIGHT = 420
SECTION_TITLES: Mapping[Category, str] = {"game": "Oyun", "engineering": "Mühendislik", "ai": "Yapay zekâ"}
FONT_FAMILY = "Segoe UI Variable Text"
TITLE_POINT_SIZE = 10
MONTHS = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim",
          "Kasım", "Aralık")


@dataclass(frozen=True)
class Row:
    item_id: int
    title: str
    url: str
    source: str
    also: int
    hours: int
    opened: bool = False
    saved: bool = False
    note: str | None = None

    @property
    def meta(self) -> str:
        also = f" +{self.also}" if self.also else ""
        age = "az önce" if self.hours < 1 else f"{self.hours} sa"
        base = self.note or f"{self.source}{also} · {age}"
        return f"{base} · okundu" if self.opened else base


def rows_from_digest(
    digest: Digest, now: datetime, opened: Collection[int] = (), saved: Collection[int] = ()
) -> dict[Category, list[Row]]:
    sections: dict[Category, list[Row]] = {}
    for category, ranked in digest.sections.items():
        sections[category] = [
            Row(
                item_id=r.item.id,
                title=r.item.title,
                url=r.item.canonical_url,
                source=r.item.source_id,
                also=len(r.also_in),
                hours=int((now - (r.item.published_at or r.item.fetched_at)).total_seconds() // 3600),
                opened=r.item.id in opened,
                saved=r.item.id in saved,
            )
            for r in ranked
        ]
    return sections


def is_safe_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc)


@dataclass(frozen=True)
class Theme:
    background: str
    border: str
    text: str
    muted: str
    hover: str
    accent: str
    accent_text: str

    @classmethod
    def current(cls) -> Theme:
        if QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark:
            return cls("#202020", "#3a3a3a", "#ffffff", "#a0a0a0", "#2d2d2d", "#2f4f6f", "#99ebff")
        return cls("#f9f9f9", "#e0e0e0", "#1a1a1a", "#616161", "#ececec", "#dbe9f7", "#0f548c")


class Popup(QWidget):
    """Bülten penceresi; kullanıcı eylemlerini sinyalle bildirir, veritabanını bilmez."""

    opened = Signal(int)
    saved = Signal(int)
    unsaved = Signal(int)
    not_interested = Signal(int)
    dismissed = Signal()
    refresh_requested = Signal()
    saved_list_requested = Signal()
    mode_changed = Signal(str)

    def __init__(
        self,
        sections: Mapping[Category, Sequence[Row]] | None,
        day: datetime,
        mode: Mode | None = None,
        *,
        status: str | None = None,
    ):
        """sections None ise pencere yalnız status metnini gösterir (hazırlanıyor ya da hata)."""
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFixedWidth(WIDTH)

        self.sections_loaded = sections is not None
        self.sections = {category: list((sections or {}).get(category, ())) for category in CATEGORIES}
        self.status = status or ""
        self.view: Literal["today", "saved"] = "today"
        self.saved_entries: list[tuple[Row, datetime]] = []
        self._refresh: QPushButton | None = None
        self.day = day
        self.theme = Theme.current()
        self.category: Category = next((c for c in CATEGORIES if self.sections[c]), CATEGORIES[0])
        self.mode: Mode = mode or "panel"

        self._body = QVBoxLayout(self)
        self._body.setContentsMargins(1, 1, 1, 1)
        self._body.setSpacing(0)
        self._apply_style()
        self._build()

    def show_at_corner(self) -> None:
        """Alt kenarı görev çubuğunun üstüne sabitler; içerik değişince pencere yukarı doğru büyür ya da küçülür."""
        self._body.activate()
        height = self.sizeHint().height()
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.setGeometry(
            screen.right() - WIDTH - MARGIN + 1, screen.bottom() - height - MARGIN + 1, WIDTH, height
        )
        self.show()

    def set_mode(self, mode: Mode) -> None:
        if mode == self.mode:
            return
        self.mode = mode
        self.mode_changed.emit(mode)
        self._build()
        if self.isVisible():
            self.show_at_corner()

    def set_busy(self, busy: bool) -> None:
        if self._refresh is not None:
            self._refresh.setText("Yenileniyor…" if busy else "Yenile")
            self._refresh.setEnabled(not busy)

    def set_status(self, text: str) -> None:
        self.status = text
        self._build()
        if self.isVisible():
            self.show_at_corner()

    def show_saved(self, entries: Sequence[tuple[Row, datetime]]) -> None:
        """Günün listesinin yerine kaydedilenleri koyar."""
        self.view = "saved"
        self.saved_entries = list(entries)
        self._rebuild()

    def back(self) -> None:
        self.view = "today"
        self._rebuild()

    def select(self, category: Category) -> None:
        self.category = category
        self._build()
        if self.isVisible():
            self.show_at_corner()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor(self.theme.border))
        painter.setBrush(QColor(self.theme.background))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 8, 8)

    def closeEvent(self, event) -> None:
        self.dismissed.emit()
        super().closeEvent(event)

    def _build(self) -> None:
        while self._body.count():
            child = self._body.takeAt(0)
            if widget := child.widget():
                widget.setParent(None)
                widget.deleteLater()
        self._refresh = None
        if not self.sections_loaded:
            self._build_status()
        elif self.view == "saved":
            self._build_saved()
        elif self.mode == "panel":
            self._build_panel()
        else:
            self._build_compact()
        # Görünür pencereye eklenen çocuklar ertelenmiş olarak gösterilir; o ana kadar düzen
        # onları yok sayar ve sizeHint eski boyu verir. Hemen göstermek boyu doğru hesaplatır.
        for index in range(self._body.count()):
            if widget := self._body.itemAt(index).widget():
                widget.show()

    def _build_panel(self) -> None:
        self._body.addWidget(self._header(f"Pigeon · {self.day.day} {MONTHS[self.day.month - 1]}", "compact"))

        tabs = _fixed_height(QWidget())
        tabs_layout = QHBoxLayout(tabs)
        tabs_layout.setContentsMargins(10, 6, 10, 6)
        tabs_layout.setSpacing(4)
        group = QButtonGroup(tabs)
        for category in CATEGORIES:
            button = QPushButton(f"{SECTION_TITLES[category]} {len(self.sections[category])}")
            button.setObjectName("tab")
            button.setCheckable(True)
            button.setChecked(category == self.category)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, c=category: self.select(c))
            group.addButton(button)
            tabs_layout.addWidget(button)
        tabs_layout.addStretch()
        self._body.addWidget(tabs)
        self._body.addWidget(_line())

        rows = self.sections[self.category]
        if not rows:
            empty = QLabel("Bu alanda bugün haber yok.")
            empty.setObjectName("muted")
            empty.setContentsMargins(14, 14, 14, 14)
            self._body.addWidget(empty)
        for row in rows:
            self._body.addWidget(self._row_widget(row))

        self._body.addWidget(_line())
        footer = _fixed_height(QWidget())
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(8, 4, 8, 4)
        saved = _link_button("Kaydedilenler")
        saved.clicked.connect(self.saved_list_requested)
        refresh = _link_button("Yenile")
        refresh.clicked.connect(self.refresh_requested)
        self._refresh = refresh
        footer_layout.addWidget(saved)
        footer_layout.addStretch()
        footer_layout.addWidget(refresh)
        self._body.addWidget(footer)

    def _build_saved(self) -> None:
        header = _fixed_height(QWidget())
        layout = QHBoxLayout(header)
        layout.setContentsMargins(6, 8, 6, 8)
        back = _icon_button("\ue72b", "Bugünün listesi")
        back.clicked.connect(self.back)
        title = QLabel(f"Kaydedilenler ({len(self.saved_entries)})")
        title.setObjectName("heading")
        close = _icon_button("\ue711", "Kapat")
        close.clicked.connect(self.close)
        layout.addWidget(back)
        layout.addWidget(title)
        layout.addStretch()
        layout.addWidget(close)
        self._body.addWidget(header)
        self._body.addWidget(_line())

        if not self.saved_entries:
            empty = QLabel("Henüz kaydettiğin haber yok. Kaydetmek için bir haberin üzerine gelip yıldıza bas.")
            empty.setObjectName("muted")
            empty.setWordWrap(True)
            empty.setContentsMargins(14, 16, 14, 18)
            self._body.addWidget(empty)
            return

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 6)
        content_layout.setSpacing(0)
        current_group = None
        for row, saved_at in self.saved_entries:
            group = _saved_group(saved_at, self.day)
            if group != current_group:
                current_group = group
                label = QLabel(group)
                label.setObjectName("muted")
                label.setContentsMargins(14, 8, 14, 2)
                content_layout.addWidget(label)
            content_layout.addWidget(self._row_widget(row, allow_hide=False))
        self._body.addWidget(_scrolling(content))

    def _build_status(self) -> None:
        header = self._header(f"Pigeon · {self.day.day} {MONTHS[self.day.month - 1]}", None)
        self._body.addWidget(header)
        self._body.addWidget(_line())
        label = QLabel(self.status)
        label.setObjectName("muted")
        label.setWordWrap(True)
        label.setContentsMargins(14, 16, 14, 18)
        self._body.addWidget(label)

    def _build_compact(self) -> None:
        self._body.addWidget(self._header("Günün bülteni hazır", "panel"))
        for category in CATEGORIES:
            rows = self.sections[category]
            if not rows:
                continue
            line = _ClickableRow(self.theme)
            layout = QHBoxLayout(line)
            layout.setContentsMargins(14, 6, 14, 6)
            label = QLabel(SECTION_TITLES[category])
            label.setObjectName("muted")
            label.setFixedWidth(78)
            title = QLabel()
            title.setObjectName("titleRead" if rows[0].opened else "title")
            _set_clamped(title, rows[0].title, WIDTH - 150, 1)
            title.setMinimumWidth(0)
            title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            layout.addWidget(label)
            layout.addWidget(title, 1)
            line.clicked.connect(lambda r=rows[0]: self._open(r))
            self._body.addWidget(line)

        total = sum(len(rows) for rows in self.sections.values())
        self._body.addWidget(_line())
        footer = _fixed_height(QWidget())
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(8, 4, 8, 4)
        expand = _link_button(f"{total} haberin hepsini aç", accent=True)
        expand.clicked.connect(lambda: self.set_mode("panel"))
        footer_layout.addStretch()
        footer_layout.addWidget(expand)
        self._body.addWidget(footer)

    def _header(self, text: str, toggle_to: Mode | None) -> QWidget:
        header = _fixed_height(QWidget())
        layout = QHBoxLayout(header)
        layout.setContentsMargins(14, 8, 6, 8)
        title = QLabel(text)
        title.setObjectName("heading")
        layout.addWidget(title)
        layout.addStretch()
        if toggle_to is not None:
            toggle = _icon_button("" if toggle_to == "compact" else "",
                                  "Küçült" if toggle_to == "compact" else "Büyüt")
            toggle.clicked.connect(lambda: self.set_mode(toggle_to))
            layout.addWidget(toggle)
        close = _icon_button("", "Kapat")
        close.clicked.connect(self.close)
        layout.addWidget(close)
        return header

    def _row_widget(self, row: Row, allow_hide: bool = True) -> QWidget:
        widget = _ClickableRow(self.theme)
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(14, 7, 8, 7)
        text = QVBoxLayout()
        text.setSpacing(1)
        title = QLabel()
        title.setObjectName("titleRead" if row.opened else "title")
        _set_clamped(title, row.title, WIDTH - 100, TITLE_LINES)
        meta = QLabel(row.meta)
        meta.setObjectName("muted")
        text.addWidget(title)
        text.addWidget(meta)
        layout.addLayout(text, 1)

        save = _icon_button("\ue735" if row.saved else "\ue734", "Kaydı kaldır" if row.saved else "Kaydet")
        save.clicked.connect(lambda: self._toggle_save(row))
        if row.saved:
            save.setObjectName("savedStar")
        layout.addWidget(save, 0, Qt.AlignmentFlag.AlignTop)
        on_hover = [] if row.saved else [save]
        if allow_hide:
            hide = _icon_button("\ue8f8", "İlgilenmiyorum")
            hide.clicked.connect(lambda: self._hide(row))
            layout.addWidget(hide, 0, Qt.AlignmentFlag.AlignTop)
            on_hover.append(hide)
        widget.set_actions(on_hover)
        widget.clicked.connect(lambda: self._open(row))
        return widget

    def _open(self, row: Row) -> None:
        if not is_safe_url(row.url):
            return
        QDesktopServices.openUrl(QUrl(row.url))
        self.opened.emit(row.item_id)
        self._update(row.item_id, opened=True)

    def _toggle_save(self, row: Row) -> None:
        saved = not row.saved
        (self.saved if saved else self.unsaved).emit(row.item_id)
        if not saved and self.view == "saved":
            self.saved_entries = [(r, at) for r, at in self.saved_entries if r.item_id != row.item_id]
        self._update(row.item_id, saved=saved)

    def _hide(self, row: Row) -> None:
        self.not_interested.emit(row.item_id)
        self.sections[self.category] = [r for r in self.sections[self.category] if r.item_id != row.item_id]
        self._rebuild()

    def _update(self, item_id: int, **changes: bool) -> None:
        for category, rows in self.sections.items():
            self.sections[category] = [replace(r, **changes) if r.item_id == item_id else r for r in rows]
        self.saved_entries = [
            (replace(r, **changes) if r.item_id == item_id else r, at) for r, at in self.saved_entries
        ]
        self._rebuild()

    def _rebuild(self) -> None:
        self._build()
        if self.isVisible():
            self.show_at_corner()

    def _apply_style(self) -> None:
        t = self.theme
        self.setFont(QFont(FONT_FAMILY, 9))
        self.setStyleSheet(f"""
            QLabel {{ color: {t.text}; }}
            QLabel#heading {{ font-weight: 600; }}
            QLabel#muted {{ color: {t.muted}; font-size: 8pt; }}
            QLabel#titleRead {{ color: {t.muted}; }}
            QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
            QPushButton#tab {{ border: none; border-radius: 4px; padding: 4px 10px; color: {t.muted}; }}
            QPushButton#tab:checked {{ background: {t.accent}; color: {t.accent_text}; }}
            QPushButton#tab:hover:!checked {{ background: {t.hover}; }}
            QPushButton#link {{ border: none; padding: 4px 6px; color: {t.muted}; }}
            QPushButton#link:hover {{ color: {t.text}; }}
            QPushButton#accentLink {{ border: none; padding: 4px 6px; color: {t.accent_text}; }}
            QToolButton {{ border: none; border-radius: 4px; padding: 3px; color: {t.muted};
                           font-family: "Segoe Fluent Icons", "Segoe MDL2 Assets"; font-size: 10pt; }}
            QToolButton:hover {{ background: {t.hover}; color: {t.text}; }}
            QToolButton#savedStar {{ color: {t.accent_text}; }}
            QFrame#line {{ background: {t.border}; }}
        """)


class _ClickableRow(QFrame):
    clicked = Signal()

    def __init__(self, theme: Theme) -> None:
        super().__init__()
        self._theme = theme
        self._actions: list[QWidget] = []
        self.setObjectName("row")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def set_actions(self, actions: list[QWidget]) -> None:
        self._actions = actions
        for action in actions:
            action.setVisible(False)
            action.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            policy = action.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            action.setSizePolicy(policy)

    def enterEvent(self, event) -> None:
        self.setStyleSheet(f"QFrame#row {{ background: {self._theme.hover}; }}")
        for action in self._actions:
            action.setVisible(True)

    def leaveEvent(self, event) -> None:
        self.setStyleSheet("")
        for action in self._actions:
            action.setVisible(False)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()


def stored_mode() -> Mode:
    value = QSettings("Pigeon", "Pigeon").value("popup/mode", "panel")
    return "compact" if value == "compact" else "panel"


def remember_mode(mode: Mode) -> None:
    QSettings("Pigeon", "Pigeon").setValue("popup/mode", mode)


def _icon_button(glyph: str, tooltip: str) -> QToolButton:
    button = QToolButton()
    button.setText(glyph)
    button.setToolTip(tooltip)
    button.setAccessibleName(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def _link_button(text: str, accent: bool = False) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("accentLink" if accent else "link")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def _fixed_height(widget: QWidget) -> QWidget:
    widget.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    return widget


def _saved_group(saved_at: datetime, day: datetime) -> str:
    age = day.date() - saved_at.astimezone(day.tzinfo).date()
    if age <= timedelta(0):
        return "Bugün"
    if age < timedelta(days=7):
        return "Bu hafta"
    return "Daha önce"


def _scrolling(content: QWidget) -> QWidget:
    """İçerik MAX_LIST_HEIGHT'i aşarsa kaydırılabilir yapar; aşmazsa olduğu gibi döndürür."""
    if content.sizeHint().height() <= MAX_LIST_HEIGHT:
        return _fixed_height(content)
    area = QScrollArea()
    area.setWidget(content)
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setFixedHeight(MAX_LIST_HEIGHT)
    return area


def _line() -> QFrame:
    line = QFrame()
    line.setObjectName("line")
    line.setFixedHeight(1)
    return line


def _set_clamped(label: QLabel, text: str, width: int, lines: int) -> None:
    """Metni en çok lines satıra sığdırır, taşanı üç noktayla keser; tam metin ipucunda kalır."""
    font = QFont(FONT_FAMILY, TITLE_POINT_SIZE)
    label.setFont(font)
    metrics = QFontMetrics(font)
    words = text.split()
    result: list[str] = []
    current = ""
    for index, word in enumerate(words):
        candidate = f"{current} {word}".strip()
        if metrics.horizontalAdvance(candidate) <= width or not current:
            current = candidate
            continue
        if len(result) == lines - 1:
            current = " ".join([current, *words[index:]])
            break
        result.append(current)
        current = word
    if current:
        result.append(metrics.elidedText(current, Qt.TextElideMode.ElideRight, width))
    label.setText("\n".join(result[:lines]))
    if label.text().replace("\n", " ") != text:
        label.setToolTip(text)
