"""Экспорт в DOCX с фиксированной версткой.

Принципы:
  • каждая страница PDF — отдельный раздел с теми же размерами, поля нулевые;
  • весь контент абсолютно позиционирован относительно страницы (якоря wp:anchor):
      – текстовые блоки — надписи (text box) с точной высотой строки и межбуквенным
        интервалом, подогнанным под ширину строк в PDF; большие разрывы — табуляции;
      – таблицы и штамп — таблица с фиксированными ширинами столбцов и точной высотой строк
        внутри надписи, поэтому правка таблицы не сдвигает соседние блоки;
      – векторная графика — фигуры DrawingML (custGeom) с исходными координатами и толщиной;
      – печати, подписи, логотипы — PNG с прозрачностью поверх текста, якорь заблокирован;
  • рамка и штамп — в колонтитуле (режим «заблокировано») или в теле с заблокированным якорем.
Пакет OOXML собирается напрямую, без шаблонов, чтобы полностью контролировать разметку.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

import pymupdf

from .fonts import FontChoice, FontFace, FontIndex
from .layout import BlockL, CellL, ImageL, LChar, LLine, PageLayout, TableL
from .model import MM_TO_PT, VectorPath

TW = 72 / 25.4 * 20        # твипов в мм
EMU = 36000                # EMU в мм
LOW_CONF = 70.0
BASELINE_K = 0.8           # базовая линия = верх строки + 0,8 · высота строки (точный интервал)

NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
      'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
      'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
      'xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing" '
      'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
      'mc:Ignorable="w14 wp14"')


# Word не допускает лист больше 22 дюймов (558,8 мм): крупные листы (A1, A0, широкие схемы) уменьшаются
# целиком — размеры, шрифты и толщины линий в одном масштабе _K (для обычных листов 1)
WORD_MAX_MM = 558.0
_K = 1.0


def page_scale(w_mm: float, h_mm: float) -> float:
    return min(1.0, WORD_MAX_MM / max(w_mm, 1e-6), WORD_MAX_MM / max(h_mm, 1e-6))


def tw(mm: float) -> int:
    return int(round(mm * TW * _K))


def emu(mm: float) -> int:
    return int(round(mm * EMU * _K))


_BAD_XML = re.compile("[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\ufffe\\uffff]|[\\ud800-\\udfff]")


def esc(s: str) -> str:
    # знак, недопустимый в XML, делает весь документ «повреждённым» для Word — заменяем пробелом
    return escape(_BAD_XML.sub(" ", s), {'"': "&quot;"})


@dataclass
class DocxOptions:
    stamp_mode: str = "header"        # header — колонтитул; body — в теле с заблокированным якорем
    scan_background: bool = False     # подкладывать исходный скан под распознанный текст
    highlight_low_conf: bool = True
    baseline_shift_mm: float = 0.0    # калибровочная поправка (из проверки наложением)


# ====================================================================== шрифты и метрики
class Typo:
    """Сведения о шрифтах для расчёта ширин и положения базовой линии."""

    def __init__(self, choices: dict[str, FontChoice]):
        self.choices = choices
        self.idx = FontIndex.get()
        self._faces: dict[tuple, FontFace | None] = {}

    def family(self, span) -> str:
        ch = self.choices.get(span.font)
        return ch.family if ch else "Arial"

    def face(self, span) -> FontFace | None:
        key = (span.font, span.bold, span.italic)
        if key not in self._faces:
            fam = self.family(span)
            self._faces[key] = self.idx.face_by_family(fam, span.bold, span.italic)
        return self._faces[key]

    def adv_mm(self, it: LChar) -> float:
        f = self.face(it.span)
        a = self.idx.advance_em(f, it.ch.c) if f else None
        if a is None:
            a = 0.5
        return a * it.span.size_pt / MM_TO_PT

    def descent_mm(self, span) -> float:
        f = self.face(span)
        d = self.idx.vmetrics(f)["win_descent"] if f else 0.21
        return d * span.size_pt / MM_TO_PT


# ====================================================================== текст → абзацы
def split_pieces(line: LLine, typo: Typo) -> list[list[LChar]]:
    """Режет строку на куски по большим разрывам (табуляции/выключка в PDF)."""
    pieces: list[list[LChar]] = [[]]
    items = line.items
    for i, it in enumerate(items):
        pieces[-1].append(it)
        if i + 1 < len(items):
            nxt = items[i + 1]
            gap = nxt.ch.x0 - (it.ch.x0 + typo.adv_mm(it))
            if gap > 1.8 and (it.ch.c.isspace() or nxt.ch.c.isspace() or gap > 3.0):
                pieces.append([])
    out = []
    for p in pieces:
        while p and p[0].ch.c.isspace():
            p = p[1:]
        while p and p[-1].ch.c.isspace():
            p = p[:-1]
        if p:
            out.append(p)
    return out


def piece_width(p: list[LChar], typo: Typo) -> float:
    return p[-1].ch.x0 - p[0].ch.x0 + typo.adv_mm(p[-1])


def run_xml(text: str, span, typo: Typo, spacing_tw: int, opts: DocxOptions) -> str:
    fam = esc(typo.family(span))
    rpr = [f'<w:rFonts w:ascii="{fam}" w:hAnsi="{fam}" w:cs="{fam}" w:eastAsia="{fam}"/>']
    if span.bold:
        rpr.append("<w:b/><w:bCs/>")
    if span.italic:
        rpr.append("<w:i/><w:iCs/>")
    if span.color and span.color.lower() != "#000000":
        rpr.append(f'<w:color w:val="{span.color[1:].upper()}"/>')
    if spacing_tw:
        rpr.append(f'<w:spacing w:val="{spacing_tw}"/>')
    hs = max(1, int(round(span.size_pt * 2 * _K)))
    rpr.append(f'<w:sz w:val="{hs}"/><w:szCs w:val="{hs}"/>')
    if opts.highlight_low_conf and 0 <= span.conf < LOW_CONF:
        rpr.append('<w:highlight w:val="yellow"/>')
    t = esc(text)
    return f'<w:r><w:rPr>{"".join(rpr)}</w:rPr><w:t xml:space="preserve">{t}</w:t></w:r>'


def piece_runs(p: list[LChar], typo: Typo, opts: DocxOptions) -> str:
    """Runs куска строки с межбуквенным интервалом, распределённым без накопления ошибки."""
    n = len(p)
    actual = p[-1].ch.x0 - p[0].ch.x0
    natural = sum(typo.adv_mm(it) for it in p[:-1])
    s_mm = (actual - natural) / (n - 1) if n > 1 else 0.0
    lim = p[0].span.size_pt / MM_TO_PT * 0.6
    s_mm = max(-lim, min(lim, s_mm))
    s_tw = s_mm * TW * _K
    spacing = []
    prev = 0
    for k in range(n):
        if k == n - 1:
            spacing.append(0)      # у последнего символа интервал не нужен (важно для выключки вправо)
        else:
            cur = int(round((k + 1) * s_tw))
            spacing.append(cur - prev)
            prev = cur
    xml, buf, key = [], "", None
    for it, sp in zip(p, spacing):
        k = (id(it.span), sp)
        if key is not None and k != key:
            xml.append(run_xml(buf, cur_span, typo, key[1], opts))
            buf = ""
        buf += it.ch.c
        key, cur_span = k, it.span
    if buf:
        xml.append(run_xml(buf, cur_span, typo, key[1], opts))
    return "".join(xml)


@dataclass
class PLine:
    """Строка, подготовленная к выводу: куски, выравнивание, отступы."""
    line: LLine
    pieces: list
    align: str = "left"
    ind_left: float = 0.0
    ind_right: float = 0.0


def classify_align(pl: PLine, x0: float, x1: float, typo: Typo, cell: bool):
    first, last = pl.pieces[0], pl.pieces[-1]
    left = first[0].ch.x0 - x0
    right = x1 - (last[-1].ch.x0 + typo.adv_mm(last[-1]))
    if cell and len(pl.pieces) == 1:
        if abs(left - right) < 0.6 and left > 0.8:
            pl.align = "center"
            return
        if right < left and right < 4.0:
            pl.align, pl.ind_right = "right", max(0.0, right)
            return
    pl.align, pl.ind_left = "left", max(0.0, left)


def paragraphs_xml(lines: list[LLine], box: tuple, typo: Typo, opts: DocxOptions,
                   cell: bool = False, content_x0: float | None = None,
                   content_top: float | None = None) -> tuple[str, float]:
    """Абзацы для набора строк в контейнере box (надпись или ячейка).

    Каждая строка — абзац с точной высотой строки и отступом сверху, рассчитанными так,
    чтобы базовая линия попала в исходную координату. box — геометрия из PDF (для выбора
    выравнивания), content_x0/content_top — где рендерер начинает текст контейнера.
    В ячейках выравнивание вправо/по центру делается табуляцией соответствующего типа:
    Word и LibreOffice по-разному считают правое поле ячейки, а позиции табуляций — одинаково.
    """
    x0, y0, x1, _ = box
    cx0 = x0 if content_x0 is None else content_x0
    lines = sorted(lines, key=lambda l: (l.baseline, l.x0))
    xml = []
    cursor = y0 if content_top is None else content_top   # нижняя граница выведенного текста
    prev_base = None
    for ln in lines:
        pieces = split_pieces(ln, typo)
        if not pieces:
            continue
        pl = PLine(ln, pieces)
        classify_align(pl, x0, x1, typo, cell)
        size_mm = ln.size / MM_TO_PT
        L = size_mm * 1.2
        if prev_base is not None and 0.8 * size_mm <= ln.baseline - prev_base <= 2.5 * size_mm:
            L = ln.baseline - prev_base
        base = ln.baseline + opts.baseline_shift_mm
        # Калибровка (tools/calib_lines.py): при точном интервале и Word, и LibreOffice
        # ставят базовую линию на 0,8·L от верха строки независимо от шрифта (ошибка ≤ 0,04 мм).
        before = base - cursor - BASELINE_K * L
        if before < 0:
            L = max((base - cursor) / BASELINE_K, size_mm * 0.9)
            before = max(0.0, base - cursor - BASELINE_K * L)
        cursor = cursor + before + L
        prev_base = ln.baseline

        ppr = [f'<w:spacing w:before="{tw(before)}" w:after="0" w:line="{tw(L)}" w:lineRule="exact"/>']
        lead_tab = False
        if pl.align == "left":
            ind = pieces[0][0].ch.x0 - cx0
            stops = [("left", p[0].ch.x0 - cx0) for p in pieces[1:]]
        else:
            # одна часть, выравнивание табуляцией от левого края контейнера
            ind = 0.0
            p = pieces[0]
            end = p[-1].ch.x0 + typo.adv_mm(p[-1])
            stops = [("right", end - cx0)] if pl.align == "right" else [("center", (p[0].ch.x0 + end) / 2 - cx0)]
            lead_tab = True
        if stops:
            ppr.insert(0, "<w:tabs>" + "".join(f'<w:tab w:val="{v}" w:pos="{tw(pos)}"/>' for v, pos in stops)
                       + "</w:tabs>")
        ppr.append(f'<w:ind w:left="{tw(ind)}" w:right="0" w:firstLine="0"/>')
        body = ["<w:r><w:tab/></w:r>"] if lead_tab else []
        for k, p in enumerate(pieces):
            if k:
                body.append("<w:r><w:tab/></w:r>")
            body.append(piece_runs(p, typo, opts))
        xml.append(f'<w:p><w:pPr><w:widowControl w:val="0"/>{"".join(ppr)}'
                   f'<w:rPr><w:sz w:val="2"/></w:rPr></w:pPr>{"".join(body)}</w:p>')
    return "".join(xml), cursor


def empty_para(size_hp: int = 2) -> str:
    return (f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="20" w:lineRule="exact"/>'
            f'<w:rPr><w:sz w:val="{size_hp}"/></w:rPr></w:pPr></w:p>')


# ====================================================================== графические якоря
class Ids:
    def __init__(self):
        self.doc_pr = 0
        self.z = 1000

    def next(self) -> int:
        self.doc_pr += 1
        return self.doc_pr


def anchor(ids: Ids, x: float, y: float, w: float, h: float, graphic: str, name: str,
           z: int, behind: bool = False, locked: bool = True) -> str:
    did = ids.next()
    return (f'<w:r><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" '
            f'relativeHeight="{z}" behindDoc="{1 if behind else 0}" locked="{1 if locked else 0}" '
            f'layoutInCell="1" allowOverlap="1">'
            f'<wp:simplePos x="0" y="0"/>'
            f'<wp:positionH relativeFrom="page"><wp:posOffset>{emu(x)}</wp:posOffset></wp:positionH>'
            f'<wp:positionV relativeFrom="page"><wp:posOffset>{emu(y)}</wp:posOffset></wp:positionV>'
            f'<wp:extent cx="{max(emu(w), 1)}" cy="{max(emu(h), 1)}"/>'
            f'<wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>'
            f'<wp:docPr id="{did}" name="{esc(name)} {did}"/><wp:cNvGraphicFramePr/>'
            f'<a:graphic>{graphic}</a:graphic></wp:anchor></w:drawing></w:r>')


def textbox(ids: Ids, box: tuple, content: str, name: str, z: int, wrap: bool = True,
            lock: bool = False) -> str:
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    locks = '<a:spLocks noMove="1" noResize="1"/>' if lock else ""
    g = (f'<a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
         f'<wps:wsp><wps:cNvSpPr txBox="1">{locks}</wps:cNvSpPr><wps:spPr>'
         f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{emu(w)}" cy="{emu(h)}"/></a:xfrm>'
         f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln><a:noFill/></a:ln></wps:spPr>'
         f'<wps:txbx><w:txbxContent>{content}</w:txbxContent></wps:txbx>'
         f'<wps:bodyPr rot="0" vert="horz" wrap="{"square" if wrap else "none"}" lIns="0" tIns="0" rIns="0" bIns="0" '
         f'anchor="t" anchorCtr="0" upright="1"><a:noAutofit/></wps:bodyPr></wps:wsp></a:graphicData>')
    return anchor(ids, x0, y0, w, h, g, name, z, locked=True)


def picture(ids: Ids, box: tuple, rid: str, name: str, z: int, behind=False) -> str:
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    g = (f'<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
         f'<pic:nvPicPr><pic:cNvPr id="0" name="{esc(name)}"/><pic:cNvPicPr><a:picLocks noChangeAspect="1"/></pic:cNvPicPr></pic:nvPicPr>'
         f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
         f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{emu(w)}" cy="{emu(h)}"/></a:xfrm>'
         f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData>')
    return anchor(ids, x0, y0, w, h, g, name, z, behind=behind)


def _dash_xml(dashes: str | None, width_mm: float) -> str:
    if not dashes:
        return ""
    try:
        nums = [float(v) for v in dashes.strip().split("]")[0].strip("[ ").split()]
    except ValueError:
        return '<a:prstDash val="dash"/>'
    if not nums:
        return ""
    if len(nums) % 2:
        nums = nums * 2
    wpt = max(width_mm * MM_TO_PT * _K, 0.1)
    ds = "".join(f'<a:ds d="{int(nums[i] / wpt * 100000)}" sp="{int(nums[i + 1] / wpt * 100000)}"/>'
                 for i in range(0, len(nums), 2))
    return f"<a:custDash>{ds}</a:custDash>"


def vector_shapes(ids: Ids, paths: list[VectorPath], name: str, z: int, lock=False) -> str:
    """Векторные пути одной группы стиля → по одной фигуре custGeom на стиль."""
    groups: dict[tuple, list[VectorPath]] = {}
    for p in paths:
        key = (p.stroke, p.fill, round(p.width_mm, 3), p.dashes, p.stroke_opacity, p.fill_opacity)
        groups.setdefault(key, []).append(p)
    out = []
    for (stroke, fill, width, dashes, so, fo), ps in groups.items():
        pts = []
        for p in ps:
            for it in p.items:
                pts.extend(zip(it[1::2], it[2::2]))
        if not pts:
            continue
        bx0, by0 = min(p[0] for p in pts), min(p[1] for p in pts)
        bx1, by1 = max(p[0] for p in pts), max(p[1] for p in pts)
        W, H = max(emu(bx1 - bx0), 1), max(emu(by1 - by0), 1)

        def P(x, y):
            return f'<a:pt x="{emu(x - bx0)}" y="{emu(y - by0)}"/>'

        paths_xml = []
        for p in ps:
            segs, cur = [], None
            for it in p.items:
                op, v = it[0], it[1:]
                if op == "l":
                    if cur is None or abs(cur[0] - v[0]) > 1e-3 or abs(cur[1] - v[1]) > 1e-3:
                        segs.append(f"<a:moveTo>{P(v[0], v[1])}</a:moveTo>")
                    segs.append(f"<a:lnTo>{P(v[2], v[3])}</a:lnTo>")
                    cur = (v[2], v[3])
                elif op == "c":
                    if cur is None or abs(cur[0] - v[0]) > 1e-3 or abs(cur[1] - v[1]) > 1e-3:
                        segs.append(f"<a:moveTo>{P(v[0], v[1])}</a:moveTo>")
                    segs.append(f"<a:cubicBezTo>{P(v[2], v[3])}{P(v[4], v[5])}{P(v[6], v[7])}</a:cubicBezTo>")
                    cur = (v[6], v[7])
                elif op == "re":
                    x0, y0, x1, y1 = v
                    segs.append(f"<a:moveTo>{P(x0, y0)}</a:moveTo><a:lnTo>{P(x1, y0)}</a:lnTo>"
                                f"<a:lnTo>{P(x1, y1)}</a:lnTo><a:lnTo>{P(x0, y1)}</a:lnTo><a:close/>")
                    cur = None
                elif op == "qu":
                    q = list(zip(v[0::2], v[1::2]))
                    segs.append(f"<a:moveTo>{P(*q[0])}</a:moveTo>" + "".join(f"<a:lnTo>{P(*c)}</a:lnTo>" for c in q[1:])
                                + "<a:close/>")
                    cur = None
            if p.closed and segs and not segs[-1].endswith("<a:close/>"):
                segs.append("<a:close/>")
            attrs = ("" if fill else ' fill="none"') + ("" if stroke else ' stroke="0"')
            paths_xml.append(f'<a:path w="{W}" h="{H}"{attrs}>{"".join(segs)}</a:path>')
        fill_xml = (f'<a:solidFill><a:srgbClr val="{fill[1:].upper()}">'
                    + (f'<a:alpha val="{int(fo * 100000)}"/>' if fo < 1 else "") + "</a:srgbClr></a:solidFill>"
                    if fill else "<a:noFill/>")
        ln_xml = (f'<a:ln w="{max(emu(width), 3175)}" cap="flat"><a:solidFill><a:srgbClr val="{stroke[1:].upper()}">'
                  + (f'<a:alpha val="{int(so * 100000)}"/>' if so < 1 else "") + "</a:srgbClr></a:solidFill>"
                  + _dash_xml(dashes, width) + "<a:miter lim=\"800000\"/></a:ln>"
                  if stroke else "<a:ln><a:noFill/></a:ln>")
        locks = '<a:spLocks noMove="1" noResize="1" noSelect="0"/>' if lock else ""
        g = (f'<a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
             f'<wps:wsp><wps:cNvSpPr>{locks}</wps:cNvSpPr><wps:spPr>'
             f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{W}" cy="{H}"/></a:xfrm>'
             f'<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/>'
             f'<a:pathLst>{"".join(paths_xml)}</a:pathLst></a:custGeom>{fill_xml}{ln_xml}</wps:spPr>'
             f'<wps:bodyPr/></wps:wsp></a:graphicData>')
        out.append(anchor(ids, bx0, by0, bx1 - bx0, by1 - by0, g, name, z))
    return "".join(out)


# ====================================================================== таблицы
def _border(side: str, b) -> str:
    if not b:
        return f'<w:{side} w:val="nil"/>'
    width, color = b
    sz = max(2, min(96, int(round(width * MM_TO_PT * 8 * _K))))
    col = (color or "#000000")[1:].upper()
    return f'<w:{side} w:val="single" w:sz="{sz}" w:space="0" w:color="{col}"/>'


CELL_MARGIN = 1.0   # мм, левое поле ячейки: при нём Word и LibreOffice начинают текст одинаково


def _bw(b) -> float:
    return b[0] if b else 0.0


def table_grid(t: TableL) -> tuple[list[float], list[float]]:
    """Скорректированная сетка для DOCX.

    Калибровка (tools/calib_tables.py, Word и LibreOffice ведут себя одинаково):
      • горизонтальная граница толщиной w рисуется в полосе [линия сетки, линия + w] —
        линию строки сдвигаем на w/2 вверх (по собственной толщине);
      • все вертикальные границы смещены вправо на w0/2, где w0 — толщина левой внешней
        границы (таблица начинается от её внешнего края) — сдвигаем всю сетку на w0/2;
      • правая внешняя граница подчиняется тому же правилу (проверено на реальных таблицах).
    """
    wv = [0.0] * (t.n_cols + 1)
    wh = [0.0] * (t.n_rows + 1)
    for c in t.cells:
        b = c.borders
        wv[c.c] = max(wv[c.c], _bw(b.get("left")))
        wv[c.c + c.cs] = max(wv[c.c + c.cs], _bw(b.get("right")))
        wh[c.r] = max(wh[c.r], _bw(b.get("top")))
        wh[c.r + c.rs] = max(wh[c.r + c.rs], _bw(b.get("bottom")))
    w0 = wv[0]
    gx = [x - w0 / 2 for x in t.xs]
    gy = [y - w / 2 for y, w in zip(t.ys, wh)]
    return gx, gy


def table_xml(t: TableL, typo: Typo, opts: DocxOptions) -> tuple[str, tuple]:
    gx, gy = table_grid(t)
    cols = [tw(gx[i + 1] - gx[0]) - tw(gx[i] - gx[0]) for i in range(t.n_cols)]
    rows = [tw(gy[i + 1] - gy[0]) - tw(gy[i] - gy[0]) for i in range(t.n_rows)]
    start = {(c.r, c.c): c for c in t.cells}
    covered = {}
    for c in t.cells:
        for r in range(c.r, c.r + c.rs):
            for k in range(c.c, c.c + c.cs):
                covered[(r, k)] = c
    row_top = [0.0] * t.n_rows        # текст строки начинается под самой толстой верхней границей в ней
    for c in t.cells:
        row_top[c.r] = max(row_top[c.r], _bw(c.borders.get("top")))
    out = ['<w:tbl><w:tblPr><w:tblW w:w="%d" w:type="dxa"/><w:tblInd w:w="0" w:type="dxa"/>'
           '<w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/>'
           '<w:left w:w="%d" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/><w:right w:w="0" w:type="dxa"/>'
           '</w:tblCellMar><w:tblLook w:val="0000"/></w:tblPr>' % (sum(cols), tw(CELL_MARGIN))]
    out.append("<w:tblGrid>" + "".join(f'<w:gridCol w:w="{w}"/>' for w in cols) + "</w:tblGrid>")
    for r in range(t.n_rows):
        out.append(f'<w:tr><w:trPr><w:trHeight w:val="{rows[r]}" w:hRule="exact"/><w:cantSplit/></w:trPr>')
        k = 0
        while k < t.n_cols:
            cell = covered.get((r, k))
            if cell is None:
                out.append(f'<w:tc><w:tcPr><w:tcW w:w="{cols[k]}" w:type="dxa"/></w:tcPr>{empty_para()}</w:tc>')
                k += 1
                continue
            w = sum(cols[cell.c: cell.c + cell.cs])
            span = f'<w:gridSpan w:val="{cell.cs}"/>' if cell.cs > 1 else ""
            vm = ""
            if cell.rs > 1:
                vm = '<w:vMerge w:val="restart"/>' if r == cell.r else "<w:vMerge/>"
            b = cell.borders
            # у частей объединённой по вертикали ячейки внутренние границы пустые:
            # рендереры отступают текст всей строки на максимальную верхнюю границу в ней
            top = b.get("top") if r == cell.r else None
            bottom = b.get("bottom") if r == cell.r + cell.rs - 1 else None
            borders = (f"<w:tcBorders>{_border('top', top)}{_border('left', b.get('left'))}"
                       f"{_border('bottom', bottom)}{_border('right', b.get('right'))}</w:tcBorders>")
            tcpr = (f'<w:tcPr><w:tcW w:w="{w}" w:type="dxa"/>{span}{vm}{borders}'
                    f'<w:noWrap w:val="0"/><w:vAlign w:val="top"/></w:tcPr>')
            if r == cell.r and (r, k) in start and cell.lines:
                # где рендерер начнёт текст: ось левой границы + поле; верх — после верхней границы
                cx0 = t.xs[cell.c] + CELL_MARGIN
                ctop = gy[cell.r] + row_top[cell.r]
                paras, _ = paragraphs_xml(cell.lines, cell.box, typo, opts, cell=True,
                                          content_x0=cx0, content_top=ctop)
            else:
                paras = ""
            out.append(f"<w:tc>{tcpr}{paras or empty_para()}</w:tc>")
            k += cell.cs
        out.append("</w:tr>")
    out.append("</w:tbl>")
    box = (gx[0], gy[0], gx[-1] + 1.0, gy[-1] + 1.0)
    return "".join(out), box


# ====================================================================== сборка пакета
@dataclass
class Package:
    media: dict[str, bytes] = field(default_factory=dict)
    doc_rels: list[tuple[str, str, str]] = field(default_factory=list)   # (rid, type, target)
    headers: dict[str, tuple[str, list]] = field(default_factory=dict)   # name → (xml, rels)

    def add_media(self, data: bytes, ext: str, rels: list) -> str:
        name = f"image{len(self.media) + 1}.{ext}"
        self.media[name] = data
        rid = f"rIdImg{len(self.media)}"
        rels.append((rid, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
                     f"media/{name}"))
        return rid


def image_bytes(doc: pymupdf.Document, img: ImageL, page_index: int | None = None) -> tuple[bytes, str]:
    """Байты изображения. Номер объекта из PyMuPDF бывает неверным (PDF из pdf-lib: get_image_info
    указывает на ExtGState) — тогда ищем изображение страницы того же размера в пикселях, а если его нет —
    отрисовываем область картинки со страницы."""
    if img.png is not None:
        return img.png, "png"
    xref = img.item.xref
    if xref <= 0 or "/Subtype/Image" not in doc.xref_object(xref, compressed=True).replace(" ", ""):
        if page_index is None:
            raise ValueError("изображение без верного номера объекта")
        page = doc[page_index]
        same = [x[0] for x in page.get_images(full=True) if x[2] == img.item.width_px and x[3] == img.item.height_px]
        if len(set(same)) == 1:
            xref = same[0]
        else:
            r = pymupdf.Rect(*(v * MM_TO_PT for v in img.item.bbox))
            if page.rotation:
                r = (r * page.derotation_matrix).normalize()
            return _page_crop(page, r), "png"
    if img.kind == "scan_background":
        info = doc.extract_image(xref)
        if info and info.get("ext") in ("jpeg", "jpg", "png"):
            return info["image"], "jpeg" if info["ext"] in ("jpeg", "jpg") else "png"
    pix = pymupdf.Pixmap(doc, xref)
    if doc.xref_get_key(xref, "ImageMask")[1] == "true" and page_index is not None:
        # трафарет закрашивается текущим цветом заливки (часто белым — «замазка» под штампом), а цвет
        # в самой картинке не хранится: берём фрагмент отрисованной страницы — ровно то, что видно в PDF
        page = doc[page_index]
        r = pymupdf.Rect(*(v * MM_TO_PT for v in img.item.bbox))
        if page.rotation:
            r = (r * page.derotation_matrix).normalize()
        return _page_crop(page, r), "png"
    smask = doc.xref_get_key(xref, "SMask")
    if smask[0] == "xref":
        mask = pymupdf.Pixmap(doc, int(smask[1].split()[0]))
        if pix.alpha:
            pix = pymupdf.Pixmap(pix, 0)
        if not _plain(pix):
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        pix = pymupdf.Pixmap(pix, mask)
    else:
        stencil = doc.xref_get_key(xref, "Mask")
        if stencil[0] == "xref":                     # маска-трафарет /Mask: без неё фон картинки чёрный
            try:
                return _stencil_png(doc, pix, int(stencil[1].split()[0])), "png"
            except Exception:                        # noqa: BLE001 — нечитаемая маска: картинка как есть
                pass
    return pixmap_png(pix), "png"


def _stencil_png(doc: pymupdf.Document, pix: pymupdf.Pixmap, mask_xref: int) -> bytes:
    """Картинка с маской-трафаретом (/Mask на 1-битный /ImageMask): закрытые маской точки — прозрачные.
    Смысл значений маски зависит от /Decode; выбираем вариант, при котором прозрачной становится
    «пустая» часть картинки (там, куда трафарет не пускает краску, растр обычно чёрный)."""
    import numpy as np
    from PIL import Image
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
    if not _plain(pix) or pix.n != 3:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    rgb = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride // 1)[:, :pix.width * 3].reshape(pix.height, pix.width, 3)
    m = pymupdf.Pixmap(doc, mask_xref)
    mg = Image.frombytes("L", (m.width, m.height), bytes(m.samples)[:m.width * m.height] if m.n == 1 else
                         bytes(pymupdf.Pixmap(pymupdf.csGRAY, m).samples)[:m.width * m.height])
    if mg.size != (pix.width, pix.height):
        mg = mg.resize((pix.width, pix.height), Image.NEAREST)
    a = np.asarray(mg) > 127
    light = rgb.mean(axis=2)
    # вариант 1: закрыто там, где маска светлая; вариант 2 — наоборот
    dark1 = light[a].mean() if a.any() else 255
    dark2 = light[~a].mean() if (~a).any() else 255
    keep = ~a if dark1 <= dark2 else a
    rgba = np.dstack([rgb, np.where(keep, 255, 0).astype(np.uint8)])
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, "PNG")
    return buf.getvalue()


_crop_cache: dict = {}


def _page_crop(page: pymupdf.Page, r: pymupdf.Rect) -> bytes:
    """Фрагмент отрисованной страницы (для встроенных картинок без номера объекта). Страница рисуется
    один раз и запоминается: на чертежах встречаются тысячи таких картинок, и отрисовка страницы
    на каждую занимала минуты."""
    key = (id(page.parent), page.number)
    if _crop_cache.get("key") != key:
        w_in, h_in = page.rect.width / 72, page.rect.height / 72
        dpi = int(min(200, (60e6 / max(1e-6, w_in * h_in)) ** 0.5))
        _crop_cache.clear()
        _crop_cache.update(key=key, dpi=dpi, pix=page.get_pixmap(dpi=dpi, alpha=False))
    pix, k = _crop_cache["pix"], _crop_cache["dpi"] / 72
    m = page.rotation_matrix if page.rotation else pymupdf.Identity
    vr = (r * m).normalize()                              # область в координатах отрисовки (видимой страницы)
    ir = pymupdf.IRect(int(vr.x0 * k), int(vr.y0 * k), int(vr.x1 * k) + 1, int(vr.y1 * k) + 1) & pix.irect
    if ir.is_empty:
        ir = pymupdf.IRect(0, 0, 1, 1)
    out = pymupdf.Pixmap(pix.colorspace, ir, False)
    out.copy(pix, ir)
    return out.tobytes("png")


def _plain(pix: pymupdf.Pixmap) -> bool:
    """Серый или RGB «как есть». Separation/DeviceN (краска «Black» полиграфии), CMYK, Lab, Indexed PyMuPDF
    показывает как серый/цветной, но в PNG не пишет — такие переводим в RGB."""
    return pix.colorspace is not None and pix.colorspace.name in ("DeviceGray", "DeviceRGB")


def pixmap_png(pix: pymupdf.Pixmap) -> bytes:
    """PNG из любого растра PDF. Маска без цветового пространства (штрихи, закрашенные цветом заливки) —
    чёрная картинка с этой прозрачностью; PyMuPDF такую в PNG не пишет («must be grayscale or rgb»)."""
    if pix.colorspace is None:
        from PIL import Image
        a = Image.frombytes("L", (pix.width, pix.height), bytes(pix.samples)[:pix.width * pix.height])
        im = Image.new("RGBA", (pix.width, pix.height), (0, 0, 0, 0))
        im.putalpha(a)
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()
    if not _plain(pix):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    return pix.tobytes("png")


def page_content(lay: PageLayout, typo: Typo, opts: DocxOptions, ids: Ids, pkg: Package,
                 doc: pymupdf.Document, rels: list, fixed_part: bool) -> str:
    """Якоря страницы. fixed_part=True — только рамка и штамп (для колонтитула)."""
    runs = []
    if fixed_part or opts.stamp_mode == "body":
        if lay.fixed_paths:
            runs.append(vector_shapes(ids, lay.fixed_paths, "Рамка", 200, lock=True))
        for t in lay.stamps:
            txml, box = table_xml(t, typo, opts)
            runs.append(textbox(ids, box, txml + empty_para(), "Штамп", 300, lock=True))
        if fixed_part:
            return "".join(runs)
    for im in lay.images:
        if im.kind == "scan_background" and not opts.scan_background:
            continue
        try:
            data, ext = image_bytes(doc, im, lay.page.index)
        except Exception as e:                   # noqa: BLE001 — одна нечитаемая картинка не срывает экспорт
            import sys
            print(f"изображение xref {im.item.xref} пропущено: {e}", file=sys.stderr)
            continue
        rid = pkg.add_media(data, ext, rels)
        behind = im.kind == "scan_background"
        runs.append(picture(ids, im.item.bbox, rid, {"seal": "Печать", "signature": "Подпись"}.get(im.kind, "Изображение"),
                            100 if behind else 9000 + ids.doc_pr, behind=behind))
    if lay.body_paths:
        # графика на картинке (подписи и размеры на схеме, часто — буквы в виде контуров) в PDF рисуется
        # поверх неё; у картинки бывает непрозрачный белый фон — ставим такую графику выше картинок
        # ... но только если в PDF она нарисована после картинки (порядок известен — seqno); то, что лежало
        # под картинкой (например, заливка, которую картинка закрывает белым), остаётся под ней
        boxes = [(im.item.bbox, im.item.seqno) for im in lay.images if im.kind != "scan_background"]
        on_img = lambda p: any(p.bbox[0] < b[2] and b[0] < p.bbox[2] and p.bbox[1] < b[3] and b[1] < p.bbox[3]  # noqa: E731
                               and (sq < 0 or p.seqno < 0 or p.seqno > sq) for b, sq in boxes)
        over = [p for p in lay.body_paths if on_img(p)]
        under = [p for p in lay.body_paths if not on_img(p)]
        if under:
            runs.append(vector_shapes(ids, under, "Графика", 500))
        if over:
            runs.append(vector_shapes(ids, over, "Графика на изображении", 60000 + ids.doc_pr))
    for t in lay.tables:
        if t.kind == "stamp":
            continue
        txml, box = table_xml(t, typo, opts)
        runs.append(textbox(ids, box, txml + empty_para(), "Таблица", 1000 + ids.doc_pr))
    for b in lay.blocks:
        first = min(b.lines, key=lambda l: l.baseline)
        size_mm = first.size / MM_TO_PT
        top = first.baseline + opts.baseline_shift_mm - BASELINE_K * size_mm * 1.2
        last = max(b.lines, key=lambda l: l.baseline)
        bottom = last.baseline + typo.descent_mm(last.items[0].span) + 0.5
        x0 = min(l.x0 for l in b.lines)
        x1 = max(l.items[-1].ch.x0 + typo.adv_mm(l.items[-1]) for l in b.lines)
        multi = len(b.lines) > 1
        # Каждая строка — отдельный абзац, поэтому ширина надписи на верстку не влияет; делаем её
        # с запасом до правого края листа, чтобы рендер с чуть другими метриками не перенёс строку.
        box = (x0, top, max(x1 + 2.0, lay.page.width_mm - 3.0), bottom)
        paras, _ = paragraphs_xml(b.lines, box, typo, opts)
        # текст — поверх картинок и графики (в PDF он рисуется последним; белые заливки клеток не закрывают его)
        runs.append(textbox(ids, box, paras, "Текст", 70000 + ids.doc_pr, wrap=multi))
    runs += vertical_text(lay, typo, opts, ids)
    return "".join(runs)


def vertical_text(lay: PageLayout, typo: Typo, opts: DocxOptions, ids: Ids) -> list[str]:
    """Строки, повёрнутые на 90° / 270° (графы «Согласовано», «Инв. № подл.» на поле листа, подписи осей):
    надпись с вертикальным направлением текста на том же месте."""
    out = []
    for ln in lay.page.lines():
        a = ln.angle_deg % 360
        if not (abs(a - 90) < 1 or abs(a - 270) < 1) or not ln.text.strip():
            continue
        runs = "".join(run_xml(s.text, s, typo, 0, opts) for s in ln.spans if s.text)
        para = (f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>'
                f'<w:ind w:left="0" w:right="0"/></w:pPr>{runs}</w:p>')
        x0, y0, x1, y1 = ln.bbox
        box = (x0 - 0.3, y0 - 0.5, x1 + 0.3, y1 + 0.5)
        vert = "vert270" if abs(a - 90) < 1 else "vert"          # 90° — читается снизу вверх
        out.append(textbox(ids, box, para, "Текст", 70000 + ids.doc_pr, wrap=False).replace('vert="horz"', f'vert="{vert}"', 1))
    return out


def section_xml(lay: PageLayout, header_rid: str | None) -> str:
    w, h = tw(lay.page.width_mm), tw(lay.page.height_mm)
    orient = ' w:orient="landscape"' if w > h else ""
    hdr = f'<w:headerReference w:type="default" r:id="{header_rid}"/>' if header_rid else ""
    return (f'<w:sectPr>{hdr}<w:type w:val="nextPage"/><w:pgSz w:w="{w}" w:h="{h}"{orient}/>'
            f'<w:pgMar w:top="0" w:right="0" w:bottom="0" w:left="0" w:header="0" w:footer="0" w:gutter="0"/>'
            f'<w:cols w:space="0"/><w:docGrid w:linePitch="1"/></w:sectPr>')


def anchor_para(runs: str, sect: str = "") -> str:
    # порядок по схеме OOXML: spacing → rPr → sectPr (Word иначе считает файл повреждённым)
    return (f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="20" w:lineRule="exact"/>'
            f'<w:rPr><w:sz w:val="2"/></w:rPr>{sect}</w:pPr>{runs}</w:p>')


STYLES = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles {NS}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial" w:eastAsia="Arial"/>
<w:sz w:val="20"/><w:szCs w:val="20"/><w:lang w:val="ru-RU"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/>
<w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="0" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/><w:right w:w="0" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>
</w:styles>'''

SETTINGS = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:settings {NS}><w:defaultTabStop w:val="709"/><w:autoHyphenation w:val="false"/><w:characterSpacingControl w:val="doNotCompress"/>
<w:compat><w:doNotExpandShiftReturn/><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat>
</w:settings>'''


def write_docx(layouts: list[PageLayout], choices: dict[str, FontChoice], pdf_path: str, out_path: Path,
               opts: DocxOptions | None = None) -> Path:
    opts = opts or DocxOptions()
    typo = Typo(choices)
    ids = Ids()
    pkg = Package()
    doc = pymupdf.open(pdf_path)
    body = []
    for n, lay in enumerate(layouts):
        header_rid = None
        global _K
        _K = page_scale(lay.page.width_mm, lay.page.height_mm)
        has_fixed = bool(lay.fixed_paths or lay.stamps)
        if opts.stamp_mode == "header" and has_fixed:
            hname = f"header{len(pkg.headers) + 1}.xml"
            hrels: list = []
            hxml = page_content(lay, typo, opts, ids, pkg, doc, hrels, fixed_part=True)
            pkg.headers[hname] = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                  f'<w:hdr {NS}>{anchor_para(hxml)}</w:hdr>', hrels)
            header_rid = f"rIdHdr{len(pkg.headers)}"
            pkg.doc_rels.append((header_rid, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header",
                                 hname))
        runs = page_content(lay, typo, opts, ids, pkg, doc, pkg.doc_rels, fixed_part=False)
        sect = section_xml(lay, header_rid)
        if n < len(layouts) - 1:
            body.append(anchor_para(runs, sect))
        else:
            body.append(anchor_para(runs))
            last_sect = sect
    if not layouts:
        raise ValueError("нет страниц")
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:document {NS}><w:body>{"".join(body)}{last_sect}</w:body></w:document>')

    rels_doc = ['<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>',
                '<Relationship Id="rIdSettings" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>']
    rels_doc += [f'<Relationship Id="{rid}" Type="{t}" Target="{tg}"/>' for rid, t, tg in pkg.doc_rels]
    ct_over = ['<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>',
               '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>',
               '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>',
               '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>']
    ct_over += [f'<Override PartName="/word/{h}" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
                for h in pkg.headers]
    content_types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Default Extension="png" ContentType="image/png"/>'
                     '<Default Extension="jpeg" ContentType="image/jpeg"/>' + "".join(ct_over) + "</Types>")
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                 '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                 '</Relationships>')
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>' + esc(Path(pdf_path).stem) +
            '</dc:title><dc:creator>docconv</dc:creator></cp:coreProperties>')

    def rels_xml(items):
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                + "".join(items) + "</Relationships>")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("docProps/core.xml", core)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", STYLES)
        z.writestr("word/settings.xml", SETTINGS)
        z.writestr("word/_rels/document.xml.rels", rels_xml(rels_doc))
        for name, (xml, hrels) in pkg.headers.items():
            z.writestr(f"word/{name}", xml)
            if hrels:
                z.writestr(f"word/_rels/{name}.rels",
                           rels_xml(f'<Relationship Id="{rid}" Type="{t}" Target="{tg}"/>' for rid, t, tg in hrels))
        for name, data in pkg.media.items():
            z.writestr(f"word/media/{name}", data)
    return out_path
