"""Тема оформления: цветовые токены (светлая/тёмная), таблица стилей, иконки."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from string import Template

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from .icons import svg

LIGHT = dict(
    bg="#F3F4F6", surface="#FFFFFF", surface2="#F7F8FA", hover="#F1F3F6", pressed="#E7EAF0",
    border="#E6E8EC", border_strong="#D3D7DE", text="#141A23", muted="#646D7B", faint="#A1A8B3",
    accent="#2F6BFF", accent_hover="#1F57E6", accent_soft="#EBF1FF", accent_text="#FFFFFF",
    canvas="#E9ECF1", warn="#C2700A", warn_soft="#FFF4E0", danger="#D92D20", danger_soft="#FEECEA",
    ok="#0E8A5F", ok_soft="#E3F6EE", tooltip_bg="#141A23", tooltip_fg="#FFFFFF", shadow="#101828",
)
DARK = dict(
    bg="#0F1218", surface="#161A21", surface2="#1B2029", hover="#222834", pressed="#2A3140",
    border="#262C37", border_strong="#353C4A", text="#E8EAEE", muted="#9AA3B2", faint="#626B7A",
    accent="#5B8CFF", accent_hover="#7AA2FF", accent_soft="#1B2740", accent_text="#FFFFFF",
    canvas="#0B0D12", warn="#F3A33A", warn_soft="#3A2A10", danger="#FF6B60", danger_soft="#3D1A17",
    ok="#3CCB91", ok_soft="#10301F", tooltip_bg="#E8EAEE", tooltip_fg="#141A23", shadow="#000000",
)


class _Theme:
    def __init__(self):
        self.name = "light"
        self.c = dict(LIGHT)
        self._icons: dict = {}

    def set(self, name: str):
        self.name = name
        self.c = dict(DARK if name == "dark" else LIGHT)
        self._icons.clear()

    def __getitem__(self, k):
        return self.c[k]

    def qc(self, k, alpha: int | None = None) -> QColor:
        c = QColor(self.c[k])
        if alpha is not None:
            c.setAlpha(alpha)
        return c


T = _Theme()
CACHE = Path(tempfile.gettempdir()) / "docconv_ui"


def _pix(name: str, color: str, size: int, stroke: float = 1.75) -> QPixmap:
    ratio = QApplication.instance().devicePixelRatio() if QApplication.instance() else 1.0
    px = QPixmap(int(size * ratio), int(size * ratio))
    px.fill(Qt.transparent)
    r = QSvgRenderer(QByteArray(svg(name, color, stroke)))
    p = QPainter(px)
    r.render(p, QRectF(0, 0, px.width(), px.height()))
    p.end()
    px.setDevicePixelRatio(ratio)
    return px


def icon(name: str, color: str | None = None, size: int = 20, active: str | None = None) -> QIcon:
    """Иконка с состояниями: обычная, неактивная, включённая (акцентная)."""
    key = (name, color, size, active, T.name)
    if key in T._icons:
        return T._icons[key]
    ic = QIcon()
    base = color or T["text"]
    ic.addPixmap(_pix(name, base, size), QIcon.Normal, QIcon.Off)
    ic.addPixmap(_pix(name, base, size), QIcon.Active, QIcon.Off)
    ic.addPixmap(_pix(name, T["faint"], size), QIcon.Disabled, QIcon.Off)
    on = active or T["accent"]
    ic.addPixmap(_pix(name, on, size), QIcon.Normal, QIcon.On)
    ic.addPixmap(_pix(name, on, size), QIcon.Active, QIcon.On)
    T._icons[key] = ic
    return ic


def _asset(name: str, color: str) -> str:
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / f"{name}_{color[1:]}.svg"
    if not p.exists():
        p.write_bytes(svg(name, color, 2.0))
    return p.as_posix()


QSS = Template(r"""
QMainWindow, QWidget#root { background: $bg; }
QWidget { color: $text; }
QWidget#topbar { background: $surface; border-bottom: 1px solid $border; }
QWidget#formatbar { background: $surface; border-bottom: 1px solid $border; }
QWidget#sidebar { background: $surface; border-right: 1px solid $border; }
QWidget#inspector, QScrollArea#inspectorScroll, QWidget#inspectorBody { background: $surface; }
QScrollArea#inspectorScroll { border-left: 1px solid $border; }
QWidget#bottombar { background: $surface; border-top: 1px solid $border; }
QWidget#welcome { background: $canvas; }

QLabel { background: transparent; }
QLabel#docTitle { font-size: 11pt; font-weight: 600; }
QLabel#docStatus, QLabel[role="muted"] { color: $muted; font-size: 9pt; }
QLabel[role="section"] { color: $muted; font-size: 8pt; font-weight: 700; }
QLabel[role="h1"] { font-size: 19pt; font-weight: 700; }
QLabel[role="h2"] { font-size: 11.5pt; font-weight: 600; }
QLabel[role="hint"] { color: $faint; font-size: 8.5pt; }
QLabel[role="unit"] { color: $faint; font-size: 9pt; }

QToolButton { background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 5px; }
QToolButton:hover { background: $hover; }
QToolButton:pressed { background: $pressed; }
QToolButton:checked { background: $accent_soft; color: $accent; }
QToolButton:disabled { color: $faint; }
QToolButton[textual="true"] { padding: 5px 9px; font-weight: 600; }
QToolButton::menu-indicator { image: none; width: 0; }
QToolButton#fmtB { font-weight: 800; font-size: 11pt; min-width: 22px; }
QToolButton#fmtI { font-style: italic; font-family: "Georgia"; font-size: 11.5pt; min-width: 22px; }

