"""Small reusable Qt primitives; no filesystem or application-state ownership."""

from html import escape
from functools import lru_cache
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPalette
from PySide6.QtWidgets import (
    QLabel as QtLabel, QMessageBox as QtMessageBox, QStyledItemDelegate, QToolTip,
    QVBoxLayout, QWidget, QHBoxLayout, QSizePolicy, QScrollArea, QLayout, QPushButton,
    QComboBox, QStylePainter, QStyleOptionComboBox, QStyle,
)
from ui.design import PAGE_MARGIN, ROW_HEIGHT, COLORS


def safe_tooltip(text):
    """Qt tooltips auto-detect rich text. Escape only when markup is possible."""
    text = str(text)
    if any(character in text for character in "<>&"):
        return "<qt>" + escape(text).replace("\n", "<br>") + "</qt>"
    return text


class PlainLabel(QtLabel):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

    def setToolTip(self, text):
        super().setToolTip(safe_tooltip(text))


class ElidingButton(QPushButton):
    """Bounded category actions can shrink without painting across adjacent cards."""
    def __init__(self, text):
        super().__init__(text)
        self.full_text = text
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        super().setText(self.fontMetrics().elidedText(self.full_text, Qt.TextElideMode.ElideRight, max(1, self.width() - 20)))


class ElidingLabel(PlainLabel):
    """One-line context with accessible, literal full text and a safe tooltip."""
    def __init__(self, text="", parent=None):
        self.full_text = str(text)
        super().__init__(text, parent)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, text):
        self.full_text = str(text)
        self.setToolTip(self.full_text)
        self.setAccessibleName(self.full_text)
        self._elide()

    def _elide(self):
        super().setText(self.fontMetrics().elidedText(self.full_text, Qt.TextElideMode.ElideRight, max(1, self.width())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()


class SelectionCombo(QComboBox):
    """An actual Qt combo, with a visible arrow independent of stylesheet proxies."""
    def paintEvent(self, event):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.subControls &= ~QStyle.SubControl.SC_ComboBoxArrow
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
        color = COLORS["secondary"] if self.isEnabled() else COLORS["disabled"]
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(color), 1.5, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        x, y = self.width() - 14, self.height() // 2
        painter.drawLine(x - 3, y - 1, x, y + 2)
        painter.drawLine(x, y + 2, x + 3, y - 1)


@lru_cache(maxsize=32)
def category_icon(color):
    pixmap = QPixmap(12, 12)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(2, 2, 8, 8)
    painter.end()
    return QIcon(pixmap)


class MessageBox(QtMessageBox):
    """Keep error/path metadata out of Qt's automatic rich-text detection."""
    @staticmethod
    def _show(parent, title, text, icon, buttons, default):
        box = QtMessageBox(parent)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.setIcon(icon)
        box.setStandardButtons(buttons)
        box.setDefaultButton(default)
        return box.exec()

    @staticmethod
    def information(parent, title, text, buttons=QtMessageBox.StandardButton.Ok, defaultButton=QtMessageBox.StandardButton.Ok):
        return MessageBox._show(parent, title, text, QtMessageBox.Icon.Information, buttons, defaultButton)

    @staticmethod
    def warning(parent, title, text, buttons=QtMessageBox.StandardButton.Ok, defaultButton=QtMessageBox.StandardButton.Ok):
        return MessageBox._show(parent, title, text, QtMessageBox.Icon.Warning, buttons, defaultButton)

    @staticmethod
    def question(parent, title, text, buttons=QtMessageBox.StandardButton.Yes | QtMessageBox.StandardButton.No, defaultButton=QtMessageBox.StandardButton.No):
        return MessageBox._show(parent, title, text, QtMessageBox.Icon.Question, buttons, defaultButton)


class SafeItemDelegate(QStyledItemDelegate):
    def helpEvent(self, event, view, option, index):
        text = index.data(Qt.ItemDataRole.ToolTipRole)
        if text:
            QToolTip.showText(event.globalPos(), safe_tooltip(text), view)
            return True
        return super().helpEvent(event, view, option, index)


def page_layout(page, spacing=16):
    page.setObjectName("page")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN)
    layout.setSpacing(spacing)
    return layout


def scroll_page_layout(page, spacing=12):
    """Let dense states scroll rather than clip actions at minimum window size."""
    page.setObjectName("page")
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    content = QWidget()
    layout = page_layout(content, spacing)
    layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    scroll.setWidget(content)
    outer.addWidget(scroll)
    page.page_scroll = scroll
    return layout


def forward_wheel_at_edge(view, page_scroll, event):
    """Tables/text lists consume their own range, then continue page scrolling."""
    delta = event.pixelDelta().y() or round(event.angleDelta().y() / 120 * view.fontMetrics().height() * 3)
    if not delta:
        return False
    inner = view.verticalScrollBar()
    if (delta > 0 and inner.value() > inner.minimum()) or (delta < 0 and inner.value() < inner.maximum()):
        return False
    outer = page_scroll.verticalScrollBar()
    previous = outer.value()
    outer.setValue(previous - delta)
    if outer.value() != previous:
        event.accept()
        return True
    return False


class PageHeader(QWidget):
    def __init__(self, title, subtitle, action=None):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        titles = QVBoxLayout()
        titles.setSpacing(4)
        self.title = PlainLabel(title)
        self.title.setObjectName("pageTitle")
        self.subtitle = PlainLabel(subtitle)
        self.subtitle.setObjectName("mutedText")
        self.subtitle.setWordWrap(True)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        layout.addLayout(titles, 1)
        if action is not None:
            layout.addWidget(action, 0, Qt.AlignmentFlag.AlignTop)


def configure_table(table):
    # Sections do not paint the unused header viewport or the scroll corner.
    # Explicit palette fills also protect these surfaces under dark native palettes.
    for widget in (table.horizontalHeader(), table.horizontalHeader().viewport(),
                   table.verticalHeader(), table.verticalHeader().viewport()):
        palette = widget.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor(COLORS["surface"]))
        palette.setColor(QPalette.ColorRole.Base, QColor(COLORS["surface"]))
        widget.setPalette(palette)
        widget.setAutoFillBackground(True)
    table.setItemDelegate(SafeItemDelegate(table))
    table.setWordWrap(False)
    table.setShowGrid(False)
    table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    table.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
    table.verticalHeader().setMinimumSectionSize(ROW_HEIGHT)
    table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    table.horizontalHeader().setHighlightSections(False)
    table.setMouseTracking(True)
    table.viewport().setMouseTracking(True)
    table.setAccessibleName(table.objectName() or "Results")


