"""Операции редактирования над макетом страницы (без интерфейса — для тестов и редактора).

Принцип «геометрия прежде всего»:
  • неизменённые строки сохраняют исходные позиции символов из PDF;
  • изменённая строка набирается заново метриками шрифта от своей исходной левой точки
    и базовой линии; соседние блоки, рамка, штамп и печати не двигаются;
  • текст ячейки переносится по ширине ячейки, высоты строк таблицы не пересчитываются
    (переполнение отмечается);
  • сдвиг нижних блоков при росте текста — только по явной опции.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Iterable, Optional

from .fonts import FontChoice, FontIndex
from .layout import BlockL, CellL, ImageL, LChar, LLine, PageLayout, TableL
from .model import MM_TO_PT, Char, ImageItem, TextSpan

CELL_PAD = 1.5      # мм, внутренний отступ текста ячейки при наборе
LINE_K = 1.15       # межстрочный интервал по умолчанию (доля кегля)


# ====================================================================== шрифты
class FontCtx:
    def __init__(self, choices: dict[str, FontChoice]):
        self.choices = choices
        self.idx = FontIndex.get()

    def family(self, span: TextSpan) -> str:
        ch = self.choices.get(span.font)
        return ch.family if ch else span.font

    def ensure_family(self, family: str) -> str:
        """Регистрирует семейство как «шрифт» модели; возвращает имя для span.font."""
        if family not in self.choices:
            face = self.idx.face_by_family(family, False, False)
            self.choices[family] = FontChoice(family, family, False, False,
                                              "installed" if face else "fallback", face)
        return family

    def adv_mm(self, span: TextSpan, c: str) -> float:
        face = self.idx.face_by_family(self.family(span), span.bold, span.italic)
        a = self.idx.advance_em(face, c) if face else None
        return (a if a is not None else 0.5) * span.size_pt / MM_TO_PT

    def width_mm(self, span: TextSpan, text: str) -> float:
        return sum(self.adv_mm(span, c) for c in text)

    def vm(self, span: TextSpan) -> tuple[float, float]:
        face = self.idx.face_by_family(self.family(span), span.bold, span.italic)
        if not face:
            return 0.9, 0.21
        v = self.idx.vmetrics(face)
        return v["win_ascent"], v["win_descent"]


# ====================================================================== строки
def make_line(text: str, x0: float, baseline: float, span: TextSpan, ctx: FontCtx) -> Optional[LLine]:
    """Набирает строку метриками шрифта от точки (x0, baseline)."""
    if not text:
        return None
    asc, desc = ctx.vm(span)
    s = span.size_pt / MM_TO_PT
    items, x = [], x0
    for c in text:
        a = ctx.adv_mm(span, c)
        items.append(LChar(Char(c, round(x, 3), round(x + a, 3),
                                (round(x, 3), round(baseline - asc * s, 3), round(x + a, 3), round(baseline + desc * s, 3))),
                           span))
        x += a
    return LLine(items, baseline)


def line_width(line: LLine, ctx: FontCtx) -> float:
    last = line.items[-1]
    return last.ch.x0 + ctx.adv_mm(last.span, last.ch.c) - line.x0


def shift_line(line: LLine, dx: float, dy: float) -> None:
    for it in line.items:
        c = it.ch
        c.x0 += dx
        c.x1 += dx
        b = c.bbox
        c.bbox = (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)
    line.baseline += dy


def retypeset(line: LLine, ctx: FontCtx) -> LLine:
    """Перенабор строки с текущими стилями (после смены шрифта/кегля)."""
    items, x = [], line.x0
    for it in line.items:
        a = ctx.adv_mm(it.span, it.ch.c)
        asc, desc = ctx.vm(it.span)
        s = it.span.size_pt / MM_TO_PT
        items.append(LChar(Char(it.ch.c, x, x + a, (x, line.baseline - asc * s, x + a, line.baseline + desc * s)),
                           it.span))
        x += a
    return LLine(items, line.baseline)


def _pitch(lines: list[LLine], span: TextSpan) -> float:
    if len(lines) >= 2:
        p = lines[1].baseline - lines[0].baseline
        if p > 0:
            return p
    return span.size_pt / MM_TO_PT * LINE_K * 1.05


def _style_span(lines: list[LLine], i: int) -> TextSpan:
    src = lines[min(i, len(lines) - 1)]
    return src.items[0].span


# ====================================================================== блоки
def block_text(block: BlockL) -> str:
    return "\n".join(l.text for l in sorted(block.lines, key=lambda l: l.baseline))


def set_block_text(block: BlockL, text: str, ctx: FontCtx) -> int:
    """Меняет текст блока построчно. Возвращает изменение высоты блока (мм)."""
    old = sorted(block.lines, key=lambda l: l.baseline)
    if not old:
        return 0
    bottom_before = old[-1].baseline
    pitch = _pitch(old, old[0].items[0].span)
    left = min(l.x0 for l in old[1:]) if len(old) > 1 else old[0].x0
    new: list[LLine] = []
    base = old[0].baseline
    for i, t in enumerate(text.split("\n")):
        if i < len(old):
            base = old[i].baseline
        elif i > 0:
            base = base + pitch
        if i < len(old) and old[i].text == t:
            new.append(old[i])               # строка не менялась — исходная геометрия
            continue
        x0 = old[i].x0 if i < len(old) else left
        ln = make_line(t, x0, base, _style_span(old, i), ctx)
        if ln:
            new.append(ln)
    if not new:                               # пустой блок оставляем как одну строку-пробел
        new = [make_line(" ", old[0].x0, old[0].baseline, old[0].items[0].span, ctx)]
    block.lines = new
    return max(l.baseline for l in new) - bottom_before


def align_block(block: BlockL, align: str, ctx: FontCtx) -> None:
    left = min(l.x0 for l in block.lines)
    right = max(l.x0 + line_width(l, ctx) for l in block.lines)
    for l in block.lines:
        w = line_width(l, ctx)
        x = {"left": left, "right": right - w, "center": (left + right - w) / 2}[align]
        shift_line(l, x - l.x0, 0)


# ====================================================================== ячейки
def cell_align(cell: CellL) -> str:
    if cell.align:
        return cell.align
    if not cell.lines:
        return "left"
    x0, _, x1, _ = cell.box
    left = min(l.x0 for l in cell.lines) - x0
    right = x1 - max(l.x1 for l in cell.lines)
    if abs(left - right) < 0.8 and left > 0.8:
        return "center"
    if right < left and right < 4:
        return "right"
    return "left"


def wrap_text(text: str, span: TextSpan, width: float, ctx: FontCtx) -> list[str]:
    out = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split(" "):
            cand = f"{cur} {word}" if cur else word
            if not cur or ctx.width_mm(span, cand) <= width:
                cur = cand
            else:
                out.append(cur)
                cur = word
        out.append(cur)
    return out


def set_cell_text(cell: CellL, text: str, ctx: FontCtx, default_span: TextSpan) -> bool:
    """Меняет текст ячейки с переносом по ширине. Возвращает True при переполнении ячейки."""
    if text == cell.text:
        return False
    x0, y0, x1, y1 = cell.box
    align = cell_align(cell)
    old = sorted(cell.lines, key=lambda l: l.baseline)
    span = old[0].items[0].span if old else default_span
    s = span.size_pt / MM_TO_PT
    pitch = _pitch(old, span) if len(old) >= 2 else s * LINE_K
    rows = [r for r in wrap_text(text, span, x1 - x0 - 2 * CELL_PAD, ctx)] if text else []
    while rows and not rows[-1]:
        rows.pop()
    cap = 0.7 * s
    centered = not old or abs((old[0].bbox[1] + old[-1].bbox[3]) / 2 - (y0 + y1) / 2) < 1.2
    if centered:
        base0 = (y0 + y1) / 2 - (len(rows) - 1) * pitch / 2 + cap / 2
    else:
        base0 = old[0].baseline
    lines = []
    for i, t in enumerate(rows):
        if not t:
            continue
        w = ctx.width_mm(span, t)
        x = {"left": (old[0].x0 if old and align == "left" else x0 + CELL_PAD),
             "right": x1 - CELL_PAD - w, "center": (x0 + x1 - w) / 2}[align]
        ln = make_line(t, x, base0 + i * pitch, span, ctx)
        if ln:
            lines.append(ln)
    cell.lines = lines
    if not lines:
        return False
    _, desc = ctx.vm(span)
    return lines[-1].baseline + desc * s > y1 + 0.2 or any(l.x0 + line_width(l, ctx) > x1 + 0.2 for l in lines)


def align_cell(cell: CellL, align: str, ctx: FontCtx) -> None:
    cell.align = align
    x0, _, x1, _ = cell.box
    for l in cell.lines:
        w = line_width(l, ctx)
        x = {"left": x0 + CELL_PAD, "right": x1 - CELL_PAD - w, "center": (x0 + x1 - w) / 2}[align]
        shift_line(l, x - l.x0, 0)


def set_cell_borders(table: TableL, cell: CellL, sides: Iterable[str], width: Optional[float],
                     color: str = "#000000") -> None:
    """Границы ячейки; общая граница соседней ячейки меняется так же."""
    val = (width, color) if width else None
    opposite = {"top": "bottom", "bottom": "top", "left": "right", "right": "left"}
    x0, y0, x1, y1 = cell.box
    for side in sides:
        cell.borders[side] = val
        for o in table.cells:
            if o is cell:
                continue
            ox0, oy0, ox1, oy1 = o.box
            touch = {"top": abs(oy1 - y0) < 0.05 and ox0 < x1 and ox1 > x0,
                     "bottom": abs(oy0 - y1) < 0.05 and ox0 < x1 and ox1 > x0,
                     "left": abs(ox1 - x0) < 0.05 and oy0 < y1 and oy1 > y0,
                     "right": abs(ox0 - x1) < 0.05 and oy0 < y1 and oy1 > y0}[side]
            if touch:
                o.borders[opposite[side]] = val


# ====================================================================== стиль
def apply_style(lines: list[LLine], ctx: FontCtx, family: Optional[str] = None, size: Optional[float] = None,
                bold: Optional[bool] = None, italic: Optional[bool] = None,
                color: Optional[str] = None) -> list[LLine]:
    """Меняет стиль всех символов строк; при смене метрик перенабирает строки от их левой точки."""
    remap: dict[int, TextSpan] = {}
    font_name = ctx.ensure_family(family) if family else None
    for l in lines:
        for it in l.items:
            k = id(it.span)
            if k not in remap:
                sp = copy.copy(it.span)
                sp.chars = []
                if font_name:
                    sp.font = font_name
                if size:
                    sp.size_pt = float(size)
                if bold is not None:
                    sp.bold = bold
                if italic is not None:
                    sp.italic = italic
                if color:
                    sp.color = color
                remap[k] = sp
            it.span = remap[k]
    if family or size or bold is not None or italic is not None:
        return [retypeset(l, ctx) for l in lines]
    return lines


# ====================================================================== перемещение и вставка
def move_block(b: BlockL, dx: float, dy: float):
    for l in b.lines:
        shift_line(l, dx, dy)


def move_table(t: TableL, dx: float, dy: float):
    t.xs = [x + dx for x in t.xs]
    t.ys = [y + dy for y in t.ys]
    t.box = (t.box[0] + dx, t.box[1] + dy, t.box[2] + dx, t.box[3] + dy)
    for c in t.cells:
        c.box = (c.box[0] + dx, c.box[1] + dy, c.box[2] + dx, c.box[3] + dy)
        for l in c.lines:
            shift_line(l, dx, dy)


def move_image(im: ImageL, dx: float, dy: float):
    b = im.item.bbox
    im.item.bbox = (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)


def shift_below(lay: PageLayout, y_from: float, dy: float, exclude=None) -> int:
    """Режим «поток»: сдвигает незаблокированные блоки/таблицы/изображения ниже y_from."""
    n = 0
    for b in lay.blocks:
        if b is not exclude and not b.locked and b.box[1] >= y_from - 0.1:
            move_block(b, 0, dy); n += 1
    for t in lay.tables:
        if t is not exclude and not t.locked and t.box[1] >= y_from - 0.1:
            move_table(t, 0, dy); n += 1
    for im in lay.images:
        if im is not exclude and not im.locked and im.item.bbox[1] >= y_from - 0.1:
            move_image(im, 0, dy); n += 1
    return n


def insert_image(lay: PageLayout, png: bytes, box: tuple, kind: str = "picture", locked: bool = False) -> ImageL:
    from PIL import Image
    import io
    w, h = Image.open(io.BytesIO(png)).size
    item = ImageItem(bbox=box, xref=0, width_px=w, height_px=h, colorspace="RGBA", bpc=8, has_alpha=True,
                     angle_deg=0.0, dpi=(0, 0))
    im = ImageL(item, kind, png, locked=locked)
    lay.images.append(im)
    return im


# ====================================================================== поиск и замена
@dataclass
class Hit:
    page: int
    kind: str          # block | cell
    index: int         # номер блока / таблицы
    cell: int          # номер ячейки (для cell)
    text: str


def find(layouts: list[PageLayout], query: str, case: bool = False) -> list[Hit]:
    if not query:
        return []
    q = query if case else query.lower()
    norm = (lambda s: s) if case else str.lower
    hits = []
    for p, lay in enumerate(layouts):
        for i, b in enumerate(lay.blocks):
            if q in norm(block_text(b)):
                hits.append(Hit(p, "block", i, -1, block_text(b)))
        for i, t in enumerate(lay.tables):
            for j, c in enumerate(t.cells):
                if q in norm(c.text):
                    hits.append(Hit(p, "cell", i, j, c.text))
    return hits


def _replace(s: str, a: str, b: str, case: bool) -> str:
    if case:
        return s.replace(a, b)
    import re
    return re.sub(re.escape(a), lambda _m: b, s, flags=re.IGNORECASE)


def replace_all(layouts: list[PageLayout], a: str, b: str, ctx: FontCtx, case: bool = False) -> int:
    n = 0
    for h in find(layouts, a, case):
        lay = layouts[h.page]
        if h.kind == "block":
            blk = lay.blocks[h.index]
            set_block_text(blk, _replace(block_text(blk), a, b, case), ctx)
        else:
            cell = lay.tables[h.index].cells[h.cell]
            set_cell_text(cell, _replace(cell.text, a, b, case), ctx, cell.lines[0].items[0].span)
        n += 1
    return n


def snapshot(lay: PageLayout) -> PageLayout:
    return copy.deepcopy(lay)
