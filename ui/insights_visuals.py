"""Small, bounded visuals for Insights; no filesystem or inventory traversal."""

from dataclasses import dataclass
from functools import lru_cache
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPainterPath
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QGridLayout

from ui.dashboard_page import DonutChart
from ui.design import CATEGORY_COLORS, COLORS
from ui.components import PlainLabel, ElidingLabel, category_icon
from ui.formatting import format_size


def percentage(fraction):
    return "<0.1%" if 0 < fraction < 0.001 else f"{fraction:.1%}"


def insight_fraction(insight, scan):
    """Only observed logical-byte subsets have a comparable scan denominator."""
    if scan is None or scan.scanned_size <= 0 or insight.kind not in (
            "concentration", "large-files", "archives", "older-installers", "duplicate-folders"):
        return None
    value = insight.impact_bytes if insight.impact_bytes is not None else insight.logical_bytes
    return value/scan.scanned_size if value is not None and 0 <= value <= scan.scanned_size else None


@dataclass(frozen=True)
class CategorySlice:
    key: str
    label: str
    size: int
    fraction: float
    members: tuple


def category_slices(scan):
    """Validate existing summary bytes and group small/unclassified categories.

    Keep up to four named categories of at least 2%; group the exact remainder
    under the established Other color. No slice is enlarged to improve visibility.
    """
    if scan is None:
        return (), "Complete a scan to see its categories."
    if len(scan.categories) > 128:
        return (), "Category summary is too large for this compact view."
    total = scan.scanned_size
    if not isinstance(total, int) or total < 0:
        return (), "Category breakdown unavailable: invalid logical total."
    sizes = {}
    for item in scan.categories:
        if not isinstance(item.size, int) or item.size < 0:
            return (), "Category breakdown unavailable: invalid category sizes."
        sizes[item.name] = sizes.get(item.name, 0) + item.size
    if sum(sizes.values()) != total:
        return (), "Category breakdown unavailable: summary totals do not match this scan."
    if total == 0:
        return (), "No logical bytes to break down."
    entries = sorted(((name, size) for name, size in sizes.items() if size), key=lambda item: (-item[1], item[0]))
    keep = [(name, size) for name, size in entries if name in CATEGORY_COLORS and name != "Other" and size/total >= 0.02][:4]
    names = {name for name, _ in keep}
    tail = tuple((name, size) for name, size in entries if name not in names)
    slices = [CategorySlice(name, name, size, size/total, ((name, size),)) for name, size in keep]
    if tail:
        size = sum(value for _, value in tail)
        label = "Other" if tail == (("Other", size),) else f"Other categories ({len(tail)})"
        slices.append(CategorySlice("Other", label, size, size/total, tail))
    note = "Remaining categories grouped; hover for details." if tail and tail != (("Other", sum(value for _, value in tail)),) else "Logical file-path bytes."
    if any(getattr(scan, field) for field in ("inaccessible_items", "inaccessible_directories", "skipped_directories", "skipped_files")):
        note += " Observed paths only."
    return tuple(slices), note


class StorageBreakdown(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("panel")
        self._scan = None
        self._initialized = False
        self.build_count = 0
        self.slices = ()
        body = QVBoxLayout(self)
        body.setContentsMargins(12, 10, 12, 10)
        body.setSpacing(4)
        title = PlainLabel("Storage by category")
        title.setObjectName("sectionTitle")
        body.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(16)
        self.chart = DonutChart()
        self.chart.setFixedSize(154, 154)
        self.chart.setAccessibleName("Storage category proportions")
        row.addWidget(self.chart)
        legend = QWidget()
        grid = QGridLayout(legend)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(7)
        grid.setColumnStretch(1, 1)
        grid.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.legend_rows = []
        for index in range(5):
            dot, name, size, share = PlainLabel(), ElidingLabel(), PlainLabel(), PlainLabel()
            dot.setFixedWidth(14)
            share.setObjectName("mutedText")
            size.setAlignment(Qt.AlignmentFlag.AlignRight)
            share.setAlignment(Qt.AlignmentFlag.AlignRight)
            for column, widget in enumerate((dot, name, size, share)):
                grid.addWidget(widget, index, column)
                widget.hide()
            self.legend_rows.append((dot, name, size, share))
        self.note = PlainLabel()
        self.note.setObjectName("mutedText")
        self.note.setWordWrap(True)
        grid.addWidget(self.note, 5, 0, 1, 4)
        row.addWidget(legend, 1)
        body.addLayout(row)
        self.set_scan(None)

    def set_scan(self, scan):
        if self._initialized and scan is self._scan:
            return
        self._initialized = True
        self._scan = scan
        self.build_count += 1
        self.slices, note = category_slices(scan)
        values = {item.key: item.size for item in self.slices}
        if scan is not None and scan.scanned_size == 0 and note == "No logical bytes to break down.":
            values = {"Other": 0}
        self.chart.set_values(values)
        self.note.setText(note)
        for index, widgets in enumerate(self.legend_rows):
            for widget in widgets: widget.setVisible(index < len(self.slices))
            if index >= len(self.slices): continue
            item = self.slices[index]
            dot, name, size, share = widgets
            dot.setPixmap(category_icon(CATEGORY_COLORS[item.key]).pixmap(12, 12))
            name.setText(item.label)
            size.setText(format_size(item.size))
            share.setText(percentage(item.fraction))
            tooltip = "\n".join(f"{label}: {size_bytes:,} bytes ({percentage(size_bytes/scan.scanned_size)})" for label, size_bytes in item.members)
            for widget in widgets: widget.setToolTip(tooltip)
        self.chart.setAccessibleDescription("; ".join(f"{item.label}: {item.size:,} bytes, {percentage(item.fraction)}" for item in self.slices) or note)


class ProportionStrip(QWidget):
    """Static share indicator; never a task-progress or physical-usage gauge."""
    def __init__(self, fraction, color):
        super().__init__()
        self.fraction = fraction if fraction is not None and 0 <= fraction <= 1 else None
        self.color = color
        self.setFixedHeight(5)
        self.setAccessibleName("Share of scanned logical bytes")
        self.setAccessibleDescription(percentage(self.fraction) if self.fraction is not None else "Unavailable")
        self.setVisible(self.fraction is not None)

    def paintEvent(self, event):
        if self.fraction is None: return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0, 0, self.width(), self.height())
        path = QPainterPath(); path.addRoundedRect(rect, 2, 2)
        painter.fillPath(path, QColor(COLORS["border"]))
        painter.setClipPath(path)
        painter.fillRect(QRectF(0, 0, self.width()*self.fraction, self.height()), QColor(self.color))


@lru_cache(maxsize=3)
def direction_icon(direction):
    pixmap = QPixmap(18, 18); pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(COLORS["accent"] if direction else COLORS["secondary"]), 1.6,
                        Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    if direction:
        head, tail = (4, 14) if direction > 0 else (14, 4)
        painter.drawLine(9, head, 9, tail)
        offset = 4 if direction > 0 else -4
        painter.drawLine(5, head+offset, 9, head); painter.drawLine(9, head, 13, head+offset)
    else:
        painter.drawLine(4, 9, 14, 9)
    painter.end()
    return QIcon(pixmap)
