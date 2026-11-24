"""Панели: миниатюры страниц, инспектор свойств, проблемы; окно проверки качества."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QKeySequence, QPainter, QPainterPath, QPixmap, QShortcut
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDialog, QDoubleSpinBox, QFontComboBox, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPlainTextEdit,
                               QPushButton, QScrollArea, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout,
                               QWidget)

from .theme import T, icon
from .widgets import Section, Segmented, ToggleSwitch, chip, label, shadow, tbtn

NUMBER_FORMATS = [("Авто — по тексту ячейки", ""), ("Текст", "@"), ("Целое  ·  1234", "0"),
                  ("Дробное  ·  1234,50", "0.00"), ("С разрядами  ·  1 234", "#,##0"),
                  ("С разрядами  ·  1 234,50", "#,##0.00"), ("Процент  ·  12 %", "0%"),
                  ("Процент  ·  12,5 %", "0.0%"), ("Дата  ·  31.12.2025", "DD.MM.YYYY"), ("Дата  ·  31.12.25", "DD.MM.YY")]
KIND_ICON = {"block": "text", "table": "table", "stamp": "stamp", "image": "image", "seal": "seal",
             "signature": "signature", "frame": "frame", "cell": "table"}


# ====================================================================== миниатюры
class _ThumbDelegate(QStyledItemDelegate):
    def sizeHint(self, opt, idx):
        return QSize(150, 220)

    def paint(self, p: QPainter, opt, idx):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = opt.rect.adjusted(8, 6, -8, -6)
        sel = bool(opt.state & QStyle.State_Selected)
        hov = bool(opt.state & QStyle.State_MouseOver)
        if sel or hov:
            p.setPen(Qt.NoPen)
            p.setBrush(T.qc("accent_soft") if sel else T.qc("hover"))
            p.drawRoundedRect(QRectF(r), 10, 10)
        pm: QPixmap = idx.data(Qt.DecorationRole)
        if isinstance(pm, QIcon):
            pm = pm.pixmap(QSize(120, 170))
        if pm and not pm.isNull():
            w, h = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
            x = r.x() + (r.width() - w) / 2
            y = r.y() + 10
            img = QRectF(x, y, w, h)
            p.setPen(Qt.NoPen)
            p.setBrush(T.qc("shadow", 25))
            p.drawRoundedRect(img.adjusted(-1, 1, 1, 3), 4, 4)
            path = QPainterPath()
            path.addRoundedRect(img, 3, 3)
            p.setClipPath(path)
            p.drawPixmap(img.toRect(), pm)
            p.setClipping(False)
            p.setPen(T.qc("accent") if sel else T.qc("border_strong"))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(img, 3, 3)
            if sel:
                pen = p.pen(); pen.setWidthF(2); p.setPen(pen)
                p.drawRoundedRect(img.adjusted(-1.5, -1.5, 1.5, 1.5), 4, 4)
        f = QFont(opt.font)
        f.setBold(sel)
        p.setFont(f)
        p.setPen(T.qc("accent") if sel else T.qc("muted"))
        p.drawText(QRect(r.x(), r.bottom() - 24, r.width(), 20), Qt.AlignCenter, idx.data(Qt.DisplayRole))
        p.restore()


class ThumbnailPanel(QListWidget):
    page_chosen = Signal(int)

    def __init__(self):
        super().__init__()
        self.setItemDelegate(_ThumbDelegate(self))
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.currentRowChanged.connect(lambda r: r >= 0 and self.page_chosen.emit(r))

    def set_pages(self, images: list[QImage]):
        self.blockSignals(True)
        self.clear()
        for i, img in enumerate(images):
            it = QListWidgetItem(QIcon(QPixmap.fromImage(img)), f"{i + 1}")
            self.addItem(it)
        self.blockSignals(False)

    def update_page(self, i: int, img: QImage):
        if 0 <= i < self.count():
            self.item(i).setIcon(QIcon(QPixmap.fromImage(img)))


# ====================================================================== инспектор
class PropertiesPanel(QWidget):
    text_applied = Signal(str)
    style_changed = Signal(dict)
    align_changed = Signal(str)
    position_changed = Signal(float, float)
    lock_changed = Signal(bool)
    number_format_changed = Signal(str)
    borders_changed = Signal(list, float)

    def __init__(self):
        super().__init__()
        self.setObjectName("inspectorBody")
        self._updating = False
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)

        # --- пустое состояние
        self.empty = QWidget()
        ev = QVBoxLayout(self.empty)
        ev.setContentsMargins(6, 30, 6, 6)
        ev.setSpacing(10)
        badge = QFrame(); badge.setObjectName("iconBadge"); badge.setFixedSize(52, 52)
        bl = QVBoxLayout(badge); bl.setContentsMargins(0, 0, 0, 0)
        bi = QLabel(); bi.setPixmap(icon("cursor", T["accent"], 24).pixmap(24, 24)); bi.setAlignment(Qt.AlignCenter)
        bl.addWidget(bi)
        ev.addWidget(badge, 0, Qt.AlignHCenter)
        t = label("Выберите элемент", "h2"); t.setAlignment(Qt.AlignHCenter)
        s = label("Щёлкните по тексту, ячейке таблицы, изображению или рамке на листе.", "muted", True)
        s.setAlignment(Qt.AlignHCenter)
        ev.addWidget(t); ev.addWidget(s); ev.addSpacing(14)
        for ic, key, txt in (("pen", "Двойной щелчок", "правка текста"), ("move", "Перетаскивание", "перемещение"),
                             ("layers", "Ctrl+U", "сверка с оригиналом"), ("search", "Ctrl+F", "поиск и замена"),
                             ("shield", "F9", "проверка качества")):
            row = QHBoxLayout(); row.setSpacing(10)
            il = QLabel(); il.setPixmap(icon(ic, T["muted"], 16).pixmap(16, 16))
            k = chip(key, "neutral")
            row.addWidget(il); row.addWidget(k); row.addWidget(label(txt, "muted")); row.addStretch()
            ev.addLayout(row)
        ev.addStretch()
        root.addWidget(self.empty)

        # --- заголовок элемента
        self.header = QWidget()
        hv = QHBoxLayout(self.header); hv.setContentsMargins(0, 0, 0, 0); hv.setSpacing(12)
        self.kind_badge = QFrame(); self.kind_badge.setObjectName("iconBadge"); self.kind_badge.setFixedSize(40, 40)
        kb = QVBoxLayout(self.kind_badge); kb.setContentsMargins(0, 0, 0, 0)
        self.kind_icon = QLabel(); self.kind_icon.setAlignment(Qt.AlignCenter); kb.addWidget(self.kind_icon)
        hv.addWidget(self.kind_badge, 0, Qt.AlignTop)
        tv = QVBoxLayout(); tv.setSpacing(4)
        self.title = label("", "h2", True)
        self.subtitle = label("", "muted", True)
        self.chips = QHBoxLayout(); self.chips.setSpacing(6)
        tv.addWidget(self.title); tv.addWidget(self.subtitle); tv.addLayout(self.chips)
        hv.addLayout(tv, 1)
        root.addWidget(self.header)

        # --- положение
        self.g_pos = Section("Положение и размер", "move")
        self.x, self.y = self._spin(), self._spin()
        self.x.valueChanged.connect(self._pos); self.y.valueChanged.connect(self._pos)
        g = QGridLayout(); g.setHorizontalSpacing(8); g.setVerticalSpacing(6)
        g.addWidget(label("X", "muted"), 0, 0); g.addWidget(self.x, 0, 1); g.addWidget(label("мм", "unit"), 0, 2)
        g.addWidget(label("Y", "muted"), 0, 3); g.addWidget(self.y, 0, 4); g.addWidget(label("мм", "unit"), 0, 5)
        self.g_pos.lay.addLayout(g)
        self.size_lbl = label("", "muted")
        self.g_pos.lay.addWidget(self.size_lbl)
        self.lock = ToggleSwitch("Закрепить на листе")
        self.lock.setToolTip("Закреплённый элемент нельзя сдвинуть или изменить случайно")
        self.lock.toggled.connect(lambda v: not self._updating and self.lock_changed.emit(v))
        self.g_pos.lay.addWidget(self.lock)
        root.addWidget(self.g_pos)

        # --- текст
        self.g_text = Section("Текст", "text")
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("Текст элемента. Каждая строка — строка документа.")
        self.text.setMinimumHeight(86)
        self.text.setMaximumHeight(170)
        self.text.setLineWrapMode(QPlainTextEdit.NoWrap)
        QShortcut(QKeySequence("Ctrl+Return"), self.text, activated=self._apply_text)
        self.g_text.lay.addWidget(self.text)
        self.apply_btn = QPushButton("Применить")
        self.apply_btn.setProperty("kind", "primary")
        self.apply_btn.setCursor(Qt.PointingHandCursor)
        self.apply_btn.clicked.connect(self._apply_text)
        self.g_text.row(label("Ctrl+Enter", "hint"), None, self.apply_btn)
        root.addWidget(self.g_text)

        # --- типографика
        self.g_font = Section("Типографика", "palette")
        self.family = QFontComboBox()
        self.family.currentFontChanged.connect(lambda f: self._style(family=f.family()))
        self.g_font.lay.addWidget(self.family)
        self.size = QDoubleSpinBox(); self.size.setRange(2, 200); self.size.setDecimals(1); self.size.setSingleStep(0.5)
        self.size.setKeyboardTracking(False); self.size.setSuffix(" пт"); self.size.setFixedWidth(84)
        self.size.setAlignment(Qt.AlignCenter)
        self.size.valueChanged.connect(lambda v: self._style(size=v))
        dec = tbtn("minus", "Уменьшить кегль", size=14, slot=lambda: self.size.setValue(self.size.value() - 0.5))
        inc = tbtn("plus", "Увеличить кегль", size=14, slot=lambda: self.size.setValue(self.size.value() + 0.5))
        self.bold = tbtn(None, "Полужирный (Ctrl+B)", "Ж", checkable=True); self.bold.setObjectName("fmtB")
        self.italic = tbtn(None, "Курсив (Ctrl+I)", "К", checkable=True); self.italic.setObjectName("fmtI")
        self.bold.toggled.connect(lambda v: self._style(bold=v))
        self.italic.toggled.connect(lambda v: self._style(italic=v))
        self.color = QToolButton(); self.color.setToolTip("Цвет текста"); self.color.setCursor(Qt.PointingHandCursor)
        self.color.clicked.connect(self._pick_color)
        self.g_font.row(dec, self.size, inc, None, self.bold, self.italic, self.color, spacing=4)
        self.conf = QLabel()
        self.g_font.row(self.conf, None)
        root.addWidget(self.g_font)

        # --- выравнивание
        self.g_align = Section("Выравнивание", "align-left")
        self.align_seg = Segmented([("left", "align-left", "По левому краю (Ctrl+L)"),
                                    ("center", "align-center", "По центру (Ctrl+E)"),
                                    ("right", "align-right", "По правому краю (Ctrl+R)")], 18)
        self.align_seg.changed.connect(self.align_changed)
        self.align_btns = self.align_seg.buttons
        self.g_align.row(self.align_seg, None)
        root.addWidget(self.g_align)

        # --- ячейка
        self.g_cell = Section("Ячейка таблицы", "table")
        self.g_cell.lay.addWidget(label("Распознанное значение", "muted"))
        self.cell_info = chip("—", "accent")
        self.cell_info.setWordWrap(True)
        self.g_cell.lay.addWidget(self.cell_info)
        self.g_cell.lay.addWidget(label("Формат числа (Excel)", "muted"))
        self.numfmt = QComboBox(); self.numfmt.setEditable(True)
        for lbl_, code in NUMBER_FORMATS:
            self.numfmt.addItem(lbl_, code)
        self.numfmt.activated.connect(lambda i: self.number_format_changed.emit(self.numfmt.itemData(i)))
        self.numfmt.lineEdit().editingFinished.connect(self._numfmt_typed)
        self.g_cell.lay.addWidget(self.numfmt)
        self.g_cell.lay.addWidget(label("Границы", "muted"))
        self.border_w = QComboBox()
        for lbl_, w in (("Тонкая  ·  0,25 мм", 0.25), ("Средняя  ·  0,5 мм", 0.5), ("Основная  ·  0,7 мм", 0.7)):
            self.border_w.addItem(lbl_, w)
        self.g_cell.lay.addWidget(self.border_w)
        brow = QHBoxLayout(); brow.setSpacing(2)
        for ic, tip, sides, none in (("b-all", "Все границы", ["top", "bottom", "left", "right"], False),
                                     ("b-top", "Верхняя", ["top"], False), ("b-bottom", "Нижняя", ["bottom"], False),
                                     ("b-left", "Левая", ["left"], False), ("b-right", "Правая", ["right"], False),
                                     ("b-none", "Убрать все", ["top", "bottom", "left", "right"], True)):
            b = tbtn(ic, tip, size=20)
            b.clicked.connect(lambda _=False, s=sides, n=none: self.borders_changed.emit(s, 0.0 if n else self.border_w.currentData()))
            brow.addWidget(b)
        brow.addStretch()
        self.g_cell.lay.addLayout(brow)
        root.addWidget(self.g_cell)
        root.addStretch()
        self.show_info(None)

    @staticmethod
    def _spin() -> QDoubleSpinBox:
        sb = QDoubleSpinBox()
        sb.setRange(-500, 2000); sb.setDecimals(2); sb.setSingleStep(0.5); sb.setKeyboardTracking(False)
        sb.setAlignment(Qt.AlignRight)
        return sb

    # ------------------------------------------------------------------
    def show_info(self, info: Optional[dict]):
        self._updating = True
        try:
            sections = (self.g_pos, self.g_text, self.g_font, self.g_align, self.g_cell)
            if not info:
                self.empty.show(); self.header.hide()
                for s in sections:
                    s.hide()
                self.title.setText("Ничего не выбрано")
                return
            self.empty.hide(); self.header.show()
            kind = info.get("kind", "block")
            self.kind_icon.setPixmap(icon(KIND_ICON.get(kind, "file"), T["accent"], 20).pixmap(20, 20))
            self.title.setText(info["title"])
            self.subtitle.setText(info.get("subtitle", ""))
            self.subtitle.setVisible(bool(info.get("subtitle")))
            while self.chips.count():
                w = self.chips.takeAt(0).widget()
                if w:                         # убрать сразу, иначе старый значок виден до удаления
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
            for text, k in info.get("chips", []):
                self.chips.addWidget(chip(text, k))
            self.chips.addStretch()

            box = info.get("box")
            self.g_pos.setVisible(box is not None)
            if box:
                self.x.setValue(box[0]); self.y.setValue(box[1])
                self.size_lbl.setText(f"Размер  {box[2] - box[0]:.2f} × {box[3] - box[1]:.2f} мм".replace(".", ","))
                movable = info.get("movable", True) and not info.get("locked")
                self.x.setEnabled(movable); self.y.setEnabled(movable)
                self.lock.setChecked(bool(info.get("locked")))
                self.lock.setEnabled(info.get("lockable", True))
            self.g_text.setVisible("text" in info)
            if "text" in info:
                self.text.setPlainText(info["text"])
                self.text.setReadOnly(bool(info.get("locked")))
                self.apply_btn.setEnabled(not info.get("locked"))
            st = info.get("style")
            self.g_font.setVisible(st is not None)
            if st:
                self.family.setCurrentFont(QFont(st["family"]))
                self.size.setValue(st["size"])
                self.bold.setChecked(st["bold"]); self.italic.setChecked(st["italic"])
                self._paint_color(st["color"])
                c = info.get("conf")
                if c is not None and c >= 0:
                    self.conf.setText(f"OCR · уверенность {c:.0f} %")
                    self.conf.setProperty("chip", "warn" if c < 70 else "ok")
                    self.conf.style().unpolish(self.conf); self.conf.style().polish(self.conf)
                    self.conf.show()
                else:
                    self.conf.hide()
            al = info.get("align")
            self.g_align.setVisible(al is not None)
            self.align_seg.set_value(al)
            cell = info.get("cell")
            self.g_cell.setVisible(cell is not None)
            if cell:
                self.cell_info.setText(cell["detected"])
                code = cell.get("number_format") or ""
                idx = self.numfmt.findData(code)
                if idx >= 0:
                    self.numfmt.setCurrentIndex(idx)
                else:
                    self.numfmt.setEditText(code)
        finally:
            self._updating = False

    def _paint_color(self, c: str):
        pm = QPixmap(22, 22); pm.fill(Qt.transparent)
        p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
        p.setPen(T.qc("border_strong")); p.setBrush(QColor(c)); p.drawRoundedRect(QRectF(3, 3, 16, 16), 4, 4); p.end()
        self.color.setIcon(QIcon(pm)); self.color.setIconSize(QSize(22, 22))
        self._color = c

    def focus_text(self):
        if self.g_text.isVisible():
            self.text.setFocus()
            self.text.selectAll()

    def _apply_text(self):
        self.text_applied.emit(self.text.toPlainText())

    def _style(self, **kw):
        if not self._updating:
            self.style_changed.emit(kw)

    def _pos(self):
        if not self._updating:
            self.position_changed.emit(self.x.value(), self.y.value())

    def _pick_color(self):
        c = QColorDialog.getColor(QColor(getattr(self, "_color", "#000000")), self, "Цвет текста")
        if c.isValid():
            self._style(color=c.name())

    def _numfmt_typed(self):
        if not self._updating:
            t = self.numfmt.currentText()
            code = next((c for l, c in NUMBER_FORMATS if l == t), t)
            self.number_format_changed.emit(code)


# ====================================================================== проблемы
class IssuesPanel(QListWidget):
    page_chosen = Signal(int)
    ICON = {"error": ("alert", "danger"), "warning": ("alert", "warn"), "info": ("info", "accent")}

    def __init__(self):
        super().__init__()
        self.setObjectName("issues")
        self.setWordWrap(True)
        self.setIconSize(QSize(18, 18))
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setResizeMode(QListWidget.Adjust)
        self.itemClicked.connect(self._go)

    def set_issues(self, issues):
        self.clear()
        for i in issues:
            ic, col = self.ICON.get(i.level, ("info", "muted"))
            it = QListWidgetItem(icon(ic, T[col], 18), i.message)
            it.setData(Qt.UserRole, i.page)
            self.addItem(it)
        if not issues:
            self.addItem(QListWidgetItem(icon("check-circle", T["ok"], 18), "Проблем не найдено."))

    def _go(self, it):
        p = it.data(Qt.UserRole)
        if p is not None:
            self.page_chosen.emit(int(p))


class ProblemsPopover(QFrame):
    """Всплывающая карточка со списком проблем (открывается из нижней панели)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("floating")
        self.setFixedSize(520, 300)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 10, 8, 10)
        h = QHBoxLayout()
        h.addWidget(label("Отчёт о проблемах", "h2"))
        h.addStretch()
        h.addWidget(tbtn("x", "Закрыть", size=16, slot=self.hide))
        v.addLayout(h)
        self.list = IssuesPanel()
        v.addWidget(self.list)
        shadow(self, 34, 10, 50)
        self.hide()

    def reposition(self):
        p = self.parentWidget()
        self.move(14, p.height() - self.height() - 12)


