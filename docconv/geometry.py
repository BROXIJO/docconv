"""Геометрические утилиты: нормализация и слияние отрезков."""
from __future__ import annotations

from .model import Segment


def merge_segments(segs: list[Segment], pos_tol: float = 0.25, gap_tol: float = 0.5,
                   width_tol: float = 0.1) -> list[Segment]:
    """Сливает коллинеарные горизонтальные/вертикальные отрезки.

    PDF часто рисует одну линию таблицы кусками (по ячейкам) или дважды.
    pos_tol — допуск по координате линии, gap_tol — допустимый разрыв между кусками (мм).
    Наклонные отрезки возвращаются без изменений.
    """
    out: list[Segment] = [s for s in segs if s.orient == "D"]
    for orient in ("H", "V"):
        group = [s for s in segs if s.orient == orient]
        # (позиция линии, начало, конец, отрезок)
        recs = []
        for s in group:
            if orient == "H":
                recs.append(((s.y0 + s.y1) / 2, min(s.x0, s.x1), max(s.x0, s.x1), s))
            else:
                recs.append(((s.x0 + s.x1) / 2, min(s.y0, s.y1), max(s.y0, s.y1), s))
        recs.sort(key=lambda r: r[0])
        # кластеры по позиции
        clusters: list[list] = []
        for r in recs:
            if clusters and abs(r[0] - clusters[-1][-1][0]) <= pos_tol:
                clusters[-1].append(r)
            else:
                clusters.append([r])
        for cl in clusters:
            # Сливаем только линии одного типа (сплошная/штриховая) и одной толщины:
            # в штампах тонкая и основная линии часто стыкуются на одной прямой.
            kinds = sorted({(r[3].dashed, round(r[3].width_mm / width_tol)) for r in cl})
            for dashed, wkey in kinds:
                part = sorted((r for r in cl if r[3].dashed == dashed
                               and round(r[3].width_mm / width_tol) == wkey), key=lambda r: r[1])
                cur = None
                for pos, a, b, s in part:
                    if cur and a <= cur["b"] + gap_tol:
                        cur["b"] = max(cur["b"], b)
                        cur["pos"].append((pos, b - a))
                        cur["w"] = max(cur["w"], s.width_mm)
                    else:
                        if cur:
                            out.append(_emit(orient, cur))
                        cur = {"a": a, "b": b, "pos": [(pos, b - a)], "w": s.width_mm,
                               "color": s.color, "dashed": dashed, "fill": s.from_fill}
                if cur:
                    out.append(_emit(orient, cur))
    return out


def _emit(orient: str, cur: dict) -> Segment:
    total = sum(l for _, l in cur["pos"]) or 1.0
    pos = sum(p * l for p, l in cur["pos"]) / total  # средневзвешенная по длине позиция
    if orient == "H":
        return Segment(cur["a"], pos, cur["b"], pos, cur["w"], cur["color"], "H", cur["dashed"], cur["fill"])
    return Segment(pos, cur["a"], pos, cur["b"], cur["w"], cur["color"], "V", cur["dashed"], cur["fill"])


def box_area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def box_intersection(a, b) -> float:
    return box_area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))
