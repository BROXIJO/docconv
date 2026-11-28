"""Экспорт в XLSX: сетка ячеек повторяет геометрию страницы.

  • границы столбцов и строк — из координат таблиц, рамки и левых/верхних краёв текста;
    ширины столбцов и высоты строк задаются в мм (через единицы Excel), а не подбираются;
  • ячейки таблиц → объединённые диапазоны с границами исходной толщины;
  • числа, проценты и даты — значениями с форматом отображения (работают формулы и сортировка);
    единый формат по столбцу таблицы; ручная правка — через словарь overrides;
  • рамка листа — границы диапазона; прочая векторная графика и изображения (печати,
    подписи) — прозрачные картинки с абсолютной привязкой к исходным координатам;
  • печать: размер бумаги исходной страницы, поля 0, масштаб 100 %.
"""
from __future__ import annotations

import bisect
import io
import math
from bisect import bisect_left
from pathlib import Path

import pymupdf
from openpyxl import Workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.comments import Comment
from openpyxl.drawing.image import Image as XLImage
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .docx_writer import image_bytes
from .layout import LLine, PageLayout, TableL
from .model import MM_TO_PT, VectorPath
from .numbers import apply_override, parse_cell_text

EMU = 36000
LOW_CONF = 70.0
PX_PER_MM = 96 / 25.4
# Ширина столбца в Excel задаётся в «ширинах цифры» шрифта книги по умолчанию. Excel округляет её
# до целых пикселей, LibreOffice — нет (у Calibri 11: 7 px против 7,43 px). У Courier New 10 ширина
# цифры ровно 0,6 em = 8,000 px, поэтому шрифт по умолчанию — Courier New 10, и оба считают одинаково.
DEFAULT_FONT = ("Courier New", 10)
DIGIT_PX = 8


def px_bounds(bounds: list[float]) -> list[int]:
    """Границы в целых пикселях (96 dpi): обе программы округляют размеры строк/столбцов
    до пикселя, поэтому раскладываем без накопления ошибки."""
    px = [int(round(v * PX_PER_MM)) for v in bounds]
    # край листа округляем вниз, иначе последний столбец/строка не влезает и уходит на новую страницу
    px[-1] = int(math.floor(bounds[-1] * PX_PER_MM)) - 1
    return px


def _split(bounds: list[float], limit: float) -> list[float]:
    """Делит промежутки длиннее limit (мм) на равные части не длиннее limit."""
    out = bounds[:1]
    for a, b in zip(bounds, bounds[1:]):
        n = math.ceil((b - a) / limit) if b - a > limit else 1
        out += [round(a + (b - a) * k / n, 3) for k in range(1, n)] + [b]
    return out


def _cluster(strong: list[float], weak: list[float], tol: float) -> list[float]:
    """Объединяет близкие координаты; «сильные» (линии таблиц и рамки) не сдвигаются."""
    pts = sorted([(v, True) for v in strong] + [(v, False) for v in weak])
    groups: list[list[tuple[float, bool]]] = []
    for p in pts:
        if groups and p[0] - groups[-1][-1][0] <= tol:
            groups[-1].append(p)
        else:
            groups.append([p])
    out = []
    for g in groups:
        s = [v for v, st in g if st]
        out.append(round(sum(s) / len(s) if s else sum(v for v, _ in g) / len(g), 3))
    return out


def _side(b) -> Side:
    if not b:
        return Side()
    w, color = b
    style = "thin" if w < 0.4 else "medium" if w < 0.6 else "thick"
    return Side(style=style, color=(color or "#000000")[1:].upper())


def _idx(bounds: list[float], v: float) -> int:
    """Индекс ближайшей границы."""
    i = bisect_left(bounds, v)
    if i == 0:
        return 0
    if i >= len(bounds):
        return len(bounds) - 1
    return i if abs(bounds[i] - v) < abs(bounds[i - 1] - v) else i - 1


def _font(line: LLine, fonts) -> Font:
    sp = line.items[0].span
    ch = fonts.get(sp.font)
    return Font(name=ch.family if ch else "Arial", size=round(sp.size_pt * 2) / 2, bold=sp.bold,
                italic=sp.italic, color=(sp.color or "#000000")[1:].upper())


def _align(lines: list[LLine], box) -> tuple[str, str]:
    if not lines:
        return "general", "top"
    x0, y0, x1, y1 = box
    left = min(l.x0 for l in lines) - x0
    right = x1 - max(l.x1 for l in lines)
    if abs(left - right) < 0.8 and left > 0.8:
        h = "center"
    elif right < left and right < 4:
        h = "right"
    else:
        h = "left"
    top = min(l.bbox[1] for l in lines) - y0
    bottom = y1 - max(l.bbox[3] for l in lines)
    v = "center" if abs(top - bottom) < 1.0 else ("top" if top < bottom else "bottom")
    return h, v