QPushButton { background: $surface; border: 1px solid $border_strong; border-radius: 9px; padding: 7px 14px; font-weight: 600; }
QPushButton:hover { background: $hover; }
QPushButton:pressed { background: $pressed; }
QPushButton:disabled { color: $faint; background: $surface2; border-color: $border; }
QPushButton[kind="primary"] { background: $accent; color: $accent_text; border: 1px solid $accent; }
QPushButton[kind="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[kind="primary"]:disabled { background: $border_strong; border-color: $border_strong; color: $surface; }
QPushButton[kind="ghost"] { border: 1px solid transparent; background: transparent; color: $muted; padding: 6px 10px; }
QPushButton[kind="ghost"]:hover { background: $hover; color: $text; }
QPushButton[kind="chip"] { border: 1px solid $border; background: $surface; border-radius: 16px; padding: 6px 14px; font-weight: 500; text-align: left; }
QPushButton[kind="chip"]:hover { border-color: $accent; background: $accent_soft; }
QPushButton::menu-indicator { image: none; width: 0; }

QLineEdit, QPlainTextEdit, QComboBox, QDoubleSpinBox, QSpinBox, QFontComboBox {
    background: $surface; border: 1px solid $border_strong; border-radius: 8px; padding: 5px 8px;
    selection-background-color: $accent; selection-color: #FFFFFF; }
QLineEdit:hover, QComboBox:hover, QDoubleSpinBox:hover, QPlainTextEdit:hover { border-color: $faint; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QComboBox:on { border: 1px solid $accent; }
QLineEdit:disabled, QComboBox:disabled, QDoubleSpinBox:disabled, QPlainTextEdit:disabled { color: $faint; background: $surface2; border-color: $border; }
QPlainTextEdit { padding: 6px; }
QComboBox { padding-right: 22px; }
QComboBox::drop-down { border: none; width: 22px; subcontrol-origin: padding; subcontrol-position: center right; }
QComboBox::down-arrow { image: url($chevron); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: $surface; border: 1px solid $border; border-radius: 8px; padding: 4px;
    selection-background-color: $accent_soft; selection-color: $text; outline: 0; }
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button, QSpinBox::up-button, QSpinBox::down-button { width: 0; border: none; }

QFrame#card { background: $surface; border: 1px solid $border; border-radius: 12px; }
QFrame#floating { background: $surface; border: 1px solid $border; border-radius: 12px; }
QFrame#segment { background: $surface2; border: 1px solid $border; border-radius: 9px; }
QFrame#segment QToolButton { border-radius: 7px; padding: 4px 8px; }
QFrame#segment QToolButton:checked { background: $surface; border: 1px solid $border_strong; }
QFrame#vsep { background: $border; }
QFrame#dropzone { background: $surface; border: 2px dashed $border_strong; border-radius: 18px; }
QFrame#dropzone[hot="true"] { border-color: $accent; background: $accent_soft; }
QFrame#iconBadge { background: $accent_soft; border-radius: 10px; }
QFrame#banner { background: $accent_soft; border-bottom: 1px solid $border; }

QLabel[chip="ok"] { background: $ok_soft; color: $ok; border-radius: 9px; padding: 2px 8px; font-size: 8.5pt; font-weight: 600; }
QLabel[chip="warn"] { background: $warn_soft; color: $warn; border-radius: 9px; padding: 2px 8px; font-size: 8.5pt; font-weight: 600; }
QLabel[chip="danger"] { background: $danger_soft; color: $danger; border-radius: 9px; padding: 2px 8px; font-size: 8.5pt; font-weight: 600; }
QLabel[chip="accent"] { background: $accent_soft; color: $accent; border-radius: 9px; padding: 2px 8px; font-size: 8.5pt; font-weight: 600; }
QLabel[chip="neutral"] { background: $surface2; color: $muted; border: 1px solid $border; border-radius: 9px; padding: 2px 8px; font-size: 8.5pt; font-weight: 600; }

QListWidget { background: transparent; border: none; outline: 0; }
QListWidget#issues::item { padding: 8px 10px; border-radius: 8px; margin: 1px 0; }
QListWidget#issues::item:hover { background: $hover; }
QListWidget#issues::item:selected { background: $accent_soft; color: $text; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border_strong; border-radius: 4px; min-height: 32px; }
QScrollBar::handle:vertical:hover { background: $faint; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border_strong; border-radius: 4px; min-width: 32px; }
QScrollBar::handle:horizontal:hover { background: $faint; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }

QMenu { background: $surface; border: 1px solid $border; border-radius: 10px; padding: 6px; }
QMenu::item { padding: 7px 28px 7px 10px; border-radius: 6px; }
QMenu::item:selected { background: $accent_soft; color: $text; }
QMenu::item:disabled { color: $faint; }
QMenu::separator { height: 1px; background: $border; margin: 5px 6px; }
QMenu::icon { padding-left: 6px; }
QToolTip { background: $tooltip_bg; color: $tooltip_fg; border: none; border-radius: 6px; padding: 5px 8px; }
QGraphicsView { border: none; background: $canvas; }
QSplitter::handle { background: transparent; }
QDialog { background: $surface; }
QMessageBox { background: $surface; }
QProgressBar { background: $surface2; border: none; border-radius: 3px; height: 6px; }
QProgressBar::chunk { background: $accent; border-radius: 3px; }
""")


def apply(app: QApplication, name: str = "light"):
    T.set(name)
    f = QFont("Segoe UI Variable Text")
    if not f.exactMatch():
        f = QFont("Segoe UI")
    f.setPointSizeF(9.5)
    app.setFont(f)
    vals = dict(T.c)
    vals["chevron"] = _asset("chevron-down", T["muted"])
    app.setStyleSheet(QSS.substitute(vals))
