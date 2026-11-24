"""Современные элементы интерфейса: переключатель, сегменты, карточки, уведомления, загрузка,
стартовый экран, панель масштаба, строка поиска."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import (Property, QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRectF, QSize, Qt,
                            QTimer, Signal)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QGraphicsDropShadowEffect,
                               QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from .theme import T, icon


def shadow(w: QWidget, blur=28, dy=6, alpha=40):
    e = QGraphicsDropShadowEffect(w)
    e.setBlurRadius(blur)
    e.setOffset(0, dy)
    e.setColor(T.qc("shadow", alpha))
    w.setGraphicsEffect(e)


def tbtn(icon_name: Optional[str] = None, tip: str = "", text: str = "", checkable=False, size=18,
         slot: Optional[Callable] = None) -> QToolButton:
    b = QToolButton()
    if icon_name:
        b.setIcon(icon(icon_name, size=size))
        b.setIconSize(QSize(size, size))
    if text:
        b.setText(text)
        b.setProperty("textual", True)
        if icon_name:
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setCursor(Qt.PointingHandCursor)
    b.setAutoRaise(True)
    if slot:
        b.clicked.connect(slot)
    return b


def vsep(h=22) -> QFrame:
    f = QFrame()
    f.setObjectName("vsep")
    f.setFixedSize(1, h)
    return f


def chip(text: str, kind: str = "neutral") -> QLabel:
    l = QLabel(text)
    l.setProperty("chip", kind)
    l.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)     # по размеру текста, не на всю ширину
    return l


def label(text: str, role: str | None = None, wrap=False) -> QLabel:
    l = QLabel(text)
    if role:
        l.setProperty("role", role)
    l.setWordWrap(wrap)
    return l


def restyle(w: QWidget):
    w.style().unpolish(w)
    w.style().polish(w)


# ------------------------------------------------------------------ переключатель
class ToggleSwitch(QAbstractButton):
    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setText(text)
        self.setCursor(Qt.PointingHandCursor)
        self._pos = 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, on):
        self._anim.stop()
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def setChecked(self, v):
        super().setChecked(v)
        self._anim.stop()
        self._pos = 1.0 if v else 0.0
        self.update()

    def get_knob(self):
        return self._pos

    def set_knob(self, v):
        self._pos = v
        self.update()

    knob = Property(float, get_knob, set_knob)

    def sizeHint(self):
        w = 40 + (self.fontMetrics().horizontalAdvance(self.text()) + 10 if self.text() else 0)
        return QSize(w, 24)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        track = QRectF(1, 3, 36, 20)
        on = T.qc("accent")
        off = T.qc("border_strong")
        c = QColor(int(off.red() + (on.red() - off.red()) * self._pos), int(off.green() + (on.green() - off.green()) * self._pos),
                   int(off.blue() + (on.blue() - off.blue()) * self._pos))
        if not self.isEnabled():
            c = T.qc("border")
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(track, 10, 10)
        p.setBrush(QColor("#FFFFFF"))
        x = track.left() + 2 + self._pos * 16
        p.drawEllipse(QRectF(x, track.top() + 2, 16, 16))
        if self.text():
            p.setPen(T.qc("text") if self.isEnabled() else T.qc("faint"))
            p.drawText(QRectF(46, 0, self.width() - 46, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())


# ------------------------------------------------------------------ сегменты
class Segmented(QFrame):
    changed = Signal(str)

    def __init__(self, items: list[tuple[str, str, str]], size=16):
        """items: (ключ, иконка, подсказка)."""
        super().__init__()
        self.setObjectName("segment")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QToolButton] = {}
        for key, ic, tip in items:
            b = tbtn(ic, tip, checkable=True, size=size)
            b.clicked.connect(lambda _=False, k=key: self.changed.emit(k))
            self.group.addButton(b)
            lay.addWidget(b)
            self.buttons[key] = b

    def set_value(self, key: Optional[str]):
        self.group.setExclusive(False)
        for k, b in self.buttons.items():
            b.setChecked(k == key)
        self.group.setExclusive(True)


# ------------------------------------------------------------------ карточка-секция
class Section(QFrame):
    def __init__(self, title: str, icon_name: Optional[str] = None, collapsible=True):
        super().__init__()
        self.setObjectName("card")
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 14, 12)
        v.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.head_btn = QToolButton()
        self.head_btn.setText(title.upper())
        self.head_btn.setProperty("textual", True)
        self.head_btn.setStyleSheet(f"QToolButton {{ color: {T['muted']}; font-size: 8pt; font-weight: 700; padding: 2px 0; }}"
                                    "QToolButton:hover { background: transparent; }")
        if icon_name:
            self.head_btn.setIcon(icon(icon_name, T["muted"], 14))
            self.head_btn.setIconSize(QSize(14, 14))
            self.head_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        head.addWidget(self.head_btn)
        head.addStretch()
        self.extra = QHBoxLayout()
        head.addLayout(self.extra)
        self.chev = QToolButton()
        self.chev.setIcon(icon("chevron-up", T["faint"], 14))
        self.chev.setIconSize(QSize(14, 14))
        self.chev.setVisible(collapsible)
        head.addWidget(self.chev)
        v.addLayout(head)
        self.body = QWidget()
        self.lay = QVBoxLayout(self.body)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(8)
        v.addWidget(self.body)
        if collapsible:
            self.head_btn.clicked.connect(self.toggle)
            self.chev.clicked.connect(self.toggle)
            self.head_btn.setCursor(Qt.PointingHandCursor)

    def toggle(self):
        vis = not self.body.isVisible()
        self.body.setVisible(vis)
        self.chev.setIcon(icon("chevron-up" if vis else "chevron-down", T["faint"], 14))

    def row(self, *widgets, stretch_last=False, spacing=6) -> QHBoxLayout:
        h = QHBoxLayout()
        h.setSpacing(spacing)
        for w in widgets:
            if isinstance(w, int):
                h.addSpacing(w)
            elif w is None:
                h.addStretch()
            else:
                h.addWidget(w)
        self.lay.addLayout(h)
        return h


# ------------------------------------------------------------------ уведомление
class Toast(QFrame):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("floating")
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 9, 14, 9)
        h.setSpacing(8)
        self.ic = QLabel()
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setMaximumWidth(520)
        h.addWidget(self.ic)
        h.addWidget(self.text)
        self.eff = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.eff)
        self.anim = QPropertyAnimation(self.eff, b"opacity", self)
        self.timer = QTimer(self, singleShot=True, timeout=self._fade)
        self.hide()

    def show_msg(self, msg: str, kind: str = "info", ms: int = 3500):
        name, col = {"ok": ("check-circle", T["ok"]), "warn": ("alert", T["warn"]),
                     "error": ("alert", T["danger"])}.get(kind, ("info", T["accent"]))
        self.ic.setPixmap(icon(name, col, 18).pixmap(18, 18))
        self.text.setText(msg)
        self.adjustSize()
        self.reposition()
        self.anim.stop()
        self.eff.setOpacity(1.0)
        self.show()
        self.raise_()
        self.timer.start(ms)

    def reposition(self):
        p = self.parentWidget()
        if p:
            self.adjustSize()
            self.move((p.width() - self.width()) // 2, 16)      # сверху по центру — не мешает масштабу

    def _fade(self):
        self.anim.setDuration(400)
        self.anim.setStartValue(1.0)
        self.anim.setEndValue(0.0)
        self.anim.finished.connect(self.hide)
        self.anim.start()


# ------------------------------------------------------------------ загрузка
class Spinner(QWidget):
    def __init__(self, parent=None, size=36):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.angle = 0
        self.timer = QTimer(self, interval=16, timeout=self._tick)

    def _tick(self):
        self.angle = (self.angle + 6) % 360
        self.update()

    def showEvent(self, e):
        self.timer.start()

    def hideEvent(self, e):
        self.timer.stop()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(4, 4, self.width() - 8, self.height() - 8)
        p.setPen(QPen(T.qc("border"), 4, cap=Qt.RoundCap))
        p.drawEllipse(r)
        p.setPen(QPen(T.qc("accent"), 4, cap=Qt.RoundCap))
        p.drawArc(r, -self.angle * 16, 100 * 16)


class BusyOverlay(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        card = QFrame()
        card.setObjectName("floating")
        card.setFixedWidth(380)
        v = QVBoxLayout(card)
        v.setContentsMargins(28, 26, 28, 24)
        v.setSpacing(14)
        v.setAlignment(Qt.AlignHCenter)
        self.spin = Spinner()
        v.addWidget(self.spin, 0, Qt.AlignHCenter)
        self.title = label("Подождите…", "h2")
        self.title.setAlignment(Qt.AlignHCenter)
        self.msg = label("", "muted", wrap=True)
        self.msg.setAlignment(Qt.AlignHCenter)
        v.addWidget(self.title)
        v.addWidget(self.msg)
        lay.addWidget(card)
        shadow(card, 40, 10, 60)
        self.hide()

    def start(self, title: str, msg: str):
        self.title.setText(title)
        self.msg.setText(msg)
        self.setStyleSheet(f"background: rgba({'0,0,0,110' if T.name == 'dark' else '243,244,246,170'});")
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()

    def stop(self):
        self.hide()


# ------------------------------------------------------------------ стартовый экран
class DropZone(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("dropzone")

    def set_hot(self, hot: bool):
        self.setProperty("hot", hot)
        restyle(self)


class WelcomeView(QWidget):
    open_clicked = Signal()
    file_chosen = Signal(str)

    def __init__(self, samples: list[tuple[str, str, str]], recent: list[str]):
        super().__init__()
        self.setObjectName("welcome")
        self.setAttribute(Qt.WA_StyledBackground, True)
        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignCenter)
        col = QWidget()
        col.setMaximumWidth(760)
        v = QVBoxLayout(col)
        v.setSpacing(18)
        t = label("Конвертер-редактор документов", "h1")
        t.setAlignment(Qt.AlignHCenter)
        s = label("PDF → Word и Excel с сохранением верстки: рамки и штампы, таблицы, печати, сканы с OCR.", "muted", True)
        s.setAlignment(Qt.AlignHCenter)
        v.addWidget(t)
        v.addWidget(s)
        v.addSpacing(6)

        self.zone = DropZone()
        z = QVBoxLayout(self.zone)
        z.setContentsMargins(40, 36, 40, 36)
        z.setSpacing(12)
        z.setAlignment(Qt.AlignHCenter)
        badge = QFrame()
        badge.setObjectName("iconBadge")
        badge.setFixedSize(64, 64)
        bl = QVBoxLayout(badge)
        bl.setContentsMargins(0, 0, 0, 0)
        ic = QLabel()
        ic.setPixmap(icon("upload", T["accent"], 30).pixmap(30, 30))
        ic.setAlignment(Qt.AlignCenter)
        bl.addWidget(ic)
        z.addWidget(badge, 0, Qt.AlignHCenter)
        z.addWidget(self._center(label("Перетащите файл сюда", "h2")))
        z.addWidget(self._center(label("PDF, DOCX или XLSX", "muted")))
        btn = QPushButton("  Выбрать файл")
        btn.setIcon(icon("open", "#FFFFFF", 18))
        btn.setProperty("kind", "primary")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setMinimumHeight(38)
        btn.clicked.connect(self.open_clicked)
        z.addWidget(btn, 0, Qt.AlignHCenter)
        z.addWidget(self._center(label("Ctrl+O", "hint")))
        v.addWidget(self.zone)

        if samples:
            v.addSpacing(4)
            v.addWidget(label("ПРИМЕРЫ", "section"))
            row = QHBoxLayout()
            row.setSpacing(10)
            for path, title, ic_name in samples:
                b = QPushButton("  " + title)
                b.setIcon(icon(ic_name, T["accent"], 18))
                b.setProperty("kind", "chip")
                b.setCursor(Qt.PointingHandCursor)
                b.setToolTip(path)
                b.clicked.connect(lambda _=False, p=path: self.file_chosen.emit(p))
                row.addWidget(b)
            row.addStretch()
            v.addLayout(row)
        if recent:
            v.addWidget(label("НЕДАВНИЕ", "section"))
            for path in recent[:5]:
                b = QPushButton("  " + Path(path).name + "    " + str(Path(path).parent))
                b.setIcon(icon("clock", T["muted"], 16))
                b.setProperty("kind", "ghost")
                b.setStyleSheet("text-align: left;")
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _=False, p=path: self.file_chosen.emit(p))
                v.addWidget(b)
        outer.addWidget(col)

    @staticmethod
    def _center(w: QLabel) -> QLabel:
        w.setAlignment(Qt.AlignHCenter)
        return w


# ------------------------------------------------------------------ обновление
class UpdateBanner(QFrame):
    install = Signal()
    later = Signal()
    skip = Signal()
    notes = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("banner")
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 8, 12, 8)
        h.setSpacing(10)
        ic = QLabel()
        ic.setPixmap(icon("sparkles", T["accent"], 20).pixmap(20, 20))
        h.addWidget(ic)
        v = QVBoxLayout()
        v.setSpacing(0)
        self.title = label("", "h2")
        self.sub = label("", "muted")
        v.addWidget(self.title)
        v.addWidget(self.sub)
        h.addLayout(v, 1)
        self.notes_btn = QPushButton("Что нового")
        self.notes_btn.setProperty("kind", "ghost")
        self.notes_btn.clicked.connect(self.notes)
        skip = QPushButton("Пропустить версию")
        skip.setProperty("kind", "ghost")
        skip.clicked.connect(self.skip)
        go = QPushButton("  Скачать и установить")
        go.setIcon(icon("download", "#FFFFFF", 16))
        go.setProperty("kind", "primary")
        go.setCursor(Qt.PointingHandCursor)
        go.clicked.connect(self.install)
        h.addWidget(self.notes_btn)
        h.addWidget(skip)
        h.addWidget(go)
        h.addWidget(tbtn("x", "Напомнить позже", size=16, slot=self.later.emit))
        self.hide()

    def show_update(self, version: str, notes: str, size_hint: str, has_page: bool):
        self.title.setText(f"Доступна новая версия {version}")
        first = next((l.strip(" -•*#") for l in notes.splitlines() if l.strip(" -•*#")), "")
        self.sub.setText((first[:140] + ("…" if len(first) > 140 else "")) if first else size_hint)
        self.notes_btn.setVisible(has_page)
        self.show()


# ------------------------------------------------------------------ масштаб
class ZoomPill(QFrame):
    zoom_in = Signal()
    zoom_out = Signal()
    fit = Signal()
    actual = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("floating")
        h = QHBoxLayout(self)
        h.setContentsMargins(4, 4, 4, 4)
        h.setSpacing(2)
        h.addWidget(tbtn("zoom-out", "Уменьшить (Ctrl+−)", size=16, slot=self.zoom_out.emit))
        self.lbl = QToolButton()
        self.lbl.setText("100 %")
        self.lbl.setProperty("textual", True)
        self.lbl.setToolTip("Натуральный размер (Ctrl+0)")
        self.lbl.setMinimumWidth(56)
        self.lbl.clicked.connect(self.actual.emit)
        h.addWidget(self.lbl)
        h.addWidget(tbtn("zoom-in", "Увеличить (Ctrl+=)", size=16, slot=self.zoom_in.emit))
        h.addWidget(vsep(18))
        h.addWidget(tbtn("fit", "По ширине (Ctrl+1)", size=16, slot=self.fit.emit))
        shadow(self, 22, 4, 35)

    def set_zoom(self, z: float):
        self.lbl.setText(f"{z * 100:.0f} %")


# ------------------------------------------------------------------ поиск
class FindBar(QFrame):
    find_next = Signal(str, bool)
    replace_one = Signal(str, str, bool)
    replace_all = Signal(str, str, bool)
    closed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("floating")
        self.setFixedWidth(420)
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        r1 = QHBoxLayout()
        self.what = QLineEdit()
        self.what.setPlaceholderText("Найти в документе")
        self.what.addAction(icon("search", T["faint"], 16), QLineEdit.LeadingPosition)
        self.what.returnPressed.connect(lambda: self.find_next.emit(self.what.text(), self.case.isChecked()))
        self.case = tbtn(None, "Учитывать регистр", "Aa", checkable=True)
        nxt = tbtn("chevron-down", "Следующее (Enter)", size=16,
                   slot=lambda: self.find_next.emit(self.what.text(), self.case.isChecked()))
        cls = tbtn("x", "Закрыть (Esc)", size=16, slot=self.close_bar)
        r1.addWidget(self.what, 1); r1.addWidget(self.case); r1.addWidget(nxt); r1.addWidget(cls)
        r2 = QHBoxLayout()
        self.repl = QLineEdit()
        self.repl.setPlaceholderText("Заменить на")
        self.repl.addAction(icon("replace", T["faint"], 16), QLineEdit.LeadingPosition)
        b1 = QPushButton("Заменить")
        b1.clicked.connect(lambda: self.replace_one.emit(self.what.text(), self.repl.text(), self.case.isChecked()))
        b2 = QPushButton("Все")
        b2.setProperty("kind", "primary")
        b2.clicked.connect(lambda: self.replace_all.emit(self.what.text(), self.repl.text(), self.case.isChecked()))
        r2.addWidget(self.repl, 1); r2.addWidget(b1); r2.addWidget(b2)
        self.status = label("", "muted")
        v.addLayout(r1); v.addLayout(r2); v.addWidget(self.status)
        shadow(self, 30, 8, 45)
        self.hide()

    def open_bar(self):
        self.reposition()
        self.show()
        self.raise_()
        self.what.setFocus()
        self.what.selectAll()

    def close_bar(self):
        self.hide()
        self.closed.emit()

    def reposition(self):
        p = self.parentWidget()
        if p:
            self.adjustSize()
            self.move(p.width() - self.width() - 20, 14)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close_bar()
        else:
            super().keyPressEvent(e)