def fit_small_table(table):
    """Compact short master/detail lists; leave large models virtualized/scrollable."""
    count = table.model().rowCount()
    height = table.horizontalHeader().sizeHint().height() + max(1, count) * ROW_HEIGHT + 4
    table.setMaximumHeight(max(104, height) if count <= 8 else 16777215)


def nav_icon(index):
    """A consistent small line-icon set, painted locally (no assets/dependencies)."""
    pixmap = QPixmap(20, 20)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(COLORS["secondary"]), 1.4))
    if index == 0:
        for x, y in ((3, 3), (12, 3), (3, 12), (12, 12)):
            painter.drawRoundedRect(x, y, 5, 5, 1, 1)
    elif index == 1:
        painter.drawRoundedRect(2, 5, 16, 12, 2, 2)
        painter.drawLine(3, 8, 17, 8)
    elif index == 2:
        painter.drawRoundedRect(3, 3, 11, 11, 2, 2)
        painter.drawRoundedRect(7, 7, 11, 11, 2, 2)
    elif index == 3:
        for y, width in ((4, 14), (10, 10), (16, 6)):
            painter.drawLine(3, y, 3 + width, y)
    elif index == 4:
        painter.drawLine(3, 3, 3, 17)
        painter.drawLine(3, 17, 17, 17)
        painter.drawLine(5, 13, 9, 8)
        painter.drawLine(9, 8, 12, 10)
        painter.drawLine(12, 10, 17, 4)
    elif index == 5:
        painter.drawRoundedRect(2, 3, 6, 5, 1, 1)
        painter.drawLine(5, 8, 5, 15)
        painter.drawLine(5, 15, 11, 15)
        painter.drawRoundedRect(11, 12, 7, 5, 1, 1)
    elif index == 6:
        painter.drawEllipse(3, 3, 14, 14)
        painter.drawLine(10, 6, 10, 11)
        painter.drawLine(10, 11, 14, 11)
    else:
        painter.drawEllipse(3, 3, 14, 14)
        painter.drawEllipse(8, 8, 4, 4)
    painter.end()
    return QIcon(pixmap)
