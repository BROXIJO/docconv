"""Главное окно: шапка, панель форматирования, миниатюры, рабочая страница, инспектор."""
from __future__ import annotations

import copy
import io
import shutil
import tempfile
import traceback
from pathlib import Path
from typing import Callable, Optional

import pymupdf
from PySide6.QtCore import QEvent, QProcess, QRectF, QSettings, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtGui import QAction, QColor, QFont, QImage, QKeySequence, QPainter, QPixmap, QUndoCommand, QUndoStack
from PySide6.QtWidgets import (QApplication, QColorDialog, QDoubleSpinBox, QFileDialog, QFontComboBox, QFrame,
                               QHBoxLayout, QLabel, QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea,
                               QSplitter, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from docconv import editing as ed
from docconv.convert import Analysis, analyze
from docconv.docx_writer import DocxOptions, image_bytes, write_docx
from docconv.layout import PageLayout
from docconv.model import Issue
from docconv.numbers import parse_cell_text
from docconv.xlsx_writer import write_xlsx

from . import theme
from .canvas import PageScene, PageView, Sel
from .panels import ProblemsPopover, PropertiesPanel, QualityDialog, ThumbnailPanel
from .theme import T, icon
from .widgets import (BusyOverlay, FindBar, Segmented, Toast, UpdateBanner, WelcomeView, ZoomPill, chip, label,
                      restyle, tbtn, vsep)

from docconv.paths import FROZEN, PROJECT, MissingTool, resource

SAMPLES_DIR = resource("samples") if FROZEN else PROJECT / "tests" / "samples"
KIND_RU = {"seal": "Печать", "signature": "Подпись", "logo": "Логотип или штамп-изображение",
           "picture": "Изображение", "scan_background": "Фон скана", "scan_color_layer": "Цветной слой скана"}
SAMPLES = [("01_spec.pdf", "Спецификация", "table"), ("02_drawing_gost.pdf", "Чертёж с штампом", "stamp"),
           ("03_letter_seal.pdf", "Письмо с печатью", "seal"), ("04_scan.pdf", "Скан (OCR)", "file-text")]


class Worker(QThread):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)

    def __init__(self, fn: Callable, *args, with_progress: bool = False):
        super().__init__()
        self.fn, self.args, self.with_progress = fn, args, with_progress

    def run(self):
        try:
            if self.with_progress:
                self.done.emit(self.fn(*self.args, progress=lambda d, t: self.progress.emit(d, t)))
            else:
                self.done.emit(self.fn(*self.args))
        except MissingTool as e:
            self.failed.emit(str(e))
        except Exception as e:
            self.failed.emit(f"{e}\n\n{traceback.format_exc(limit=3)}")


class SnapCmd(QUndoCommand):
    """Отменяемая правка страницы: снимки «до» и «после»."""

    def __init__(self, win: "MainWindow", page: int, before: PageLayout, after: PageLayout, text: str, sel: Sel):
        super().__init__(text)
        self.win, self.page, self.before, self.after, self.sel = win, page, before, after, sel
        self.first = True

    def redo(self):
        if self.first:
            self.first = False
            return
        self.win.restore_page(self.page, self.after, self.sel)

    def undo(self):
        self.win.restore_page(self.page, self.before, self.sel)


def open_any(path: str, use_ocr: bool = True) -> tuple[Analysis, str]:
    """PDF — напрямую; DOCX/XLSX — через рендер LibreOffice в PDF и анализ геометрии."""
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        return analyze(p, use_ocr), str(p)
    from docconv.verify import render_to_pdf
    tmp = Path(tempfile.mkdtemp(prefix="docconv_open_"))
    pdf = render_to_pdf(p, tmp)
    an = analyze(pdf, use_ocr)
    an.model.issues.insert(0, Issue("info", "opened_via_pdf",
        f"Файл {p.name} открыт через LibreOffice (→ PDF → анализ геометрии). Сохраните в нужный формат."))
    return an, str(p)