def render_paths_png(paths: list[VectorPath], W: float, H: float, dpi: int = 200):
    """Векторные пути → прозрачный PNG (для графики, которую нельзя выразить ячейками)."""
    if not paths:
        return None
    k = MM_TO_PT
    doc = pymupdf.open()
    page = doc.new_page(width=W * k, height=H * k)
    xs, ys = [], []
    # поток операторов PDF пишется напрямую одним куском: через Shape.draw_*/finish/commit на чертежах
    # с десятками тысяч линий время росло квадратично и экспорт в Excel «зависал» на минуты
    PH = H * k
    f = lambda v: f"{v:.3f}".rstrip("0").rstrip(".")  # noqa: E731
    col = lambda c: " ".join(f(int(c[i:i + 2], 16) / 255) for i in (1, 3, 5)) if c else None  # noqa: E731
    out = []
    for p in paths:
        seg, cur = [], None
        for it in p.items:
            op, v = it[0], [c * k for c in it[1:]]
            xs += v[0::2]
            ys += v[1::2]
            if op == "l":
                a, b = (v[0], v[1]), (v[2], v[3])
                if cur is None or abs(cur[0] - a[0]) > 1e-6 or abs(cur[1] - a[1]) > 1e-6:
                    seg.append(f"{f(a[0])} {f(PH - a[1])} m")
                seg.append(f"{f(b[0])} {f(PH - b[1])} l")
                cur = b
            elif op == "c":
                a = (v[0], v[1])
                if cur is None or abs(cur[0] - a[0]) > 1e-6 or abs(cur[1] - a[1]) > 1e-6:
                    seg.append(f"{f(a[0])} {f(PH - a[1])} m")
                seg.append(f"{f(v[2])} {f(PH - v[3])} {f(v[4])} {f(PH - v[5])} {f(v[6])} {f(PH - v[7])} c")
                cur = (v[6], v[7])
            elif op == "re":
                x0, y0, x1, y1 = v
                seg.append(f"{f(min(x0, x1))} {f(PH - max(y0, y1))} {f(abs(x1 - x0))} {f(abs(y1 - y0))} re")
                cur = None
            elif op == "qu":
                q = [(v[0], v[1]), (v[2], v[3]), (v[4], v[5]), (v[6], v[7])]       # ul, ur, lr, ll — по кругу
                seg.append(f"{f(q[0][0])} {f(PH - q[0][1])} m " + " ".join(f"{f(x)} {f(PH - y)} l" for x, y in q[1:]) + " h")
                cur = None
        if not seg:
            continue
        sc, fc = col(p.stroke), col(p.fill)
        if not sc and not fc:
            continue
        head = ["q"]
        if sc:
            head.append(f"{sc} RG {f(max(p.width_mm * k, 0.1))} w 1 J 1 j")
            if p.dashes and p.dashes.strip() not in ("", "[] 0"):
                head.append(f"{p.dashes} d")
        if fc:
            head.append(f"{fc} rg")
        if p.closed:
            seg.append("h")
        paint = ("B*" if p.even_odd else "B") if sc and fc else (("f*" if p.even_odd else "f") if fc else "S")
        out.append(" ".join(head) + "\n" + "\n".join(seg) + f"\n{paint} Q")
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, "\n".join(out).encode("latin-1"))
    doc.xref_set_key(page.xref, "Contents", f"{xref} 0 R")
    pad = max(p.width_mm for p in paths) * k + 1
    clip = pymupdf.Rect(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad) & page.rect
    # крупный лист (A0, широкие схемы) — с меньшим разрешением: картинка не больше ~40 Мп
    dpi = int(min(dpi, (40e6 / max(1e-6, clip.width / 72 * clip.height / 72)) ** 0.5))
    pix = page.get_pixmap(dpi=dpi, clip=clip, alpha=True)
    return pix.tobytes("png"), (clip.x0 / k, clip.y0 / k, clip.x1 / k, clip.y1 / k)


def _add_image(ws, png: bytes, box, grid):
    """Картинка, привязанная к ячейкам («перемещать и изменять размер вместе с ячейками»): при печати
    с вписыванием в страницу Excel масштабирует её вместе с листом (абсолютная привязка съезжает)."""
    img = XLImage(io.BytesIO(png))
    PXx, PXy = grid
    x0, y0, x1, y1 = box

    def mark(px_b, v):
        p = min(max(v * PX_PER_MM, 0), px_b[-1])
        i = max(0, min(len(px_b) - 2, bisect.bisect_right(px_b, p) - 1))
        return i, int(round((p - px_b[i]) * 9525))          # 9525 EMU в пикселе (96 dpi)
    c0, cx0 = mark(PXx, x0)
    r0, ry0 = mark(PXy, y0)
    c1, cx1 = mark(PXx, x1)
    r1, ry1 = mark(PXy, y1)
    img.anchor = TwoCellAnchor(editAs="twoCell", _from=AnchorMarker(col=c0, colOff=cx0, row=r0, rowOff=ry0),
                               to=AnchorMarker(col=c1, colOff=cx1, row=r1, rowOff=ry1))
    ws.add_image(img)


