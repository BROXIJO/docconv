"""Анализ макета страницы по геометрии.

Из «сырой» модели (символы, отрезки, пути, изображения) строит объекты:
  • рамку листа (FrameL) — замкнутый прямоугольник у краёв страницы;
  • таблицы и штамп (TableL) — по сетке линий, с объединёнными ячейками;
  • текстовые блоки (BlockL) вне таблиц — строки с общей левой границей и шагом;
  • слои изображений с классом (печать, подпись, логотип, фон скана);
  • оставшуюся векторную графику (пути без линий, ушедших в таблицы и рамку).
Ничего не «угадывается по смыслу»: всё определяется координатами.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .geometry import box_area, box_intersection, merge_segments
from .model import Char, ImageItem, PageModel, Segment, TextSpan, VectorPath

TOL = 0.6          # мм, допуск стыковки линий
GRID_TOL = 0.35    # мм, кластеризация координат сетки


# ============================================================ текстовые примитивы
@dataclass
class LChar:
    ch: Char
    span: TextSpan

    @property
    def cx(self) -> float:
        return (self.ch.bbox[0] + self.ch.bbox[2]) / 2


@dataclass
class LLine:
    items: list[LChar]
    baseline: float

    @property
    def text(self) -> str:
        return "".join(i.ch.c for i in self.items)

    @property
    def x0(self) -> float:
        return self.items[0].ch.x0

    @property
    def x1(self) -> float:
        return max(i.ch.bbox[2] for i in self.items)

    @property
    def size(self) -> float:
        return max(i.span.size_pt for i in self.items)

    @property
    def bbox(self):
        return (self.x0, min(i.ch.bbox[1] for i in self.items),
                self.x1, max(i.ch.bbox[3] for i in self.items))

    def strip(self) -> "LLine | None":
        items = self.items
        while items and items[0].ch.c.isspace():
            items = items[1:]
        while items and items[-1].ch.c.isspace():
            items = items[:-1]
        return LLine(items, self.baseline) if items else None


def page_lines(pm: PageModel) -> list[LLine]:
    out = []
    for ln in pm.lines():
        items = [LChar(c, sp) for sp in ln.spans for c in sp.chars]
        if items and abs(ln.angle_deg) < 0.5:
            out.append(LLine(items, ln.baseline))
    return out


# ============================================================ объекты макета
@dataclass
class FrameL:
    box: tuple
    width_mm: float
    color: Optional[str]


@dataclass
class CellL:
    r: int
    c: int
    rs: int
    cs: int
    box: tuple
    lines: list[LLine] = field(default_factory=list)
    borders: dict = field(default_factory=dict)   # side → (толщина мм, цвет) | None
    align: Optional[str] = None                   # ручное выравнивание: left | center | right
    number_format: Optional[str] = None           # ручной формат числа для XLSX ("@" — текст)

    @property
    def text(self) -> str:
        return "\n".join(l.text for l in self.lines)


@dataclass
class TableL:
    box: tuple
    xs: list[float]
    ys: list[float]
    cells: list[CellL]
    kind: str = "table"            # table | stamp
    issues: list[str] = field(default_factory=list)
    locked: bool = False           # штамп заблокирован по умолчанию

    @property
    def n_rows(self):
        return len(self.ys) - 1

    @property
    def n_cols(self):
        return len(self.xs) - 1


@dataclass
class BlockL:
    lines: list[LLine]
    locked: bool = False

    @property
    def box(self):
        bs = [l.bbox for l in self.lines]
        return (min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs))


@dataclass
class ImageL:
    item: ImageItem
    kind: str                       # seal | signature | logo | picture | scan_background | scan_color_layer
    png: Optional[bytes] = None     # готовые данные (для слоёв, созданных из скана)
    locked: bool = False            # печати и подписи заблокированы по умолчанию


@dataclass
class PageLayout:
    page: PageModel
    frame: Optional[FrameL] = None
    tables: list[TableL] = field(default_factory=list)
    blocks: list[BlockL] = field(default_factory=list)
    images: list[ImageL] = field(default_factory=list)
    body_paths: list[VectorPath] = field(default_factory=list)    # графика основного слоя
    fixed_paths: list[VectorPath] = field(default_factory=list)   # графика рамки (заблокированный слой)
    issues: list[str] = field(default_factory=list)

    @property
    def stamps(self):
        return [t for t in self.tables if t.kind == "stamp"]


# ============================================================ рамка
def detect_frame(segs: list[Segment], W: float, H: float) -> tuple[Optional[FrameL], list[Segment]]:
    hs = [s for s in segs if s.orient == "H" and not s.dashed and s.length >= 0.5 * W]
    vs = [s for s in segs if s.orient == "V" and not s.dashed and s.length >= 0.5 * H]
    top = [s for s in hs if s.y0 < 40]
    bot = [s for s in hs if s.y0 > H - 40]
    lef = [s for s in vs if s.x0 < 45]
    rig = [s for s in vs if s.x0 > W - 40]
    if not (top and bot and lef and rig):
        return None, []
    t, b = min(top, key=lambda s: s.y0), max(bot, key=lambda s: s.y0)
    l, r = min(lef, key=lambda s: s.x0), max(rig, key=lambda s: s.x0)
    box = (l.x0, t.y0, r.x0, b.y0)
    ok = (abs(t.x0 - box[0]) < 1.5 and abs(t.x1 - box[2]) < 1.5 and abs(b.x0 - box[0]) < 1.5
          and abs(b.x1 - box[2]) < 1.5 and abs(l.y0 - box[1]) < 1.5 and abs(l.y1 - box[3]) < 1.5
          and abs(r.y0 - box[1]) < 1.5 and abs(r.y1 - box[3]) < 1.5)
    if not ok:
        return None, []
    w = max(s.width_mm for s in (t, b, l, r))
    return FrameL(box, w, t.color), [t, b, l, r]


# ============================================================ таблицы
class _DSU:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def _touch(h: Segment, v: Segment, tol=TOL) -> bool:
    return (h.x0 - tol <= v.x0 <= h.x1 + tol) and (v.y0 - tol <= h.y0 <= v.y1 + tol)


def _cluster(vals: list[float], tol=GRID_TOL) -> list[float]:
    vals = sorted(vals)
    out: list[list[float]] = []
    for v in vals:
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [round(sum(g) / len(g), 3) for g in out]


def _covered(segs: list[Segment], orient: str, pos: float, a: float, b: float, frac=0.8):
    """Покрыт ли отрезок [a, b] на линии pos; возвращает (толщина, цвет) или None."""
    best = 0.0
    style = None
    for s in segs:
        if s.orient != orient:
            continue
        sp, sa, sb = (s.y0, s.x0, s.x1) if orient == "H" else (s.x0, s.y0, s.y1)
        if abs(sp - pos) > GRID_TOL + 0.1:
            continue
        ov = min(b, sb) - max(a, sa)
        if ov > 0:
            best += ov
            if style is None or s.width_mm > style[0]:
                style = (s.width_mm, s.color)
    return style if best >= frac * (b - a) else None


def detect_tables(segs: list[Segment], frame: Optional[FrameL], frame_segs: list[Segment],
                  pm: PageModel) -> tuple[list[TableL], list[Segment]]:
    cand = [s for s in segs if s.orient in "HV" and not s.dashed and s not in frame_segs]
    n = len(cand)
    dsu = _DSU(n)
    for i in range(n):
        for j in range(i + 1, n):
            a, b = cand[i], cand[j]
            if a.orient != b.orient:
                h, v = (a, b) if a.orient == "H" else (b, a)
                if _touch(h, v):
                    dsu.union(i, j)
    comps: dict[int, list[Segment]] = {}
    for i in range(n):
        comps.setdefault(dsu.find(i), []).append(cand[i])

    curves = [p for p in pm.paths if any(it[0] == "c" for it in p.items)]
    diag = [s for s in pm.segments if s.orient == "D"]
    tables, used = [], []
    for comp in comps.values():
        hs = [s for s in comp if s.orient == "H"]
        vs = [s for s in comp if s.orient == "V"]
        if len(hs) + len(vs) < 3:
            continue
        x0 = min(min(s.x0 for s in comp), min(s.x1 for s in comp))
        x1 = max(max(s.x0 for s in comp), max(s.x1 for s in comp))
        y0 = min(min(s.y0 for s in comp), min(s.y1 for s in comp))
        y1 = max(max(s.y0 for s in comp), max(s.y1 for s in comp))
        grid = list(comp)
        touches_frame = False
        if frame:
            fx0, fy0, fx1, fy1 = frame.box
            fw, fc = frame.width_mm, frame.color
            # линии рамки служат внешними границами примыкающей сетки (штампа)
            if abs(x0 - fx0) < TOL:
                grid.append(Segment(fx0, y0, fx0, y1, fw, fc, "V")); touches_frame = True
            if abs(x1 - fx1) < TOL:
                grid.append(Segment(fx1, y0, fx1, y1, fw, fc, "V")); touches_frame = True
            if abs(y0 - fy0) < TOL:
                grid.append(Segment(x0, fy0, x1, fy0, fw, fc, "H")); touches_frame = True
            if abs(y1 - fy1) < TOL:
                grid.append(Segment(x0, fy1, x1, fy1, fw, fc, "H")); touches_frame = True
        xs = _cluster([s.x0 for s in grid if s.orient == "V"])
        ys = _cluster([s.y0 for s in grid if s.orient == "H"])
        if len(xs) < 2 or len(ys) < 2:
            continue
        box = (xs[0], ys[0], xs[-1], ys[-1])
        if box_area(box) < 25:
            continue
        # внутри есть кривые или наклонные линии — это графика, а не таблица
        if any(box_intersection(p.bbox, box) > 0.5 * max(box_area(p.bbox), 0.01) for p in curves):
            continue
        if any(box[0] < (s.x0 + s.x1) / 2 < box[2] and box[1] < (s.y0 + s.y1) / 2 < box[3] for s in diag):
            continue
        t = _build_grid(xs, ys, grid)
        if t is None:
            continue
        if frame and touches_frame:
            fx0, fy0, fx1, fy1 = frame.box
            if abs(box[2] - fx1) < TOL and abs(box[3] - fy1) < TOL:
                t.kind = "stamp"
        tables.append(t)
        used.extend(grid)
    return tables, used


def _build_grid(xs, ys, segs) -> Optional[TableL]:
    R, C = len(ys) - 1, len(xs) - 1
    dsu = _DSU(R * C)
    idx = lambda r, c: r * C + c  # noqa: E731
    for r in range(R):
        for c in range(C):
            if c + 1 < C and not _covered(segs, "V", xs[c + 1], ys[r], ys[r + 1]):
                dsu.union(idx(r, c), idx(r, c + 1))
            if r + 1 < R and not _covered(segs, "H", ys[r + 1], xs[c], xs[c + 1]):
                dsu.union(idx(r, c), idx(r + 1, c))
    groups: dict[int, list[tuple[int, int]]] = {}
    for r in range(R):
        for c in range(C):
            groups.setdefault(dsu.find(idx(r, c)), []).append((r, c))
    cells, issues = [], []
    for g in groups.values():
        rs_ = [p[0] for p in g]
        cs_ = [p[1] for p in g]
        r0, r1, c0, c1 = min(rs_), max(rs_), min(cs_), max(cs_)
        if len(g) != (r1 - r0 + 1) * (c1 - c0 + 1):
            issues.append(f"непрямоугольная область ячеек (строки {r0 + 1}–{r1 + 1}, столбцы {c0 + 1}–{c1 + 1}) "
                          f"разбита на прямоугольники")
            # грубое разбиение: каждая элементарная ячейка отдельно
            for (r, c) in g:
                cells.append(_cell(r, c, 1, 1, xs, ys, segs))
            continue
        cells.append(_cell(r0, c0, r1 - r0 + 1, c1 - c0 + 1, xs, ys, segs))
    if len(cells) < 2:
        return None
    cells.sort(key=lambda c: (c.r, c.c))
    return TableL((xs[0], ys[0], xs[-1], ys[-1]), xs, ys, cells, issues=issues)


def _cell(r, c, rs, cs, xs, ys, segs) -> CellL:
    box = (xs[c], ys[r], xs[c + cs], ys[r + rs])
    borders = {
        "top": _covered(segs, "H", box[1], box[0], box[2], 0.6),
        "bottom": _covered(segs, "H", box[3], box[0], box[2], 0.6),
        "left": _covered(segs, "V", box[0], box[1], box[3], 0.6),
        "right": _covered(segs, "V", box[2], box[1], box[3], 0.6),
    }
    return CellL(r, c, rs, cs, box, borders=borders)


def assign_text(tables: list[TableL], lines: list[LLine]) -> list[LLine]:
    """Раскладывает символы строк по ячейкам; возвращает куски строк вне таблиц."""
    outside: list[LLine] = []
    for ln in lines:
        rest: list[LChar] = []
        per_cell: dict[int, list[LChar]] = {}
        cell_of: dict[int, CellL] = {}
        for it in ln.items:
            cx, cy = it.cx, ln.baseline - 0.3
            hit = None
            for t in tables:
                b = t.box
                if b[0] <= cx <= b[2] and b[1] <= cy <= b[3]:
                    for cell in t.cells:
                        cb = cell.box
                        if cb[0] <= cx <= cb[2] and cb[1] <= cy <= cb[3]:
                            hit = cell
                            break
                    if hit:
                        break
            if hit is None:
                if per_cell and rest and rest[-1] is not None:
                    pass
                rest.append(it)
            else:
                per_cell.setdefault(id(hit), []).append(it)
                cell_of[id(hit)] = hit
        for k, items in per_cell.items():
            piece = LLine(items, ln.baseline).strip()
            if piece:
                cell_of[k].lines.append(piece)
        if rest:
            # строку вне таблиц режем по большим разрывам, возникшим после изъятия ячеек
            chunk = [rest[0]]
            for a, b in zip(rest, rest[1:]):
                if b.ch.x0 - a.ch.bbox[2] > 15:
                    p = LLine(chunk, ln.baseline).strip()
                    if p:
                        outside.append(p)
                    chunk = []
                chunk.append(b)
            p = LLine(chunk, ln.baseline).strip()
            if p:
                outside.append(p)
    for t in tables:
        for cell in t.cells:
            cell.lines.sort(key=lambda l: (round(l.baseline, 1), l.x0))
            # текст, вылезающий за ячейку, — признак спорной таблицы
            for l in cell.lines:
                if l.x0 < cell.box[0] - 0.5 or l.x1 > cell.box[2] + 1.0:
                    t.issues.append(f"текст «{l.text[:30]}» выходит за границы ячейки "
                                    f"(строка {cell.r + 1}, столбец {cell.c + 1})")
    return outside


# ============================================================ текстовые блоки
def group_blocks(lines: list[LLine]) -> list[BlockL]:
    lines = sorted(lines, key=lambda l: (l.baseline, l.x0))
    blocks: list[BlockL] = []
    open_blocks: list[BlockL] = []
    for ln in lines:
        placed = False
        for b in open_blocks:
            last = b.lines[-1]
            gap = ln.baseline - last.baseline
            if abs(ln.size - last.size) > 0.6 or gap <= 0 or gap > last.size * 0.3528 * 2.2:
                continue
            if len(b.lines) >= 2:
                pitch = b.lines[-1].baseline - b.lines[-2].baseline
                if abs(gap - pitch) > 0.4:
                    continue
            left = min(l.x0 for l in b.lines[1:]) if len(b.lines) > 1 else None
            if left is not None:
                same_left = abs(ln.x0 - left) < 0.8
            else:
                # вторая строка: та же левая граница или первая строка с абзацным отступом
                same_left = abs(ln.x0 - last.x0) < 0.8 or 0 < last.x0 - ln.x0 < 20
            if not same_left:
                continue
            b.lines.append(ln)
            placed = True
            break
        if not placed:
            nb = BlockL([ln])
            blocks.append(nb)
            open_blocks.append(nb)
        # закрываем блоки, которые остались далеко выше
        open_blocks = [b for b in open_blocks if ln.baseline - b.lines[-1].baseline < 25]
    # блок со «смешанными» левыми краями (центрированный текст) — по строке
    out = []
    for b in blocks:
        out.append(b)
    return out


# ============================================================ изображения
def classify_images(pm: PageModel) -> list[ImageL]:
    out = []
    page_area = pm.width_mm * pm.height_mm
    for im in pm.images:
        b = im.bbox
        w, h = b[2] - b[0], b[3] - b[1]
        if box_area(b) > 0.8 * page_area:
            kind = "scan_background"
        elif im.has_alpha and w < 90 and h < 90:
            ar = w / max(h, 0.1)
            kind = "seal" if 0.75 < ar < 1.33 else "signature" if ar > 1.6 else "logo"
        else:
            kind = "picture"
        out.append(ImageL(im, kind))
    return out


# ============================================================ графика
class SegIndex:
    """Отрезки таблиц/рамки по направлению и положению (корзины по 1 мм): проверка «отрезок лежит на
    линии таблицы» без перебора всех линий — на чертежах с сотнями тысяч линий перебор шёл минутами."""

    def __init__(self, segs: list[Segment]):
        self.b: dict = {}
        for sg in segs:
            pos, a, b = (sg.y0, sg.x0, sg.x1) if sg.orient == "H" else (sg.x0, sg.y0, sg.y1)
            self.b.setdefault((sg.orient, int(pos // 1)), []).append((pos, a, b))

    def covered(self, x0, y0, x1, y1, tol=0.4) -> bool:
        if abs(y0 - y1) < 0.05:
            o, p, a, b = "H", y0, min(x0, x1), max(x0, x1)
        elif abs(x0 - x1) < 0.05:
            o, p, a, b = "V", x0, min(y0, y1), max(y0, y1)
        else:
            return False
        k = int(p // 1)
        for kk in (k - 1, k, k + 1):
            for sp, sa, sb in self.b.get((o, kk), ()):
                if abs(sp - p) <= tol and sa - tol <= a and b <= sb + tol:
                    return True
        return False


def _seg_covered(used: list[Segment], x0, y0, x1, y1, tol=0.4) -> bool:
    return SegIndex(used).covered(x0, y0, x1, y1, tol)


def split_paths(pm: PageModel, table_segs: list[Segment], frame_segs: list[Segment]):
    """Убирает из путей линии, ушедшие в таблицы; линии рамки — в отдельный слой."""
    body, fixed = [], []
    tables, frames = SegIndex(table_segs), SegIndex(frame_segs)
    by_path: dict = {}
    for sg in pm.segments:
        by_path.setdefault(sg.path_index, []).append(sg)
    for vp in pm.paths:
        if not vp.stroke:
            # тонкие залитые прямоугольники-линии таблиц
            segs = by_path.get(vp.index, [])
            if segs and all(tables.covered(s.x0, s.y0, s.x1, s.y1) for s in segs):
                continue
            body.append(vp)
            continue
        keep, frame_items = [], []
        for it in vp.items:
            op = it[0]
            edges = []
            if op == "l":
                edges = [tuple(it[1:5])]
            elif op == "re":
                x0, y0, x1, y1 = it[1:5]
                edges = [(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)]
            elif op == "qu":
                p = list(zip(it[1::2], it[2::2]))
                edges = [(*p[i], *p[(i + 1) % 4]) for i in range(4)]
            if not edges:
                keep.append(it)
                continue
            rest = []
            for e in edges:
                if frames.covered(*e):
                    frame_items.append(["l", *e])
                elif not tables.covered(*e):
                    rest.append(e)
            if op != "l" and len(rest) == len(edges):
                keep.append(it)          # прямоугольник целиком остаётся как есть
            else:
                keep.extend(["l", *e] for e in rest)
        if keep:
            body.append(_clone(vp, keep))
        if frame_items:
            fixed.append(_clone(vp, frame_items))
    return body, fixed


def _clone(vp: VectorPath, items) -> VectorPath:
    return VectorPath(vp.index, vp.bbox, items, vp.stroke, vp.fill, vp.width_mm, vp.dashes,
                      vp.closed and len(items) == len(vp.items), vp.even_odd,
                      vp.stroke_opacity, vp.fill_opacity, vp.seqno)


# ============================================================ всё вместе
def analyze_page(pm: PageModel) -> PageLayout:
    lay = PageLayout(pm)
    merged = merge_segments(pm.segments)
    frame, frame_segs = detect_frame(merged, pm.width_mm, pm.height_mm)
    lay.frame = frame
    tables, table_segs = detect_tables(merged, frame, frame_segs, pm)
    lay.tables = tables
    outside = assign_text(tables, page_lines(pm))
    lay.blocks = group_blocks(outside)
    lay.images = classify_images(pm)
    for t in tables:
        t.locked = t.kind == "stamp"
    for im in lay.images:
        im.locked = im.kind in ("seal", "signature", "logo", "scan_background")
    lay.body_paths, lay.fixed_paths = split_paths(pm, table_segs, frame_segs)
    for t in tables:
        for msg in t.issues:
            lay.issues.append(f"Спорная таблица ({'штамп' if t.kind == 'stamp' else 'таблица'} "
                              f"{t.n_rows}×{t.n_cols}): {msg}")
    return lay
