"""Рабочая страница: отрисовка макета в миллиметрах, выделение, перетаскивание.

Единица сцены — 1 мм. Текст рисуется посимвольно по сохранённым позициям (как в PDF),
поэтому на экране видна та же геометрия, что уйдёт в DOCX/XLSX.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal, QObject
from PySide6.QtGui import (QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsScene,
                               QGraphicsView, QStyleOptionGraphicsItem)

from PySide6.QtWidgets import QGraphicsDropShadowEffect

from docconv.editing import FontCtx

from .theme import T, icon
from docconv.layout import BlockL, ImageL, LLine, PageLayout, TableL
from docconv.model import MM_TO_PT, VectorPath

SEL = QColor(30, 120, 230)
LOCK = QColor(200, 120, 0)
LOWCONF = QColor(255, 235, 59, 140)


@dataclass(frozen=True)
class Sel:
    kind: str            # block | table | image | frame | none
    index: int = -1
    cell: int = -1


class _Fonts:
    def __init__(self):
        self.cache: dict[tuple, QFont] = {}

    def get(self, family: str, bold: bool, italic: bool, size: float) -> QFont:
        k = (family, bold, italic, round(size, 2))
        f = self.cache.get(k)
        if f is None:
            f = QFont(family)
            f.setPointSizeF(max(size, 0.5))
            f.setBold(bold)
            f.setItalic(italic)
            f.setKerning(False)
            f.setHintingPreference(QFont.PreferNoHinting)
            f.setStyleStrategy(QFont.PreferOutline)
            self.cache[k] = f
        return f


FONTS = _Fonts()


def qcolor(c: Optional[str], default=QColor(0, 0, 0)) -> QColor:
    return QColor(c) if c else default


def draw_lines(p: QPainter, lines: list[LLine], ctx: FontCtx, highlight_low=True):
    """Посимвольная отрисовка строк (x0 и базовая линия каждого символа — из модели)."""
    dpi = p.device().logicalDpiX() if p.device() else 96
    k = 25.4 / dpi       # мм на «пиксель» шрифта при данном dpi
    for ln in lines:
        if highlight_low:
            for it in ln.items:
                if 0 <= it.span.conf < 70:
                    b = it.ch.bbox
                    p.fillRect(QRectF(b[0], b[1], b[2] - b[0], b[3] - b[1]), LOWCONF)
        p.save()
        p.translate(0, ln.baseline)
        p.scale(k, k)
        cur = None
        for it in ln.items:
            sp = it.span
            if cur is not sp:
                p.setFont(FONTS.get(ctx.family(sp), sp.bold, sp.italic, sp.size_pt))
                p.setPen(qcolor(sp.color))
                cur = sp
            if not it.ch.c.isspace():
                p.drawText(QPointF(it.ch.x0 / k, 0), it.ch.c)
        p.restore()


def path_of(vp: VectorPath) -> QPainterPath:
    qp = QPainterPath()
    cur = None
    for it in vp.items:
        op, v = it[0], it[1:]
        if op == "l":
            if cur is None or abs(cur[0] - v[0]) > 1e-3 or abs(cur[1] - v[1]) > 1e-3:
                qp.moveTo(v[0], v[1])
            qp.lineTo(v[2], v[3])
            cur = (v[2], v[3])
        elif op == "c":
            if cur is None or abs(cur[0] - v[0]) > 1e-3 or abs(cur[1] - v[1]) > 1e-3:
                qp.moveTo(v[0], v[1])
            qp.cubicTo(v[2], v[3], v[4], v[5], v[6], v[7])
            cur = (v[6], v[7])
        elif op == "re":
            qp.addRect(QRectF(v[0], v[1], v[2] - v[0], v[3] - v[1]))
            cur = None
        elif op == "qu":
            qp.moveTo(v[0], v[1])
            for i in range(2, 8, 2):
                qp.lineTo(v[i], v[i + 1])
            qp.closeSubpath()
            cur = None
    if vp.closed:
        qp.closeSubpath()
    if vp.even_odd:
        qp.setFillRule(Qt.OddEvenFill)
    return qp


def pen_for(vp: VectorPath) -> QPen:
    pen = QPen(qcolor(vp.stroke), max(vp.width_mm, 0.05))
    pen.setCapStyle(Qt.FlatCap)
    pen.setJoinStyle(Qt.MiterJoin)
    if vp.dashes:
        try:
            nums = [float(v) for v in vp.dashes.split("]")[0].strip("[ ").split()]
            w_pt = max(vp.width_mm * MM_TO_PT, 0.1)
            pen.setDashPattern([max(n / w_pt, 0.1) for n in nums] * (2 if len(nums) % 2 else 1))
        except ValueError:
            pen.setStyle(Qt.DashLine)
    return pen


# =============================================================== элементы
class ElementItem(QGraphicsItem):
    def __init__(self, scene: "PageScene", sel: Sel, locked: bool):
        super().__init__()
        self.ps = scene
        self.sel = sel
        self.locked = locked
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.ItemIsMovable, not locked)
        self.setAcceptHoverEvents(True)
        self._hover = False
        self.setCursor(Qt.PointingHandCursor if locked else Qt.SizeAllCursor)

    def box(self) -> tuple:
        raise NotImplementedError

    def boundingRect(self) -> QRectF:
        x0, y0, x1, y1 = self.box()
        return QRectF(x0 - 0.8, y0 - 0.8, x1 - x0 + 1.6, y1 - y0 + 1.6)

    def hoverEnterEvent(self, e):
        self._hover = True
        self.update()

    def hoverLeaveEvent(self, e):
        self._hover = False
        self.update()

    def paint_selection(self, p: QPainter):
        x0, y0, x1, y1 = self.box()
        r = QRectF(x0 - 0.6, y0 - 0.6, x1 - x0 + 1.2, y1 - y0 + 1.2)
        px = 1.0 / max(p.worldTransform().m11(), 1e-6)       # 1 экранный пиксель в мм
        if self.isSelected():
            col = T.qc("warn") if self.locked else T.qc("accent")
            pen = QPen(col, 1.6)
            pen.setCosmetic(True)
            if self.locked:
                pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)
            if not self.locked:                               # угловые маркеры
                s = 7 * px
                p.setBrush(QColor("#FFFFFF"))
                for cx, cy in ((r.left(), r.top()), (r.right(), r.top()), (r.left(), r.bottom()), (r.right(), r.bottom())):
                    p.drawRect(QRectF(cx - s / 2, cy - s / 2, s, s))
            else:                                             # значок замка
                s = 20 * px
                b = QRectF(r.right() - s * 0.5, r.top() - s * 0.5, s, s)
                p.setPen(Qt.NoPen)
                p.setBrush(col)
                p.drawEllipse(b)
                p.drawPixmap(b.adjusted(s * 0.2, s * 0.2, -s * 0.2, -s * 0.2),
                             icon("lock", "#FFFFFF", 24).pixmap(24, 24), QRectF(0, 0, 24, 24))
        elif getattr(self, "_hover", False):
            pen = QPen(T.qc("accent", 150), 1.0)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.setBrush(T.qc("accent", 12))
            p.drawRect(r)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        d = self.pos()
        if abs(d.x()) > 0.05 or abs(d.y()) > 0.05:
            self.ps.bus.moved.emit(self.sel, d.x(), d.y())

    def mouseDoubleClickEvent(self, e):
        self.ps.bus.edit_requested.emit(self.sel)


class BlockItem(ElementItem):
    def __init__(self, scene, i: int, block: BlockL):
        super().__init__(scene, Sel("block", i), block.locked)
        self.block = block
        self.setZValue(30)

    def box(self):
        return self.block.box

    def paint(self, p: QPainter, o: QStyleOptionGraphicsItem, w=None):
        draw_lines(p, self.block.lines, self.ps.ctx)
        self.paint_selection(p)


class TableItem(ElementItem):
    def __init__(self, scene, i: int, table: TableL):
        super().__init__(scene, Sel("table", i), table.locked)
        self.table = table
        self.cell = -1
        self.setZValue(20)

    def box(self):
        return self.table.box

    def paint(self, p: QPainter, o, w=None):
        t = self.table
        for c in t.cells:
            x0, y0, x1, y1 = c.box
            for side, (a, b) in {"top": ((x0, y0), (x1, y0)), "bottom": ((x0, y1), (x1, y1)),
                                 "left": ((x0, y0), (x0, y1)), "right": ((x1, y0), (x1, y1))}.items():
                bd = c.borders.get(side)
                if bd:
                    pen = QPen(qcolor(bd[1]), bd[0])
                    pen.setCapStyle(Qt.SquareCap)
                    p.setPen(pen)
                    p.drawLine(QPointF(*a), QPointF(*b))
        for c in t.cells:
            draw_lines(p, c.lines, self.ps.ctx)
        if self.isSelected() and 0 <= self.cell < len(t.cells):
            x0, y0, x1, y1 = t.cells[self.cell].box
            p.fillRect(QRectF(x0, y0, x1 - x0, y1 - y0), T.qc("accent", 38))
            pen = QPen(T.qc("accent"), 2.0); pen.setCosmetic(True)
            p.setPen(pen); p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(x0, y0, x1 - x0, y1 - y0))
        self.paint_selection(p)

    def cell_at(self, pos: QPointF) -> int:
        for j, c in enumerate(self.table.cells):
            x0, y0, x1, y1 = c.box
            if x0 <= pos.x() <= x1 and y0 <= pos.y() <= y1:
                return j
        return -1

    def mousePressEvent(self, e):
        self.cell = self.cell_at(e.pos())
        self.sel = Sel("table", self.sel.index, self.cell)
        super().mousePressEvent(e)
        self.ps.bus.selected.emit(self.sel)
        self.update()


class ImageElement(ElementItem):
    def __init__(self, scene, i: int, im: ImageL, pix: QPixmap):
        super().__init__(scene, Sel("image", i), im.locked)
        self.im = im
        self.pix = pix
        self.setZValue(5 if im.kind == "scan_background" else 50)   # печати поверх текста
        if im.kind == "scan_background":
            self.setOpacity(0.35)

    def box(self):
        return self.im.item.bbox

    def paint(self, p: QPainter, o, w=None):
        x0, y0, x1, y1 = self.box()
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawPixmap(QRectF(x0, y0, x1 - x0, y1 - y0), self.pix, QRectF(self.pix.rect()))
        self.paint_selection(p)


class PathsItem(QGraphicsItem):
    """Векторная графика (не выделяется: это фон страницы или рамка)."""

    def __init__(self, paths: list[VectorPath], z: float):
        super().__init__()
        self.items = [(path_of(vp), vp) for vp in paths]
        r = QRectF()
        for qp, vp in self.items:
            r = r.united(qp.boundingRect().adjusted(-1, -1, 1, 1))
        self.rect = r
        self.setZValue(z)

    def boundingRect(self):
        return self.rect

    def paint(self, p: QPainter, o, w=None):
        for qp, vp in self.items:
            p.setPen(pen_for(vp) if vp.stroke else Qt.NoPen)
            p.setBrush(QBrush(qcolor(vp.fill)) if vp.fill else Qt.NoBrush)
            p.drawPath(qp)


class FrameItem(ElementItem):
    def __init__(self, scene, lay: PageLayout):
        super().__init__(scene, Sel("frame"), True)
        self.lay = lay
        self.paths = PathsItem(lay.fixed_paths, 0)
        self.setZValue(15)

    def box(self):
        return self.lay.frame.box

    def boundingRect(self):
        return super().boundingRect().united(self.paths.boundingRect())

    def shape(self):
        # выделяется только щелчком по линии рамки, а не по всей площади листа
        x0, y0, x1, y1 = self.box()
        path = QPainterPath()
        outer = QRectF(x0 - 1.5, y0 - 1.5, x1 - x0 + 3, y1 - y0 + 3)
        inner = QRectF(x0 + 1.5, y0 + 1.5, x1 - x0 - 3, y1 - y0 - 3)
        path.addRect(outer)
        path.addRect(inner)
        path.setFillRule(Qt.OddEvenFill)
        return path

    def paint(self, p, o, w=None):
        self.paths.paint(p, o, w)
        self.paint_selection(p)


# =============================================================== сцена
class Bus(QObject):
    moved = Signal(object, float, float)
    selected = Signal(object)
    edit_requested = Signal(object)


class PageScene(QGraphicsScene):
    def __init__(self, lay: PageLayout, ctx: FontCtx, pixmap_for, underlay: Optional[QImage] = None):
        super().__init__()
        self.lay, self.ctx = lay, ctx
        self.bus = Bus()
        W, H = lay.page.width_mm, lay.page.height_mm
        self.setSceneRect(QRectF(-10, -10, W + 20, H + 20))
        paper = QGraphicsRectItem(QRectF(0, 0, W, H))
        paper.setBrush(Qt.white); paper.setPen(Qt.NoPen); paper.setZValue(-2)
        eff = QGraphicsDropShadowEffect()
        eff.setBlurRadius(10); eff.setOffset(0, 1.2)
        eff.setColor(T.qc("shadow", 70 if T.name == "light" else 200))
        paper.setGraphicsEffect(eff)
        self.addItem(paper)
        self.setBackgroundBrush(T.qc("canvas"))
        self.underlay = None
        if underlay is not None:
            u = QGraphicsPixmapItem(QPixmap.fromImage(underlay))
            u.setScale(W / underlay.width())
            u.setOpacity(0.35)
            u.setZValue(-1)
            u.setVisible(False)
            self.addItem(u)
            self.underlay = u
        self.addItem(PathsItem(lay.body_paths, 10))
        self.items_by_sel: dict[Sel, ElementItem] = {}
        if lay.frame or lay.fixed_paths:
            if lay.frame:
                fi = FrameItem(self, lay)
                self.addItem(fi)
                self.items_by_sel[fi.sel] = fi
            else:
                self.addItem(PathsItem(lay.fixed_paths, 15))
        for i, t in enumerate(lay.tables):
            it = TableItem(self, i, t)
            self.addItem(it)
            self.items_by_sel[it.sel] = it
        for i, b in enumerate(lay.blocks):
            it = BlockItem(self, i, b)
            self.addItem(it)
            self.items_by_sel[it.sel] = it
        for i, im in enumerate(lay.images):
            if im.kind == "scan_background":
                continue          # исходный скан показывается подложкой (Ctrl+U), а не элементом
            pix = pixmap_for(im)
            if pix is None:
                continue
            it = ImageElement(self, i, im, pix)
            self.addItem(it)
            self.items_by_sel[it.sel] = it
        self.selectionChanged.connect(self._on_sel)

    def _on_sel(self):
        items = self.selectedItems()
        if not items:
            self.bus.selected.emit(Sel("none"))
        elif not isinstance(items[0], TableItem):
            self.bus.selected.emit(items[0].sel)

    def select(self, sel: Sel):
        self.clearSelection()
        key = Sel(sel.kind, sel.index) if sel.kind == "table" else sel
        it = self.items_by_sel.get(key)
        if it:
            if isinstance(it, TableItem):
                it.cell = sel.cell
                it.sel = sel
            it.setSelected(True)
            self.bus.selected.emit(sel)

    def show_underlay(self, on: bool):
        if self.underlay:
            self.underlay.setVisible(on)


class PageView(QGraphicsView):
    zoomed = Signal(float)

    def __init__(self):
        super().__init__()
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.zoom = 1.0

    def set_zoom(self, z: float):
        self.zoom = max(0.2, min(8.0, z))
        k = self.logicalDpiX() / 25.4 * self.zoom      # 100 % — натуральный размер листа
        self.resetTransform()
        self.scale(k, k)
        self.zoomed.emit(self.zoom)

    def fit_width(self):
        if self.scene():
            w = self.scene().sceneRect().width()
            self.set_zoom((self.viewport().width() - 20) / (w * self.logicalDpiX() / 25.4))

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15))
        else:
            super().wheelEvent(e)
