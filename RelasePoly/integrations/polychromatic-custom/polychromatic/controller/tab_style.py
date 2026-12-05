# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared dark, Razer-green styling for the custom device tabs."""

TAB_STYLESHEET = """
QWidget {
    color: #e6f4eb;
    background-color: #0b100d;
}
QLabel#pageTitle {
    color: #63e88b;
    font-size: 24px;
    font-weight: 700;
}
QLabel#sectionTitle {
    color: #d8f2df;
    font-size: 14px;
    font-weight: 700;
}
QLabel#mutedText {
    color: #9aafa0;
}
QGroupBox#card {
    background: #101812;
    border: 1px solid #285238;
    border-radius: 10px;
    margin-top: 12px;
    padding: 14px 10px 10px;
}
QGroupBox#card::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 5px;
    color: #63e88b;
    font-weight: 700;
}
QPushButton, QToolButton {
    background: #17231b;
    border: 1px solid #315a3d;
    border-radius: 6px;
    padding: 7px 12px;
}
QPushButton:hover, QToolButton:hover {
    background: #203629;
    border-color: #63e88b;
}
QPushButton:pressed, QToolButton:pressed {
    background: #284a32;
}
QPushButton:disabled, QToolButton:disabled {
    color: #75857a;
    border-color: #28372d;
    background: #111713;
}
QPushButton#primaryAction {
    color: #07120a;
    background: #63e88b;
    border-color: #63e88b;
    font-weight: 700;
}
QPushButton#primaryAction:hover {
    background: #7af39d;
}
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTableWidget, QListWidget {
    background: #0e1511;
    border: 1px solid #294332;
    border-radius: 5px;
    padding: 5px;
    selection-background-color: #285d39;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus,
QTableWidget:focus, QListWidget:focus {
    border-color: #63e88b;
}
QComboBox QAbstractItemView {
    background: #101812;
    selection-background-color: #285d39;
}
QHeaderView::section {
    color: #b7d9c0;
    background: #17231b;
    border: 0;
    border-bottom: 1px solid #315a3d;
    padding: 7px;
    font-weight: 700;
}
QTableWidget {
    gridline-color: #25392b;
}
QListWidget::item {
    padding: 9px;
    border-radius: 4px;
}
QListWidget::item:selected {
    color: #e6f4eb;
    background: #214531;
    border-left: 3px solid #63e88b;
}
QSplitter::handle {
    background: #1b2a20;
}
QSplitter::handle:hover {
    background: #386547;
}
QCheckBox {
    spacing: 8px;
}
"""