# ====================================================================== проверка качества
class QualityDialog(QDialog):
    def __init__(self, parent, results: dict, images: list[str], page: int):
        super().__init__(parent)
        self.setWindowTitle("Проверка качества")
        self.resize(1000, 880)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 20, 22, 18)
        v.setSpacing(14)
        v.addWidget(label("Проверка качества", "h1"))
        v.addWidget(label(f"Результат отрисован обратно в PDF и наложен на исходный лист (стр. {page + 1}). "
                          "Допуск — 0,5 мм. Ваши правки тоже видны как расхождения.", "muted", True))
        cards = QHBoxLayout(); cards.setSpacing(12)
        for name, res in results.items():
            card = QFrame(); card.setObjectName("card")
            cv = QVBoxLayout(card); cv.setContentsMargins(16, 14, 16, 14); cv.setSpacing(6)
            cv.addWidget(label(name, "section"))
            if "error" in res:
                cv.addWidget(chip("Не выполнено", "danger"))
                cv.addWidget(label(res["error"][:160], "muted", True))
            else:
                pg = next((p for p in res["pages"] if p["page"] == page), res["pages"][0])
                bad = pg["over_tol"]
                cv.addWidget(chip("В допуске" if bad == 0 else f"{bad} слов вне допуска", "ok" if bad == 0 else "warn"))
                big = label(f"{pg['max_mm']:.2f} мм", "h1")
                cv.addWidget(big)
                cv.addWidget(label("макс. смещение слова", "muted"))
                cv.addWidget(label(f"Среднее {pg['mean_mm']:.2f} мм · найдено слов {pg['words_matched']}/{pg['words_total']}"
                                   f" · чернила вне допуска {pg['ink_mismatch'] * 100:.2f} %", "muted", True))
            cards.addWidget(card, 1)
        v.addLayout(cards)
        legend = QHBoxLayout(); legend.setSpacing(8)
        for t, k in (("только в оригинале", "danger"), ("только в результате", "accent"), ("совпадает", "neutral"),
                     ("расхождение > 0,5 мм", "warn")):
            legend.addWidget(chip(t, k))
        legend.addStretch()
        v.addLayout(legend)
        sa = QScrollArea(); sa.setWidgetResizable(True)
        w = QWidget(); vv = QVBoxLayout(w); vv.setSpacing(16)
        for path in images:
            row = QVBoxLayout()
            row.addWidget(label(path.split("\\")[-1].split("/")[-1].replace(".overlay.png", ""), "section"))
            im = QLabel(); pm = QPixmap(path)
            im.setPixmap(pm.scaledToWidth(900, Qt.SmoothTransformation))
            row.addWidget(im)
            vv.addLayout(row)
        sa.setWidget(w)
        v.addWidget(sa, 1)
        b = QPushButton("Закрыть"); b.setProperty("kind", "primary"); b.clicked.connect(self.accept)
        h = QHBoxLayout(); h.addStretch(); h.addWidget(b)
        v.addLayout(h)
