"""Оформление при сохранении: водяной знак, колонтитулы, номера страниц, Bates-нумерация.

marks = {
  "watermark": {"text", "size", "color", "opacity", "angle", "font", "bold", "behind"},
  "header": {"left", "center", "right"}, "footer": {"left", "center", "right"},
  "font": "Arial", "size": 10, "color": "#333333", "margin": 12 (мм от края листа),
  "skip_first": 0 (сколько первых страниц не оформлять), "start": 1 (первый номер),
  "bates": {"prefix": "ДЕЛО-", "digits": 6, "start": 1, "suffix": ""},
  "pages": "all" | "odd" | "even"
}
Подстановки в колонтитулах: {n} — номер страницы, {N} — всего страниц, {bates} — Bates-номер,
{date} — дата сохранения, {file} — имя документа.

Всё рисуется в системе координат видимой страницы (с учётом поворота) — колонтитул на повёрнутой
странице стоит там, где его видит читатель.
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Optional

import pymupdf

from .edits import _font_obj, _rgb, font_file, use_font

MM = 72 / 25.4


def _active(marks: Optional[dict]) -> bool:
    if not marks:
        return False
    wm = (marks.get("watermark") or {}).get("text", "").strip()
    hf = any((marks.get(k) or {}).get(s, "").strip() for k in ("header", "footer") for s in ("left", "center", "right"))
    return bool(wm or hf)


def bates_number(marks: dict, k: int) -> str:
    b = marks.get("bates") or {}
    n = int(b.get("start", 1)) + k
    return f"{b.get('prefix', '')}{n:0{int(b.get('digits', 6))}d}{b.get('suffix', '')}"


def _fill(tpl: str, ctx: dict) -> str:
    out = tpl
    for k, v in ctx.items():
        out = out.replace("{" + k + "}", str(v))
    return out


def layout(marks: dict, w: float, h: float, ctx: dict) -> list[dict]:
    """Строки оформления одной страницы: [{text, x, y (базовая линия), size, font_path, color, opacity, angle, cx, cy}].
    Общая с интерфейсом схема: базовая линия верхнего колонтитула = поле + кегль·0,8, нижнего = высота − поле."""
    items = []
    font = marks.get("font") or "Arial"
    size = float(marks.get("size") or 10)
    color = marks.get("color") or "#333333"
    margin = float(marks.get("margin", 12)) * MM
    path, _, _ = font_file(font, False, False)
    f = _font_obj(path)
    for key, base in (("header", margin + size * 0.8), ("footer", h - margin)):
        slots = marks.get(key) or {}
        for slot in ("left", "center", "right"):
            tpl = (slots.get(slot) or "").strip()
            if not tpl:
                continue
            text = _fill(tpl, ctx)
            tw = f.text_length(text, fontsize=size)
            x = margin if slot == "left" else (w - tw) / 2 if slot == "center" else w - margin - tw
            items.append({"text": text, "x": x, "y": base, "size": size, "path": path, "color": color, "opacity": 1.0,
                          "angle": 0, "kind": key})
    wm = marks.get("watermark") or {}
    if (wm.get("text") or "").strip():
        text = _fill(wm["text"].strip(), ctx)
        wpath, _, _ = font_file(wm.get("font") or "Arial", bool(wm.get("bold", True)), False)
        wf = _font_obj(wpath)
        angle = float(wm.get("angle", 45))
        size_w = float(wm.get("size") or 0)
        if size_w <= 0:                                           # по умолчанию — на 70 % диагонали/ширины
            span = math.hypot(w, h) if abs(angle) > 1 else w
            size_w = min(span * 0.7 / max(1e-6, wf.text_length(text, fontsize=1)), h * 0.25)
        tw = wf.text_length(text, fontsize=size_w)
        cx, cy = w / 2, h / 2
        items.append({"text": text, "x": cx - tw / 2, "y": cy + size_w * 0.35, "size": round(size_w, 2), "path": wpath,
                      "color": wm.get("color") or "#c0392b", "opacity": float(wm.get("opacity", 0.18)),
                      "angle": angle, "cx": cx, "cy": cy, "kind": "watermark", "behind": bool(wm.get("behind"))})
    return items


def apply_marks(doc: pymupdf.Document, marks: dict, title: str = "", first: int = 0,
                total: Optional[int] = None, bates_offset: int = 0) -> int:
    """Оформление страниц документа. first/total — для предпросмотра одной страницы."""
    if not _active(marks):
        return 0
    total = total or doc.page_count
    skip = int(marks.get("skip_first", 0))
    start = int(marks.get("start", 1))
    which = marks.get("pages", "all")
    today = dt.date.today().strftime("%d.%m.%Y")
    done = 0
    for k, page in enumerate(doc):
        num = first + k                                           # номер страницы в итоговом документе (с 0)
        if num < skip or (which == "odd" and num % 2) or (which == "even" and not num % 2):
            continue
        ctx = {"n": start + num - skip, "N": total - skip + start - 1, "bates": bates_number(marks, bates_offset + num - skip),
               "date": today, "file": title}
        w, h = page.rect.width, page.rect.height
        items = layout(marks, w, h, ctx)
        if not items:
            continue
        derot = page.derotation_matrix if page.rotation else None

        def pt(x, y):
            p = pymupdf.Point(x, y)
            return p * derot if derot else p
        for it in items:
            # insert_text с rotate=поворот страницы пишет текст «прямо» для читателя; morph — наклон знака
            morph = (pt(it["cx"], it["cy"]), pymupdf.Matrix(it["angle"])) if it["angle"] else None
            fp = use_font(it["path"])
            page.insert_text(pt(it["x"], it["y"]), it["text"], fontsize=it["size"], fontname=_fname(fp),
                             fontfile=fp, color=_rgb(it["color"]), fill_opacity=it["opacity"],
                             rotate=page.rotation, morph=morph, overlay=not it.get("behind"))
        done += 1
    return done


_names: dict[str, str] = {}


def _fname(path: str) -> str:
    return _names.setdefault(path, f"DM{len(_names)}")