def write_page(ws, lay: PageLayout, fonts, doc, overrides: dict):
    pm = lay.page
    W, H = pm.width_mm, pm.height_mm
    sx, sy = [0.0, W], [0.0, H]
    wx, wy = [], []
    if lay.frame:
        sx += [lay.frame.box[0], lay.frame.box[2]]
        sy += [lay.frame.box[1], lay.frame.box[3]]
    for t in lay.tables:
        sx += t.xs
        sy += t.ys
    for b in lay.blocks:
        for l in b.lines:
            wx.append(l.x0 - 0.3)
            bb = l.bbox
            wy += [bb[1], bb[3]]
    X = _cluster(sx, wx, 0.8)
    Y = _cluster(sy, wy, 0.6)
    # Excel не даёт строке быть выше 409 пт (≈144 мм), а столбцу шире 255 знаков: высокая пустая
    # полоса (под графиком, картинкой) иначе сжимается, и всё ниже неё съезжает вверх относительно картинок
    Y = _split(Y, 120.0)
    X = _split(X, 450.0)
    PXx, PXy = px_bounds(X), px_bounds(Y)
    for i in range(len(X) - 1):
        ws.column_dimensions[get_column_letter(i + 1)].width = (PXx[i + 1] - PXx[i]) / DIGIT_PX
    for j in range(len(Y) - 1):
        ws.row_dimensions[j + 1].height = (PXy[j + 1] - PXy[j]) * 0.75   # пиксели → пункты

    sheet = ws.title
    # ---------------- таблицы
    for ti, t in enumerate(lay.tables):
        col_fmt: dict[int, str] = {}
        parsed = {}
        for cell in t.cells:
            txt = cell.text
            p = parse_cell_text(txt) if len(cell.lines) == 1 else parse_cell_text("") if not txt else None
            parsed[id(cell)] = p
            if p and p.kind == "number" and "#,##0" in p.number_format:
                col_fmt[cell.c] = "#,##0"
        for cell in t.cells:
            c0, c1 = _idx(X, cell.box[0]), _idx(X, cell.box[2])
            r0, r1 = _idx(Y, cell.box[1]), _idx(Y, cell.box[3])
            if c1 <= c0 or r1 <= r0:
                continue
            ref = f"{get_column_letter(c0 + 1)}{r0 + 1}"
            xc = ws.cell(row=r0 + 1, column=c0 + 1)
            p = parsed[id(cell)]
            if p is None:
                xc.value = cell.text
                xc.number_format = "@"
            elif p.kind != "text" or cell.text:
                ov = overrides.get(f"{sheet}!{ref}")
                if cell.number_format:                       # ручная правка в редакторе
                    ov = {"type": "text"} if cell.number_format == "@" else {"number_format": cell.number_format}
                if ov:
                    p = apply_override(p, ov)
                if p.kind == "number" and cell.c in col_fmt and "#,##0" not in p.number_format \
                        and not cell.number_format:
                    p.number_format = "#,##0" + p.number_format[1:]   # «0.00» → «#,##0.00»
                xc.value = p.value
                xc.number_format = p.number_format
            if cell.lines:
                h, v = _align(cell.lines, cell.box)
                h = cell.align or h
                xc.alignment = Alignment(horizontal=h, vertical=v, wrap_text=len(cell.lines) > 1)
                xc.font = _font(cell.lines[0], fonts)
                low = [s for l in cell.lines for s in {id(i.span): i.span for i in l.items}.values()
                       if 0 <= s.conf < LOW_CONF]
                if low:
                    xc.fill = PatternFill("solid", fgColor="FFF59D")
                    xc.comment = Comment(f"OCR: низкая уверенность ({min(s.conf for s in low):.0f} %)", "docconv")
            if c1 - c0 > 1 or r1 - r0 > 1:
                ws.merge_cells(start_row=r0 + 1, start_column=c0 + 1, end_row=r1, end_column=c1)
            b = cell.borders
            for r in range(r0, r1):
                for c in range(c0, c1):
                    ws.cell(row=r + 1, column=c + 1).border = Border(
                        left=_side(b.get("left")) if c == c0 else Side(),
                        right=_side(b.get("right")) if c == c1 - 1 else Side(),
                        top=_side(b.get("top")) if r == r0 else Side(),
                        bottom=_side(b.get("bottom")) if r == r1 - 1 else Side())
    # ---------------- рамка
    if lay.frame:
        fx0, fy0, fx1, fy1 = lay.frame.box
        c0, c1, r0, r1 = _idx(X, fx0), _idx(X, fx1), _idx(Y, fy0), _idx(Y, fy1)
        s = _side((lay.frame.width_mm, lay.frame.color))
        for r in range(r0, r1):
            for c in range(c0, c1):
                if r in (r0, r1 - 1) or c in (c0, c1 - 1):
                    xc = ws.cell(row=r + 1, column=c + 1)
                    old = xc.border
                    xc.border = Border(left=s if c == c0 else old.left, right=s if c == c1 - 1 else old.right,
                                       top=s if r == r0 else old.top, bottom=s if r == r1 - 1 else old.bottom)
    # ---------------- свободный текст
    for b in lay.blocks:
        for l in b.lines:
            c, r = _idx(X, l.x0 - 0.3), _idx(Y, l.bbox[1])
            xc = ws.cell(row=r + 1, column=c + 1)
            if isinstance(xc, MergedCell):                 # строка попала внутрь объединённой ячейки таблицы —
                for rng in ws.merged_cells.ranges:          # пишем в её главную (левую верхнюю) клетку
                    if xc.coordinate in rng:
                        xc = ws.cell(row=rng.min_row, column=rng.min_col)
                        break
            if xc.value not in (None, ""):
                xc.value = f"{xc.value} {l.text}"
                continue
            p = parse_cell_text(l.text)
            xc.value = p.value if p.kind != "text" else l.text
            if p.kind != "text":
                xc.number_format = p.number_format
            xc.font = _font(l, fonts)
            xc.alignment = Alignment(horizontal="left", vertical="center", wrap_text=False)
            if any(0 <= i.span.conf < LOW_CONF for i in l.items):
                xc.fill = PatternFill("solid", fgColor="FFF59D")
    # ---------------- графика и изображения
    r = render_paths_png(lay.body_paths, W, H)
    if r:
        _add_image(ws, r[0], r[1], (PXx, PXy))
    for im in lay.images:
        if im.kind == "scan_background":
            continue
        try:
            data, _ext = image_bytes(doc, im, lay.page.index)
        except Exception as e:                   # noqa: BLE001 — одна нечитаемая картинка не срывает экспорт
            import sys
            print(f"изображение xref {im.item.xref} пропущено: {e}", file=sys.stderr)
            continue
        _add_image(ws, data, im.item.bbox, (PXx, PXy))
    # ---------------- печать
    ws.page_setup.orientation = "landscape" if W > H else "portrait"
    # коды размеров бумаги Excel (ECMA-376): A4, A3, A5, A2, B4, B5, Letter, Legal, Tabloid, Executive
    sizes = {(210, 297): 9, (297, 420): 8, (148, 210): 11, (420, 594): 66, (250, 353): 12, (176, 250): 13,
             (216, 279): 1, (216, 356): 5, (279, 432): 3, (184, 267): 7}
    key = (round(min(W, H)), round(max(W, H)))
    if key in sizes:
        ws.page_setup.paperSize = sizes[key]
    # лист всегда печатается на одну страницу: ширины столбцов Excel округляет, и без вписывания
    # правый край листа уходит на вторую страницу; для A1, A0 и нестандартных форматов — по размеру бумаги
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.page_margins.left = ws.page_margins.right = ws.page_margins.top = ws.page_margins.bottom = 0
    ws.page_margins.header = ws.page_margins.footer = 0
    ws.page_setup.scale = 100
    ws.print_area = f"A1:{get_column_letter(len(X) - 1)}{len(Y) - 1}"
    ws.sheet_view.showGridLines = True


def write_xlsx(an, out_path: Path, overrides: dict | None = None) -> Path:
    """an — результат convert.analyze()."""
    from openpyxl.utils.indexed_list import IndexedList
    wb = Workbook()
    wb.remove(wb.active)
    wb._fonts = IndexedList([Font(name=DEFAULT_FONT[0], sz=DEFAULT_FONT[1])])   # шрифт книги по умолчанию
    doc = pymupdf.open(an.pdf_path)
    try:
        for lay in an.layouts:
            ws = wb.create_sheet(f"Стр. {lay.page.index + 1}")
            write_page(ws, lay, an.fonts, doc, overrides or {})
    finally:
        doc.close()
    # формул в документе нет: текст, начинающийся с «=», openpyxl записал бы формулой — неверная формула
    # (например «= ») делает файл «повреждённым» для Excel, и он не открывается вовсе
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if c.data_type == "f":
                    c.data_type = "s"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return out_path
