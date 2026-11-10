"""Shared visual tokens for SpaceWise's Qt interface (logical pixels)."""

from string import Template

COLORS = {
    "canvas": "#F7F8FA", "surface": "#FFFFFF", "text": "#181B21",
    "secondary": "#667085", "border": "#E5E7EB", "accent": "#4865D9",
    "accent_hover": "#3652BD", "selected": "#EAF0FF", "hover": "#F1F4F8",
    "warning": "#85521A", "error": "#B42318", "disabled": "#596577",
}
SPACING = (4, 8, 12, 16, 24, 32)
PAGE_MARGIN = 24
ROW_HEIGHT = 32

# Shared category identity: chart segments and legend markers use the same values.
# Text stays neutral for contrast; small chart segments are not inflated.
CATEGORY_COLORS = {
    "Videos": "#5965C8", "Images": "#368A79", "Documents": "#C19136",
    "Audio": "#A65F87", "Archives": "#C47B4B", "Code": "#4386AD",
    "Installers": "#8C6AB5", "Virtual Machine Disks": "#A36251",
    "Disk Images": "#647B94", "Databases": "#7B8E46", "Other": "#929BA9",
}

STYLESHEET = Template('''
QWidget { color: $text; font-family: "Segoe UI", "Arial", sans-serif; font-size: 13px; }
QMainWindow, QStackedWidget, QWidget#page { background: $canvas; }
QLabel { background: transparent; }
#sidebar { background: $surface; border-right: 1px solid $border; }
#brand { font-size: 20px; font-weight: 600; padding: 8px; }
#sidebarFooter { color: $secondary; font-size: 12px; padding: 8px; }
#pageTitle { font-size: 26px; font-weight: 600; }
#sectionTitle { font-size: 16px; font-weight: 600; }
#mutedText, #legendName { color: $secondary; font-size: 12px; }
#statValue { font-size: 24px; font-weight: 600; }
#compactMetric { font-size: 20px; font-weight: 600; }
#statCard, #panel, #historyCard, #emptyCard, #detailCard {
    background: $surface; border: 1px solid $border; border-radius: 8px;
}
#pathBanner, #scanStatus, #analysisProgressPanel, #savedScanBanner {
    background: $surface; border: 1px solid $border; border-radius: 8px;
    color: $secondary; padding: 8px;
}
#historyWarning { color: $warning; }
QPushButton {
    background: $surface; border: 1px solid $border; border-radius: 6px;
    padding: 7px 12px; font-weight: 500; min-height: 18px;
}
QPushButton:enabled:hover { background: $hover; border-color: #C5CCD8; }
QPushButton:enabled:pressed { background: $selected; border-color: $accent; }
QPushButton:focus { border: 1px solid $accent; }
QPushButton:disabled { color: $disabled; background: #EEF0F4; border-color: $border; }
QPushButton#primaryButton { background: $accent; color: white; border-color: $accent; }
QPushButton#primaryButton:enabled:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#primaryButton:enabled:pressed { background: #2D469F; }
QPushButton#primaryButton:disabled { background: #E1E5EE; color: $disabled; border-color: $border; }
QPushButton#secondaryButton:enabled:hover { background: $hover; }
QPushButton#navButton { text-align: left; background: transparent; border: 1px solid transparent; padding: 9px 12px; }
QPushButton#navButton:enabled:hover { background: $hover; }
QPushButton#navButton:checked { background: $selected; color: $accent_hover; font-weight: 600; }
QPushButton#navButton:focus { border-color: $accent; }
QPushButton#categoryButton { text-align: left; border: 1px solid transparent; padding: 6px 8px; }
QPushButton#categoryButton:checked { background: $selected; color: $accent_hover; border-color: $border; }
QPushButton#categoryButton:focus { border-color: $accent; }
QPushButton#thresholdButton { padding: 4px; font-size: 16px; }
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {
    background: $surface; border: 1px solid #CCD2DC; border-radius: 6px;
    padding: 7px 8px; selection-background-color: $selected; selection-color: $text;
}
QLineEdit:enabled:hover, QComboBox:enabled:hover, QSpinBox:enabled:hover { border-color: #98A2B3; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus { border-color: $accent; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled { background: #EEF0F4; color: $disabled; }
QComboBox { padding-right: 26px; }
QComboBox::drop-down { width: 24px; border: none; }
QComboBox QAbstractItemView { background: $surface; color: $text; selection-background-color: $selected; selection-color: $text; border: 1px solid $border; }
QSpinBox::up-button, QSpinBox::down-button { width: 20px; border: none; }
QSpinBox::up-arrow { width: 0; height: 0; border-left: 4px solid transparent; border-right: 4px solid transparent; border-bottom: 5px solid $secondary; }
QSpinBox::down-arrow { width: 0; height: 0; border-left: 4px solid transparent; border-right: 4px solid transparent; border-top: 5px solid $secondary; }
QTableView, QTableWidget { background: $surface; alternate-background-color: #FAFBFD; border: 1px solid $border; border-radius: 8px; gridline-color: $border; selection-background-color: $selected; selection-color: $text; }
QTableView:focus, QTableWidget:focus { border-color: $accent; }
QHeaderView { background: $surface; color: $secondary; border: none; }
QHeaderView > QWidget { background: $surface; }
QAbstractScrollArea::corner { background: $surface; }
QHeaderView::section { background: $surface; color: $secondary; padding: 8px; border: none; border-bottom: 1px solid $border; font-weight: 500; }
QTableCornerButton::section { background: $surface; border: none; border-bottom: 1px solid $border; }
QHeaderView#sortableHeader::section:hover { background: $hover; }
QTableView::item, QTableWidget::item { padding: 4px 8px; border: none; }
QTableView#fileTable::item:hover, QTableView#duplicateGroupsTable::item:hover,
QTableView#duplicatePathsTable::item:hover, QTableView#cleanupRecommendationsTable::item:hover,
QTableWidget::item:hover { background: $hover; }
QTableView::item:selected, QTableWidget::item:selected { background: $selected; color: $text; }
QCheckBox { spacing: 8px; background: transparent; }
QCheckBox:focus { color: $accent; }
QCheckBox:disabled { color: $disabled; }
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { width: 10px; background: transparent; margin: 0; }
QScrollBar:horizontal { height: 10px; background: transparent; margin: 0; }
QScrollBar::handle { background: #C5CCD8; border-radius: 4px; min-height: 24px; min-width: 24px; }
QScrollBar::handle:hover { background: #98A2B3; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QProgressBar#scanProgress { background: $border; border: none; border-radius: 2px; }
QProgressBar#scanProgress::chunk { background: $accent; border-radius: 2px; }
QSplitter::handle { background: $border; }
QMenu { background: $surface; padding: 4px; border: 1px solid $border; }
QMenu::item { padding: 8px 24px; }
QMenu::item:selected { background: $selected; color: $text; }
QToolTip { background: $surface; color: $text; border: 1px solid $border; padding: 6px; }
#comingSoon { font-size: 20px; font-weight: 600; }
''').substitute(COLORS)