class CanvasHost(QWidget):
    """Рабочая область с плавающими элементами поверх листа."""

    def __init__(self, view: PageView):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(view)
        self.floaters: list = []

    def resizeEvent(self, e):
        super().resizeEvent(e)
        for f in self.floaters:
            f()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("docconv", "editor")
        self.setWindowTitle("Конвертер-редактор документов")
        self.resize(1560, 980)
        self.setAcceptDrops(True)
        self.an: Optional[Analysis] = None
        self.ctx: Optional[ed.FontCtx] = None
        self.source = ""
        self.page = 0
        self.sel = Sel("none")
        self.scenes: dict[int, PageScene] = {}
        self.underlays: dict[int, QImage] = {}
        self.pix_cache: dict = {}
        self.workers: list[Worker] = []
        self.hits: list = []
        self.hit_pos = -1
        self.undo = QUndoStack(self)
        self.undo.cleanChanged.connect(self._title)
        self.undo.indexChanged.connect(self._title)
        self.pending_update = None
        self._create_actions()
        self._build_ui()
        self._title()
        QTimer.singleShot(2500, self._auto_check_update)

    # ================================================================== действия
    def _act(self, text, slot, shortcut=None, checkable=False, ic=None) -> QAction:
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.setCheckable(checkable)
        a.triggered.connect(slot)
        a.setData(ic)
        self.addAction(a)          # горячие клавиши работают без строки меню
        return a

    def _create_actions(self):
        self.a_open = self._act("Открыть…", self.open_dialog, "Ctrl+O", ic="open")
        self.a_save = self._act("Сохранить как…", lambda: self.save_dialog(), "Ctrl+S", ic="download")
        self.a_docx = self._act("Word (.docx)", lambda: self.save_dialog(".docx"), ic="word")
        self.a_xlsx = self._act("Excel (.xlsx)", lambda: self.save_dialog(".xlsx"), ic="excel")
        self.a_pdf = self._act("PDF", lambda: self.save_dialog(".pdf"), ic="pdf")
        self.a_check = self._act("Проверка качества", self.quality_check, "F9", ic="shield")
        self.a_undo = self._act("Отменить", self.undo.undo, QKeySequence.Undo, ic="undo")
        self.a_redo = self._act("Повторить", self.undo.redo, "Ctrl+Y", ic="redo")
        self.undo.canUndoChanged.connect(self.a_undo.setEnabled)
        self.undo.canRedoChanged.connect(self.a_redo.setEnabled)
        self.a_undo.setEnabled(False); self.a_redo.setEnabled(False)
        self.a_find = self._act("Найти и заменить", self.show_find, "Ctrl+F", ic="search")
        self.a_edit = self._act("Редактировать текст", lambda: self.props.focus_text(), "F2", ic="pen")
        self.a_del = self._act("Удалить элемент", self.delete_selected, "Delete", ic="trash")
        self.a_img = self._act("Вставить изображение…", self.insert_image_dialog, ic="image")
        self.a_under = self._act("Сверка с оригиналом", self.toggle_underlay, "Ctrl+U", True, ic="layers")
        self.a_bold = self._act("Полужирный", lambda c: self.apply_style({"bold": c}), "Ctrl+B", True)
        self.a_ital = self._act("Курсив", lambda c: self.apply_style({"italic": c}), "Ctrl+I", True)
        self.a_left = self._act("По левому краю", lambda: self.apply_align("left"), "Ctrl+L", ic="align-left")
        self.a_center = self._act("По центру", lambda: self.apply_align("center"), "Ctrl+E", ic="align-center")
        self.a_right = self._act("По правому краю", lambda: self.apply_align("right"), "Ctrl+R", ic="align-right")
        self.a_zin = self._act("Увеличить", lambda: self.view.set_zoom(self.view.zoom * 1.25), "Ctrl+=", ic="zoom-in")
        self.a_zout = self._act("Уменьшить", lambda: self.view.set_zoom(self.view.zoom / 1.25), "Ctrl+-", ic="zoom-out")
        self.a_z100 = self._act("Натуральный размер", lambda: self.view.set_zoom(1.0), "Ctrl+0")
        self.a_zfit = self._act("По ширине", lambda: self.view.fit_width(), "Ctrl+1", ic="fit")
        self.a_flow = self._act("Сдвигать нижние блоки при росте текста", lambda: None, checkable=True)
        self.a_stamp_body = self._act("Рамку и штамп — в тело документа (иначе колонтитул)", lambda: None, checkable=True)
        self.a_word = self._act("Проверять также в MS Word (если установлен)", lambda: None, checkable=True)
        self.a_theme = self._act("Тёмная тема", self.toggle_theme, "Ctrl+Shift+L", True, ic="moon")
        self.a_quit = self._act("Выход", self.close, "Ctrl+Q")
        self.a_about = self._act("О программе", self.show_about, ic="info")
        self.a_check_update = self._act("Проверить обновления", lambda: self.check_updates(manual=True), ic="sparkles")
        self.a_auto_update = self._act("Проверять обновления при запуске", self._toggle_auto_update, checkable=True)
        self.a_auto_update.setChecked(self.settings.value("auto_update", "true") == "true")
        self.a_theme.setChecked(self.settings.value("theme", "light") == "dark")
        self.a_find_close = self._act("", lambda: self.findbar.close_bar(), "Esc")

    def _iconize(self):
        for a in self.findChildren(QAction):
            ic = a.data()
            if isinstance(ic, str):
                a.setIcon(icon(ic, size=18))

    # ================================================================== интерфейс
    def _build_ui(self):
        self._iconize()
        root = QWidget(); root.setObjectName("root")
        rv = QVBoxLayout(root); rv.setContentsMargins(0, 0, 0, 0); rv.setSpacing(0)
        rv.addWidget(self._topbar())
        self.banner = UpdateBanner()
        self.banner.install.connect(self.install_update)
        self.banner.later.connect(self.banner.hide)
        self.banner.skip.connect(self._skip_update)
        self.banner.notes.connect(self._open_update_page)
        rv.addWidget(self.banner)
        rv.addWidget(self._formatbar())

        self.view = PageView()
        self.view.zoomed.connect(lambda z: self.zoom.set_zoom(z))
        self.view.viewport().installEventFilter(self)
        self.host = CanvasHost(self.view)
        self.zoom = ZoomPill(self.host)
        self.zoom.zoom_in.connect(self.a_zin.trigger); self.zoom.zoom_out.connect(self.a_zout.trigger)
        self.zoom.fit.connect(self.a_zfit.trigger); self.zoom.actual.connect(self.a_z100.trigger)
        self.toast = Toast(self.host)
        self.findbar = FindBar(self.host)
        self.find_dlg = self.findbar
        self.findbar.find_next.connect(self.find_next)
        self.findbar.replace_one.connect(self.replace_one)
        self.findbar.replace_all.connect(self.replace_all)
        self.problems = ProblemsPopover(self.host)
        self.problems.list.page_chosen.connect(self.show_page)
        self.issues = self.problems.list
        self.host.floaters = [
            lambda: (self.zoom.adjustSize(), self.zoom.move(self.host.width() - self.zoom.width() - 22,
                                                            self.host.height() - self.zoom.height() - 20)),
            self.toast.reposition, self.findbar.reposition, self.problems.reposition]

        recent = [p for p in (self.settings.value("recent", []) or []) if Path(p).exists()]
        samples = [(str(SAMPLES_DIR / f), t, ic) for f, t, ic in SAMPLES if (SAMPLES_DIR / f).exists()]
        self.welcome = WelcomeView(samples, recent)
        self.welcome.open_clicked.connect(self.open_dialog)
        self.welcome.file_chosen.connect(self.open_path)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.welcome)
        self.stack.addWidget(self.host)

        # левая колонка
        side = QWidget(); side.setObjectName("sidebar")
        sv = QVBoxLayout(side); sv.setContentsMargins(10, 12, 6, 8); sv.setSpacing(8)
        sh = QHBoxLayout(); sh.setContentsMargins(6, 0, 4, 0)
        sh.addWidget(label("СТРАНИЦЫ", "section")); sh.addStretch()
        self.page_count = chip("0", "neutral"); sh.addWidget(self.page_count)
        sv.addLayout(sh)
        self.thumbs = ThumbnailPanel()
        self.thumbs.page_chosen.connect(self.show_page)
        sv.addWidget(self.thumbs)
        side.setMinimumWidth(170); side.setMaximumWidth(260)

        # правая колонка
        self.props = PropertiesPanel()
        for sig, slot in ((self.props.text_applied, self.apply_text), (self.props.style_changed, self.apply_style),
                          (self.props.align_changed, self.apply_align), (self.props.position_changed, self.apply_position),
                          (self.props.lock_changed, self.apply_lock), (self.props.number_format_changed, self.apply_numfmt),
                          (self.props.borders_changed, self.apply_borders)):
            sig.connect(slot)
        insp = QScrollArea(); insp.setObjectName("inspectorScroll"); insp.setWidgetResizable(True)
        insp.setWidget(self.props); insp.setMinimumWidth(320); insp.setMaximumWidth(420)
        insp.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(1)
        split.addWidget(side); split.addWidget(self.stack); split.addWidget(insp)
        split.setStretchFactor(1, 1)
        split.setSizes([190, 1000, 340])
        rv.addWidget(split, 1)
        rv.addWidget(self._bottombar())

        self.busy = BusyOverlay(root)
        old = self.centralWidget()
        self.setCentralWidget(root)
        if old:
            old.deleteLater()
        self._enable(self.an is not None)
        self.stack.setCurrentIndex(1 if self.an else 0)
        if getattr(self, "pending_update", None):
            self._show_banner(self.pending_update)

    def _topbar(self) -> QWidget:
        bar = QWidget(); bar.setObjectName("topbar"); bar.setFixedHeight(56)
        bar.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(bar); h.setContentsMargins(12, 6, 14, 6); h.setSpacing(6)
        menu_btn = tbtn("logo", "Меню", size=26)
        menu_btn.setIcon(icon("logo", T["accent"], 26))
        menu_btn.setPopupMode(QToolButton.InstantPopup)
        menu_btn.setMenu(self._main_menu())
        h.addWidget(menu_btn)
        tv = QVBoxLayout(); tv.setSpacing(0)
        self.doc_title = QLabel("Конвертер-редактор"); self.doc_title.setObjectName("docTitle")
        self.doc_status = QLabel("Откройте документ"); self.doc_status.setObjectName("docStatus")
        tv.addWidget(self.doc_title); tv.addWidget(self.doc_status)
        h.addLayout(tv)
        h.addSpacing(14)
        h.addWidget(vsep(26))
        open_b = tbtn("open", "Открыть (Ctrl+O)", "Открыть", slot=self.a_open.trigger)
        h.addWidget(open_b)
        h.addWidget(vsep(26))
        for a, tip in ((self.a_undo, "Отменить (Ctrl+Z)"), (self.a_redo, "Повторить (Ctrl+Y)")):
            b = tbtn(a.data(), tip, size=18); b.setDefaultAction(a); b.setToolTip(tip)
            b.setToolButtonStyle(Qt.ToolButtonIconOnly)
            h.addWidget(b)
        h.addStretch()
        self.theme_btn = tbtn("sun" if T.name == "dark" else "moon",
                              "Светлая тема" if T.name == "dark" else "Тёмная тема (Ctrl+Shift+L)",
                              slot=self.a_theme.trigger)
        h.addWidget(self.theme_btn)
        h.addSpacing(4)
        self.check_btn = QPushButton("  Проверить")
        self.check_btn.setIcon(icon("shield", size=18))
        self.check_btn.setToolTip("Проверка качества: экспорт, обратная отрисовка и наложение на оригинал (F9)")
        self.check_btn.setCursor(Qt.PointingHandCursor)
        self.check_btn.clicked.connect(self.a_check.trigger)
        h.addWidget(self.check_btn)
        self.export_btn = QPushButton("  Экспорт  ")
        self.export_btn.setProperty("kind", "primary")
        self.export_btn.setIcon(icon("download", "#FFFFFF", 18))
        self.export_btn.setCursor(Qt.PointingHandCursor)
        m = QMenu(self.export_btn)
        m.addActions([self.a_docx, self.a_xlsx, self.a_pdf])
        self.export_btn.setMenu(m)
        h.addWidget(self.export_btn)
        return bar

    def _main_menu(self) -> QMenu:
        m = QMenu(self)
        m.addActions([self.a_open, self.a_save])
        ex = m.addMenu(icon("download", size=18), "Экспорт")
        ex.addActions([self.a_docx, self.a_xlsx, self.a_pdf])
        m.addAction(self.a_check)
        m.addSeparator()
        m.addActions([self.a_undo, self.a_redo, self.a_edit, self.a_find, self.a_img, self.a_del])
        m.addSeparator()
        v = m.addMenu("Вид")
        v.addActions([self.a_under, self.a_zin, self.a_zout, self.a_z100, self.a_zfit])
        v.addSeparator(); v.addAction(self.a_theme)
        o = m.addMenu(icon("settings", size=18), "Параметры")
        o.addActions([self.a_flow, self.a_stamp_body, self.a_word, self.a_auto_update])
        m.addSeparator()
        m.addAction(self.a_check_update)
        m.addAction(self.a_about)
        m.addAction(self.a_quit)
        return m

    def show_about(self):
        from docconv import __version__
        from docconv.paths import app_dir, soffice_exe, tesseract_exe
        src = app_dir() / "source"
        QMessageBox.about(self, "О программе",
            f"<h3>Конвертер-редактор документов {__version__}</h3>"
            "<p>PDF → Word и Excel с сохранением верстки: рамки и штампы, таблицы, печати, сканы с OCR.</p>"
            "<p>Свободная программа под лицензией <b>GNU AGPL 3.0</b>: её можно бесплатно использовать, "
            "изменять и передавать другим вместе с исходным кодом.<br>"
            f"Исходный код и тексты лицензий: <a href='{src.as_uri()}'>{src}</a></p>"
            "<p>Компоненты: PyMuPDF (AGPL), Qt/PySide6 (LGPL), Tesseract OCR (Apache 2.0), "
            "LibreOffice (MPL 2.0), fontTools, openpyxl, python-docx, Pillow, NumPy (MIT/BSD).</p>"
            f"<p style='color:gray'>OCR: {tesseract_exe() or 'не найден'}<br>LibreOffice: {soffice_exe() or 'не найден'}</p>")

    def _formatbar(self) -> QWidget:
        bar = QWidget(); bar.setObjectName("formatbar"); bar.setFixedHeight(48)
        bar.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(bar); h.setContentsMargins(12, 6, 12, 6); h.setSpacing(4)
        self.tb_font = QFontComboBox(); self.tb_font.setFixedWidth(210); self.tb_font.setToolTip("Гарнитура")
        self.tb_font.activated.connect(lambda _i: self.apply_style({"family": self.tb_font.currentFont().family()}))
        self.tb_size = QDoubleSpinBox(); self.tb_size.setRange(2, 200); self.tb_size.setDecimals(1)
        self.tb_size.setValue(10); self.tb_size.setKeyboardTracking(False); self.tb_size.setFixedWidth(62)
        self.tb_size.setAlignment(Qt.AlignCenter); self.tb_size.setToolTip("Кегль, пт")
        self.tb_size.editingFinished.connect(lambda: self.apply_style({"size": self.tb_size.value()}))
        h.addWidget(self.tb_font)
        h.addWidget(tbtn("minus", "Уменьшить кегль", size=14, slot=lambda: self._bump(-0.5)))
        h.addWidget(self.tb_size)
        h.addWidget(tbtn("plus", "Увеличить кегль", size=14, slot=lambda: self._bump(0.5)))
        h.addWidget(vsep())
        self.b_bold = tbtn(None, "Полужирный (Ctrl+B)", "Ж", checkable=True); self.b_bold.setObjectName("fmtB")
        self.b_ital = tbtn(None, "Курсив (Ctrl+I)", "К", checkable=True); self.b_ital.setObjectName("fmtI")
        self.b_bold.clicked.connect(lambda c: self.apply_style({"bold": c}))
        self.b_ital.clicked.connect(lambda c: self.apply_style({"italic": c}))
        self.b_color = tbtn("palette", "Цвет текста", size=18, slot=self._pick_color)
        h.addWidget(self.b_bold); h.addWidget(self.b_ital); h.addWidget(self.b_color)
        h.addWidget(vsep())
        self.tb_align = Segmented([("left", "align-left", "По левому краю (Ctrl+L)"),
                                   ("center", "align-center", "По центру (Ctrl+E)"),
                                   ("right", "align-right", "По правому краю (Ctrl+R)")], 17)
        self.tb_align.changed.connect(self.apply_align)
        h.addWidget(self.tb_align)
        h.addWidget(vsep())
        self.b_borders = tbtn("borders", "Границы ячейки", size=18)
        self.b_borders.setPopupMode(QToolButton.InstantPopup)
        bm = QMenu(self.b_borders)
        for ic, text, sides, w in (("b-all", "Все границы", ["top", "bottom", "left", "right"], 0.25),
                                   ("b-all", "Все границы, основная линия", ["top", "bottom", "left", "right"], 0.7),
                                   ("b-top", "Верхняя", ["top"], 0.25), ("b-bottom", "Нижняя", ["bottom"], 0.25),
                                   ("b-left", "Левая", ["left"], 0.25), ("b-right", "Правая", ["right"], 0.25),
                                   ("b-none", "Без границ", ["top", "bottom", "left", "right"], 0.0)):
            bm.addAction(icon(ic, size=18), text, lambda s=sides, ww=w: self.apply_borders(s, ww))
        self.b_borders.setMenu(bm)
        h.addWidget(self.b_borders)
        for a, tip in ((self.a_img, "Вставить изображение"), (self.a_find, "Найти и заменить (Ctrl+F)"),
                       (self.a_del, "Удалить элемент (Delete)")):
            b = tbtn(a.data(), tip, size=18); b.setDefaultAction(a); b.setToolTip(tip)
            b.setToolButtonStyle(Qt.ToolButtonIconOnly)
            h.addWidget(b)
        h.addStretch()
        self.b_under = tbtn("layers", "Полупрозрачный исходный лист под редактируемым (Ctrl+U)", "Сверка с оригиналом")
        self.b_under.setDefaultAction(self.a_under)
        self.b_under.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        h.addWidget(self.b_under)
        self.fmt_widgets = [self.tb_font, self.tb_size, self.b_bold, self.b_ital, self.b_color, self.tb_align, self.b_borders]
        return bar

    def _bottombar(self) -> QWidget:
        bar = QWidget(); bar.setObjectName("bottombar"); bar.setFixedHeight(32)
        bar.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(bar); h.setContentsMargins(8, 2, 14, 2); h.setSpacing(10)
        self.problems_btn = tbtn("check-circle", "Отчёт о проблемах", "Нет замечаний", size=16)
        self.problems_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.problems_btn.clicked.connect(self.toggle_problems)
        h.addWidget(self.problems_btn)
        self.msg = label("", "muted")
        h.addWidget(self.msg, 1)
        self.pos_lbl = label("", "muted")
        self.page_lbl = label("", "muted")
        h.addWidget(self.pos_lbl); h.addWidget(vsep(14)); h.addWidget(self.page_lbl)
        return bar

    def _enable(self, on: bool):
        for a in (self.a_save, self.a_docx, self.a_xlsx, self.a_pdf, self.a_check, self.a_find, self.a_img,
                  self.a_del, self.a_under, self.a_bold, self.a_ital, self.a_edit):
            a.setEnabled(on)
        for w in (self.check_btn, self.export_btn):
            w.setEnabled(on)
        for w in self.fmt_widgets:
            w.setEnabled(False)

    def _title(self, *_):
        name = Path(self.source).name if self.source else ""
        dirty = not self.undo.isClean()
        self.setWindowTitle(f"{name + (' •' if dirty else '') + ' — ' if name else ''}Конвертер-редактор документов")
        if hasattr(self, "doc_title"):
            self.doc_title.setText(name or "Конвертер-редактор")
            if not name:
                self.doc_status.setText("Откройте документ")
            else:
                n = len(self.an.layouts) if self.an else 0
                self.doc_status.setText(("Есть несохранённые изменения" if dirty else "Изменений нет")
                                        + f" · {n} стр.")

    def notify(self, msg: str, kind: str = "info"):
        self.toast.show_msg(msg, kind)
        self.msg.setText(msg)

    # ================================================================== тема
    def toggle_theme(self, dark: bool):
        self.settings.setValue("theme", "dark" if dark else "light")
        theme.apply(QApplication.instance(), "dark" if dark else "light")
        center = None
        if self.an and self.view.scene():
            center = self.view.mapToScene(self.view.viewport().rect().center())
        zoom = self.view.zoom
        self.scenes.clear()
        self._build_ui()
        if self.an:
            self.thumbs.set_pages([self.render_thumb(i) for i in range(len(self.an.layouts))])
            self.page_count.setText(str(len(self.an.layouts)))
            self._set_issues()
            p, self.page = self.page, -1
            self.show_page(p)
            self.view.set_zoom(zoom)
            if center:
                self.view.centerOn(center)
        self._title()

    # ================================================================== открытие
    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Открыть документ", self.settings.value("dir", ""),
                                              "Документы (*.pdf *.docx *.xlsx);;PDF (*.pdf);;Word (*.docx);;Excel (*.xlsx)")
        if path:
            self.settings.setValue("dir", str(Path(path).parent))
            self.open_path(path)

    def open_path(self, path: str):
        if not self._confirm_discard():
            return
        self._run("Открываем документ", f"{Path(path).name}: анализ геометрии, шрифтов и таблиц; для сканов — OCR.",
                  open_any, (path,), self._opened)

    def load_analysis(self, an: Analysis, source: str):
        self._opened((an, source))

    def _opened(self, res):
        an, source = res
        self.an, self.source = an, source
        self.ctx = ed.FontCtx(an.fonts)
        self.scenes.clear(); self.underlays.clear(); self.pix_cache.clear()
        self.undo.clear()
        full = str(Path(source).resolve())
        rec = [full] + [p for p in (self.settings.value("recent", []) or []) if str(Path(p).resolve()) != full]
        self.settings.setValue("recent", rec[:8])
        doc = pymupdf.open(an.pdf_path)
        for i in range(doc.page_count):
            pix = doc[i].get_pixmap(dpi=110)
            self.underlays[i] = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        self._pdf = doc
        self.stack.setCurrentIndex(1)
        self.thumbs.set_pages([self.render_thumb(i) for i in range(len(an.layouts))])
        self.page_count.setText(str(len(an.layouts)))
        self._set_issues()
        self._enable(True)
        self.page = -1
        self.show_page(0)
        self.view.fit_width()
        self._title()
        n_warn = sum(1 for i in an.model.issues if i.level != "info")
        self.notify(f"Документ открыт: страниц {len(an.layouts)}"
                    + (f", замечаний {n_warn} — см. внизу слева." if n_warn else ", замечаний нет."),
                    "warn" if n_warn else "ok")

    def _set_issues(self):
        issues = self.an.model.issues
        self.problems.list.set_issues(issues)
        n_err = sum(1 for i in issues if i.level == "error")
        n_warn = sum(1 for i in issues if i.level == "warning")
        n = n_err + n_warn
        if n:
            self.problems_btn.setText(f"{n} {'замечание' if n == 1 else 'замечания' if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 'замечаний'}")
            self.problems_btn.setIcon(icon("alert", T["danger" if n_err else "warn"], 16))
        else:
            self.problems_btn.setText(f"Замечаний нет · сведений: {len(issues)}" if issues else "Замечаний нет")
            self.problems_btn.setIcon(icon("check-circle", T["ok"], 16))

    def toggle_problems(self):
        if self.problems.isVisible():
            self.problems.hide()
        else:
            self.problems.reposition(); self.problems.show(); self.problems.raise_()

    # ================================================================== перетаскивание файлов
    def dragEnterEvent(self, e):
        urls = e.mimeData().urls()
        if urls and Path(urls[0].toLocalFile()).suffix.lower() in (".pdf", ".docx", ".xlsx"):
            e.acceptProposedAction()
            self.welcome.zone.set_hot(True)

    def dragLeaveEvent(self, e):
        self.welcome.zone.set_hot(False)

    def dropEvent(self, e):
        self.welcome.zone.set_hot(False)
        path = e.mimeData().urls()[0].toLocalFile()
        self.open_path(path)

    # ================================================================== страницы и сцены
    def pixmap_for(self, im) -> Optional[QPixmap]:
        k = id(im.png) if im.png is not None else ("x", im.item.xref)
        if k not in self.pix_cache:
            try:
                data, _ = image_bytes(self._pdf, im)
            except Exception:
                return None
            pm = QPixmap(); pm.loadFromData(data)
            self.pix_cache[k] = pm
        return self.pix_cache[k]

    def scene_for(self, i: int) -> PageScene:
        if i not in self.scenes:
            sc = PageScene(self.an.layouts[i], self.ctx, self.pixmap_for, self.underlays.get(i))
            sc.bus.selected.connect(self.on_selected)
            sc.bus.moved.connect(self.on_moved)
            sc.bus.edit_requested.connect(lambda s: (self.on_selected(s), self.props.focus_text()))
            sc.show_underlay(self.a_under.isChecked())
            self.scenes[i] = sc
        return self.scenes[i]

    def show_page(self, i: int):
        if not self.an or not (0 <= i < len(self.an.layouts)):
            return
        if i != self.page:
            self.page = i
            self.view.setScene(self.scene_for(i))
            self.thumbs.blockSignals(True); self.thumbs.setCurrentRow(i); self.thumbs.blockSignals(False)
            self.page_lbl.setText(f"Страница {i + 1} из {len(self.an.layouts)}")
            self.on_selected(Sel("none"))

    def render_thumb(self, i: int) -> QImage:
        sc = self.scene_for(i)
        lay = self.an.layouts[i]
        W, H = lay.page.width_mm, lay.page.height_mm
        ratio = QApplication.instance().devicePixelRatio()
        h = 170
        w = max(1, int(h * W / H))
        img = QImage(int(w * ratio), int(h * ratio), QImage.Format_ARGB32)
        img.setDevicePixelRatio(ratio)
        img.fill(QColor("white"))
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.TextAntialiasing)
        sel = sc.selectedItems()
        sc.blockSignals(True)          # временное снятие выделения не должно сбрасывать выбор в редакторе
        for it in sel:
            it.setSelected(False)
        sc.render(p, QRectF(0, 0, w, h), QRectF(0, 0, W, H))
        for it in sel:
            it.setSelected(True)
        sc.blockSignals(False)
        p.end()
        return img

    def restore_page(self, i: int, state: PageLayout, sel: Sel):
        self.an.layouts[i] = copy.deepcopy(state)
        self._rebuild(i, sel)

    def _rebuild(self, i: int, sel: Sel):
        old = self.scenes.pop(i, None)
        if i == self.page:
            center = self.view.mapToScene(self.view.viewport().rect().center())
            self.view.setScene(self.scene_for(i))
            self.view.centerOn(center)
            self.scenes[i].select(sel) if sel.kind != "none" else self.on_selected(Sel("none"))
        if old:
            # старая сцена при удалении сообщает «выделение снято» — не даём сбросить выделение в новой
            old.blockSignals(True)
            old.bus.blockSignals(True)
            old.deleteLater()
        self.thumbs.update_page(i, self.render_thumb(i))

    # ================================================================== правка (с отменой)
    def edit(self, text: str, fn: Callable[[PageLayout], Optional[str]], sel: Optional[Sel] = None, page=None):
        if not self.an:
            return
        p = self.page if page is None else page
        lay = self.an.layouts[p]
        before = copy.deepcopy(lay)
        msg = fn(lay)
        after = copy.deepcopy(lay)
        s = sel or self.sel
        self.undo.push(SnapCmd(self, p, before, after, text, s))
        self._rebuild(p, s)
        if msg:       # «!» в начале — предупреждение
            self.notify(msg[1:], "warn") if msg.startswith("!") else self.notify(msg, "ok")

    def select(self, sel: Sel):
        self.scene_for(self.page).select(sel)
        kind, obj, cell = self.target()
        box = cell.box if cell is not None else (obj.item.bbox if kind == "image" else obj.box) if obj else None
        if box:
            self.view.ensureVisible(QRectF(box[0], box[1], box[2] - box[0], box[3] - box[1]), 40, 40)

    def target(self):
        lay = self.an.layouts[self.page] if self.an else None
        s = self.sel
        if not lay or s.kind == "none":
            return None, None, None
        if s.kind == "block" and s.index < len(lay.blocks):
            return "block", lay.blocks[s.index], None
        if s.kind == "table" and s.index < len(lay.tables):
            t = lay.tables[s.index]
            return "table", t, (t.cells[s.cell] if 0 <= s.cell < len(t.cells) else None)
        if s.kind == "image" and s.index < len(lay.images):
            return "image", lay.images[s.index], None
        if s.kind == "frame":
            return "frame", lay.frame, None
        return None, None, None

    def apply_text(self, text: str):
        kind, obj, cell = self.target()
        if kind == "block":
            if obj.locked:
                return self._locked_msg()
            idx = self.sel.index

            def fn(lay):
                b = lay.blocks[idx]
                bottom = b.box[3]
                dy = ed.set_block_text(b, text, self.ctx)
                if self.a_flow.isChecked() and dy > 0.01:
                    n = ed.shift_below(lay, bottom + 0.01, dy, exclude=b)
                    return f"Текст изменён. Режим потока: сдвинуто элементов ниже — {n}."
                return "Текст изменён. Соседние блоки, рамка и печати остались на местах."
            self.edit("Правка текста", fn)
        elif kind == "table" and cell is not None:
            if obj.locked:
                return self._locked_msg()
            ti, ci = self.sel.index, self.sel.cell

            def fn(lay):
                c = lay.tables[ti].cells[ci]
                span = (c.lines[0].items[0].span if c.lines else
                        next((l.items[0].span for x in lay.tables[ti].cells for l in x.lines), None))
                if span is None:
                    return "!В таблице нет образца шрифта — введите текст в ячейку с текстом."
                over = ed.set_cell_text(c, text, self.ctx, span)
                return ("!Текст не помещается в ячейку: высота строк таблицы не пересчитывается. "
                        "Уменьшите кегль или сократите текст." if over else "Текст ячейки изменён.")
            self.edit("Правка ячейки", fn)

    def apply_style(self, kw: dict):
        kind, obj, cell = self.target()
        if kind not in ("block", "table"):
            return
        if obj.locked:
            return self._locked_msg()
        s = self.sel

        def fn(lay):
            if s.kind == "block":
                b = lay.blocks[s.index]
                b.lines = ed.apply_style(b.lines, self.ctx, **kw)
            else:
                t = lay.tables[s.index]
                for c in ([t.cells[s.cell]] if s.cell >= 0 else t.cells):
                    if c.lines:
                        c.lines = ed.apply_style(c.lines, self.ctx, **kw)
        self.edit("Оформление текста", fn)

    def _bump(self, d: float):
        self.tb_size.setValue(self.tb_size.value() + d)
        self.apply_style({"size": self.tb_size.value()})

    def _pick_color(self):
        c = QColorDialog.getColor(QColor(0, 0, 0), self, "Цвет текста")
        if c.isValid():
            self.apply_style({"color": c.name()})

    def apply_align(self, align: str):
        kind, obj, cell = self.target()
        s = self.sel
        if kind in ("block", "table") and obj.locked:
            return self._locked_msg()
        if kind == "block":
            self.edit("Выравнивание", lambda lay: ed.align_block(lay.blocks[s.index], align, self.ctx))
        elif kind == "table":
            def fn(lay):
                t = lay.tables[s.index]
                for c in ([t.cells[s.cell]] if s.cell >= 0 else t.cells):
                    ed.align_cell(c, align, self.ctx)
            self.edit("Выравнивание в ячейке", fn)

    def _move(self, sel: Sel, dx: float, dy: float, text="Перемещение"):
        def fn(lay):
            if sel.kind == "block":
                ed.move_block(lay.blocks[sel.index], dx, dy)
            elif sel.kind == "table":
                ed.move_table(lay.tables[sel.index], dx, dy)
            elif sel.kind == "image":
                ed.move_image(lay.images[sel.index], dx, dy)
        self.edit(text, fn, sel)

    def on_moved(self, sel: Sel, dx: float, dy: float):
        self._move(sel, dx, dy)

    def apply_position(self, x: float, y: float):
        kind, obj, _ = self.target()
        if kind in ("block", "table", "image") and not obj.locked:
            box = obj.item.bbox if kind == "image" else obj.box
            self._move(Sel(self.sel.kind, self.sel.index, self.sel.cell), x - box[0], y - box[1])

    def apply_lock(self, on: bool):
        kind, obj, _ = self.target()
        s = self.sel
        if kind in ("block", "table", "image"):
            attr = {"block": "blocks", "table": "tables", "image": "images"}[kind]
            self.edit("Закрепление" if on else "Открепление", lambda lay: setattr(getattr(lay, attr)[s.index], "locked", on))
            self.notify("Элемент закреплён на листе." if on else "Элемент откреплён: его можно двигать и править.")

    def apply_numfmt(self, code: str):
        kind, obj, cell = self.target()
        if cell is None:
            return
        s = self.sel
        self.edit("Формат числа", lambda lay: setattr(lay.tables[s.index].cells[s.cell], "number_format", code or None))

    def apply_borders(self, sides: list, width: float):
        kind, obj, cell = self.target()
        if cell is None:
            self.notify("Выберите ячейку таблицы, чтобы изменить границы.", "warn")
            return
        if obj.locked:
            return self._locked_msg()
        s = self.sel
        self.edit("Границы ячейки", lambda lay: ed.set_cell_borders(lay.tables[s.index], lay.tables[s.index].cells[s.cell],
                                                                     sides, width or None))

    def delete_selected(self):
        kind, obj, _ = self.target()
        if kind not in ("block", "table", "image"):
            return
        if obj.locked:
            return self._locked_msg()
        s = self.sel
        attr = {"block": "blocks", "table": "tables", "image": "images"}[kind]
        self.edit("Удаление", lambda lay: getattr(lay, attr).pop(s.index), Sel("none"))
        self.notify("Элемент удалён. Ctrl+Z — вернуть.")

    def insert_image_dialog(self):
        if not self.an:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Вставить изображение", self.settings.value("dir", ""),
                                              "Изображения (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff)")
        if not path:
            return
        from PIL import Image
        img = Image.open(path).convert("RGBA")
        buf = io.BytesIO(); img.save(buf, "PNG")
        c = self.view.mapToScene(self.view.viewport().rect().center())
        w = 40.0
        h = w * img.height / img.width
        box = (c.x() - w / 2, c.y() - h / 2, c.x() + w / 2, c.y() + h / 2)
        n = len(self.an.layouts[self.page].images)
        self.edit("Вставка изображения", lambda lay: ed.insert_image(lay, buf.getvalue(), box), Sel("image", n))
        self.notify("Изображение вставлено поверх текста. Перетащите его на место.")

    def _locked_msg(self):
        self.notify("Элемент закреплён на листе. Снимите «Закрепить на листе» в панели справа.", "warn")

    def toggle_underlay(self, on: bool):
        for sc in self.scenes.values():
            sc.show_underlay(on)

    # ================================================================== выделение → свойства
    def on_selected(self, sel: Sel):
        self.sel = sel
        if not self.an:
            return
        kind, obj, cell = self.target()
        info = None
        chips = []
        if kind == "block":
            sp = obj.lines[0].items[0].span
            conf = min((it.span.conf for l in obj.lines for it in l.items), default=-1)
            if obj.locked:
                chips.append(("Закреплён", "warn"))
            if 0 <= conf < 70:
                chips.append(("OCR: проверьте", "warn"))
            info = {"kind": "block", "title": "Текстовый блок", "subtitle": f"Строк: {len(obj.lines)}",
                    "box": obj.box, "locked": obj.locked, "text": ed.block_text(obj), "style": self._style_of(sp),
                    "align": "left", "conf": conf, "chips": chips}
        elif kind == "table":
            stamp = obj.kind == "stamp"
            title = ("Штамп (основная надпись)" if stamp else "Таблица") + f" {obj.n_rows}×{obj.n_cols}"
            if stamp:
                chips.append(("ГОСТ 2.104", "accent"))
            if obj.locked:
                chips.append(("Закреплён", "warn"))
            info = {"kind": "stamp" if stamp else "table", "title": title, "box": obj.box, "locked": obj.locked,
                    "subtitle": "Щёлкните по ячейке, чтобы править её текст", "chips": chips}
            if cell:
                info["kind"] = "cell"
                info["title"] = title + f" · ячейка: строка {cell.r + 1}, столбец {cell.c + 1}"
                info["subtitle"] = (f"Объединена {cell.rs}×{cell.cs}" if cell.rs > 1 or cell.cs > 1 else "")
                info["text"] = cell.text
                sp = cell.lines[0].items[0].span if cell.lines else None
                if sp:
                    info["style"] = self._style_of(sp)
                info["align"] = ed.cell_align(cell)
                p = parse_cell_text(cell.text) if len(cell.lines) <= 1 else None
                det = ("Многострочный текст" if p is None else
                       {"number": "Число", "percent": "Процент", "date": "Дата", "text": "Текст"}[p.kind]
                       + (f"  ·  {p.value:%d.%m.%Y}" if p.kind == "date" else
                          f"  ·  {p.value}" if p.kind != "text" and p.value is not None else "")
                       + (f"  ·  формат {p.number_format}" if p.kind != "text" else ""))
                info["cell"] = {"detected": det, "number_format": cell.number_format}
        elif kind == "image":
            if obj.locked:
                chips.append(("Закреплено", "warn"))
            if obj.item.has_alpha:
                chips.append(("Прозрачный фон", "ok"))
            info = {"kind": obj.kind if obj.kind in ("seal", "signature") else "image",
                    "title": KIND_RU.get(obj.kind, obj.kind), "subtitle": f"{obj.item.width_px}×{obj.item.height_px} px",
                    "box": obj.item.bbox, "locked": obj.locked, "chips": chips}
        elif kind == "frame":
            info = {"kind": "frame", "title": "Рамка листа", "subtitle": "Фиксированный слой. В DOCX — колонтитул.",
                    "box": obj.box, "locked": True, "lockable": False, "movable": False,
                    "chips": [("Закреплена", "warn")]}
        self.props.show_info(info)
        self._sync_formatbar(info)

    def _sync_formatbar(self, info):
        st = info.get("style") if info else None
        editable = bool(st) and not info.get("locked")
        for w in (self.tb_font, self.tb_size, self.b_bold, self.b_ital, self.b_color):
            w.setEnabled(editable)
        self.tb_align.setEnabled(bool(info and info.get("align") and not info.get("locked")))
        self.tb_align.set_value(info.get("align") if info else None)
        self.b_borders.setEnabled(bool(info and info.get("cell") and not info.get("locked")))
        if st:
            self.tb_font.blockSignals(True); self.tb_font.setCurrentFont(QFont(st["family"])); self.tb_font.blockSignals(False)
            self.tb_size.blockSignals(True); self.tb_size.setValue(st["size"]); self.tb_size.blockSignals(False)
            for b, v in ((self.b_bold, st["bold"]), (self.b_ital, st["italic"])):
                b.blockSignals(True); b.setChecked(v); b.blockSignals(False)

    def _style_of(self, sp) -> dict:
        return {"family": self.ctx.family(sp), "size": sp.size_pt, "bold": sp.bold, "italic": sp.italic,
                "color": sp.color or "#000000"}

    # ================================================================== поиск
    def show_find(self):
        if self.an:
            self.findbar.open_bar()

    def find_next(self, q: str, case: bool):
        hits = ed.find(self.an.layouts, q, case)
        if not hits:
            self.findbar.status.setText("Ничего не найдено")
            return
        key = [(h.page, h.kind, h.index, h.cell) for h in hits]
        if [(h.page, h.kind, h.index, h.cell) for h in self.hits] != key:
            self.hits, self.hit_pos = hits, -1
        self.hit_pos = (self.hit_pos + 1) % len(hits)
        h = hits[self.hit_pos]
        self.show_page(h.page)
        self.select(Sel("block", h.index) if h.kind == "block" else Sel("table", h.index, h.cell))
        self.findbar.status.setText(f"{self.hit_pos + 1} из {len(hits)}  ·  страница {h.page + 1}")

    def replace_one(self, a: str, b: str, case: bool):
        kind, obj, cell = self.target()
        cur = ed.block_text(obj) if kind == "block" else (cell.text if cell else "")
        if a and (a in cur if case else a.lower() in cur.lower()):
            self.apply_text(ed._replace(cur, a, b, case))
        self.find_next(a, case)

    def replace_all(self, a: str, b: str, case: bool):
        hits = ed.find(self.an.layouts, a, case)
        pages = sorted({h.page for h in hits})
        if not pages:
            self.findbar.status.setText("Ничего не найдено")
            return
        self.undo.beginMacro(f"Заменить все «{a}»")
        total = 0
        for p in pages:
            def fn(lay):
                nonlocal total
                total += ed.replace_all([lay], a, b, self.ctx, case)
            self.edit("Замена", fn, Sel("none"), page=p)
        self.undo.endMacro()
        self.findbar.status.setText(f"Заменено: {total}  ·  страниц: {len(pages)}")
        self.notify(f"Заменено вхождений: {total}. Ctrl+Z отменит все замены разом.", "ok")

    # ================================================================== сохранение и проверка
    def save_dialog(self, ext: Optional[str] = None):
        if not self.an:
            return
        stem = Path(self.source).stem
        filters = {".docx": "Word (*.docx)", ".xlsx": "Excel (*.xlsx)", ".pdf": "PDF (*.pdf)"}
        order = [ext] + [e for e in filters if e != ext] if ext else list(filters)
        start = str(Path(self.settings.value("dir", "")) / (stem + (ext or ".docx")))
        path, flt = QFileDialog.getSaveFileName(self, "Экспорт", start, ";;".join(filters[e] for e in order))
        if not path:
            return
        e = Path(path).suffix.lower()
        if e not in filters:
            e = next(k for k, v in filters.items() if v == flt)
            path += e
        self._run("Экспорт", f"Сохраняем {Path(path).name}…", self.export, (path,), self._saved)

    def docx_opts(self) -> DocxOptions:
        return DocxOptions(stamp_mode="body" if self.a_stamp_body.isChecked() else "header")

    def export(self, path: str) -> str:
        p = Path(path)
        an = self.an
        if p.suffix.lower() == ".docx":
            write_docx(an.layouts, an.fonts, an.pdf_path, p, self.docx_opts())
        elif p.suffix.lower() == ".xlsx":
            write_xlsx(an, p)
        else:
            from docconv.verify import render_to_pdf
            with tempfile.TemporaryDirectory() as tmp:
                d = write_docx(an.layouts, an.fonts, an.pdf_path, Path(tmp) / "doc.docx", self.docx_opts())
                shutil.copy2(render_to_pdf(d, Path(tmp)), p)
        return str(p)

    def _saved(self, path: str):
        self.undo.setClean()
        self.notify(f"Сохранено: {Path(path).name}", "ok")

    def quality_check(self):
        if not self.an:
            return
        self._run("Проверка качества", "Экспорт в DOCX и XLSX, обратная отрисовка в PDF и наложение на оригинал…",
                  self._check_job, (), self._checked)

    def _check_job(self):
        from docconv.verify import verify
        tmp = Path(tempfile.mkdtemp(prefix="docconv_check_"))
        d = write_docx(self.an.layouts, self.an.fonts, self.an.pdf_path, tmp / "result.docx", self.docx_opts())
        out = {"DOCX · LibreOffice": verify(self.an.pdf_path, self.an.model.pages, d, tmp)}
        if self.a_word.isChecked():
            try:
                out["DOCX · Word"] = verify(self.an.pdf_path, self.an.model.pages, d, tmp, renderer="word")
            except Exception as e:
                out["DOCX · Word"] = {"error": str(e)}
        x = write_xlsx(self.an, tmp / "result.xlsx")
        out["XLSX · LibreOffice"] = verify(self.an.pdf_path, self.an.model.pages, x, tmp)
        return out

    def _checked(self, res: dict):
        imgs = [p["overlay_png"] for v in res.values() if "pages" in v for p in v["pages"] if p["page"] == self.page]
        QualityDialog(self, res, imgs, self.page).exec()

    # ================================================================== обновления
    def _toggle_auto_update(self, on: bool):
        self.settings.setValue("auto_update", "true" if on else "false")

    def _auto_check_update(self):
        import time
        from docconv import update
        if not self.a_auto_update.isChecked() or not update.configured():
            return
        if time.time() - float(self.settings.value("update_last_check", 0) or 0) < 20 * 3600:
            return                                        # не чаще раза в сутки
        self.check_updates(manual=False)

    def check_updates(self, manual: bool = False):
        from docconv import update
        if not update.configured():
            if manual:
                self.notify("Адрес для проверки обновлений ещё не задан (docconv/update.py).", "warn")
            return
        w = Worker(update.check)
        self.workers.append(w)

        def fin():
            self.workers.remove(w)
        w.done.connect(lambda info: (fin(), self._update_checked(info, manual)))
        w.failed.connect(lambda e: (fin(), manual and self.notify(
            "Не удалось проверить обновления: нет связи с сервером.", "warn")))
        w.start()

    def _update_checked(self, info, manual: bool):
        import time
        from docconv import __version__
        self.settings.setValue("update_last_check", time.time())
        if info is None:
            if manual:
                self.notify(f"У вас последняя версия ({__version__}).", "ok")
            return
        if not manual and self.settings.value("update_skip", "") == info.version:
            return
        self.pending_update = info
        self._show_banner(info)

    def _show_banner(self, info):
        from docconv.paths import soffice_exe
        url, _ = info.download_url(soffice_exe() is not None)
        kind = "Облегчённое обновление" if "update" in url.lower() else "Полный установщик"
        self.banner.show_update(info.version, info.notes, f"{kind}. Настройки и документы сохранятся.",
                                bool(info.page))

    def _skip_update(self):
        if self.pending_update:
            self.settings.setValue("update_skip", self.pending_update.version)
        self.pending_update = None
        self.banner.hide()

    def _open_update_page(self):
        if self.pending_update and self.pending_update.page:
            QDesktopServices.openUrl(QUrl(self.pending_update.page))

    def install_update(self):
        from docconv import update
        from docconv.paths import soffice_exe, user_data
        info = self.pending_update
        if not info:
            return
        url, sha = info.download_url(soffice_exe() is not None)
        if not url:
            return self._open_update_page()
        if not self._confirm_discard():
            return
        dst = user_data() / "updates" / Path(url.split("?")[0]).name
        self._run("Обновление", f"Скачиваем версию {info.version}…", update.download, (url, dst, sha),
                  self._downloaded, with_progress=True)

    def _downloaded(self, path):
        r = QMessageBox.question(self, "Установка обновления",
                                 f"Обновление загружено. Программа закроется и запустится установщик версии "
                                 f"{self.pending_update.version}. Продолжить?")
        if r != QMessageBox.Yes:
            return
        if QProcess.startDetached(str(path), []):
            self.undo.setClean()
            QApplication.instance().quit()
        else:
            self.notify(f"Не удалось запустить установщик: {path}", "error")

    # ================================================================== служебное
    def _run(self, title: str, msg: str, fn, args, on_done, with_progress: bool = False):
        self.busy.start(title, msg)
        w = Worker(fn, *args, with_progress=with_progress)
        w.progress.connect(lambda d, t: self.busy.msg.setText(
            f"Загружено {d / 2**20:.0f} из {t / 2**20:.0f} МБ" if t else f"Загружено {d / 2**20:.0f} МБ"))
        self.workers.append(w)

        def fin():
            self.busy.stop()
            self.workers.remove(w)
        w.done.connect(lambda r: (fin(), on_done(r)))
        w.failed.connect(lambda e: (fin(), QMessageBox.critical(self, "Не получилось", e)))
        w.start()

    def _confirm_discard(self) -> bool:
        if self.an and not self.undo.isClean():
            r = QMessageBox.question(self, "Несохранённые изменения", "Отбросить несохранённые изменения?")
            return r == QMessageBox.Yes
        return True

    def closeEvent(self, e):
        e.accept() if self._confirm_discard() else e.ignore()

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.MouseMove and self.an:
            p = self.view.mapToScene(ev.position().toPoint())
            self.pos_lbl.setText(f"X {p.x():.1f}  Y {p.y():.1f} мм")
        return super().eventFilter(obj, ev)
