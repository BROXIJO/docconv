"""Правки содержимого страниц: текст, объекты, аннотации, подписи.

Правки хранятся в ссылке на страницу (`page["edits"]`) и применяются при сборке PDF, поэтому
отмена, перестановка, дублирование и разбиение работают с ними так же, как со страницами.
Координаты — пункты PDF в системе видимой страницы исходного файла (начало — левый верхний угол,
как в PyMuPDF `page.rect`), без учёта поворота, заданного в редакторе.

Типы правок:
  text       {rect, text, font, size, color, bold, italic, align, opacity}   — новый текст (в содержимое)
  textedit   {rect, origin, text, orig, font, size, color, bold, italic}      — замена существующей строки
  image      {rect, data: "data:image/png;base64,…", opacity}                  — изображение / подпись
  imgedit    {xref, from, rect | null}                                         — перенос/удаление картинки файла
  whiteout   {rect, fill}                                                      — замазка
  rect, ellipse {rect, stroke, fill, width, opacity}                           — аннотации-фигуры
  line, arrow   {points: [[x,y],[x,y]], stroke, width, opacity}
  ink           {paths: [[[x,y],…],…], stroke, width, opacity}
  highlight, underline, strike {rects: [[x0,y0,x1,y1],…], color, opacity}     — разметка текста
  note          {rect, text, color}                                            — заметка

Раскладка текста (общая с интерфейсом, чтобы редактор и PDF совпадали):
  строки переносятся по словам жадно, ширина — по метрикам того же файла шрифта без кернинга;
  базовая линия строки i = верх рамки + 0,9·кегль + i·1,25·кегль.
"""
from __future__ import annotations

import base64
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

import pymupdf

from ..fonts import FontIndex, split_pdf_name

LINE_K = 1.25            # межстрочный интервал в кеглях
ASC_K = 0.9              # первая базовая линия от верха рамки
FONTS_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
ANNOT_TYPES = {"rect", "ellipse", "line", "arrow", "ink", "highlight", "underline", "strike", "note"}


# ====================================================================== шрифты
@lru_cache(maxsize=256)
def font_file(family: str, bold: bool = False, italic: bool = False) -> tuple[str, str, bool]:
    """Файл шрифта для семейства (только TTF/OTF — .ttc PyMuPDF вставляет первым шрифтом коллекции).
    Возвращает (путь, семейство, найдено_точно)."""
    idx = FontIndex.get()
    face = idx.face_by_family(family, bold, italic)
    if face and face.index == 0 and not face.path.lower().endswith(".ttc"):
        return face.path, face.family, True
    low = family.lower()
    fallback = "Times New Roman" if any(k in low for k in ("times", "serif", "roman", "cambria", "georgia")) and "sans" not in low \
        else "Courier New" if any(k in low for k in ("courier", "mono", "consol")) else "Arial"
    face = idx.face_by_family(fallback, bold, italic)
    if face:
        return face.path, face.family, False
    return str(FONTS_DIR / "arial.ttf"), "Arial", False


@lru_cache(maxsize=64)
def _font_obj(path: str) -> pymupdf.Font:
    return pymupdf.Font(fontfile=path)


_RANGES = [(0x20, 0x250), (0x370, 0x400), (0x400, 0x530), (0x2000, 0x2070), (0x20A0, 0x20C0), (0x2100, 0x2200)]


def font_metrics(family: str, bold: bool = False, italic: bool = False) -> dict:
    """Ширины знаков шрифта (в долях кегля) — интерфейс считает переносы и ширину строк
    по тем же числам, что и сборка PDF (браузер на Windows даёт ширины с погрешностью ~0,5 %)."""
    path, fam, exact = font_file(family, bold, italic)
    f = _font_obj(path)
    adv = {}
    for a, b in _RANGES:
        for cp in range(a, b):
            if f.has_glyph(cp):
                adv[cp] = round(f.glyph_advance(cp), 5)
    return {"family": fam, "exact": exact, "adv": adv, "default": round(f.glyph_advance(0x20) or 0.5, 5)}


def text_width(text: str, path: str, size: float) -> float:
    return _font_obj(path).text_length(text, fontsize=size)


def wrap(text: str, path: str, size: float, width: float) -> list[str]:
    """Жадный перенос по словам (тот же алгоритм — в studio/renderer/js/edits.js)."""
    lines = []
    for para in text.replace("\r\n", "\n").split("\n"):
        words = para.split(" ")
        cur = ""
        for w in words:
            cand = w if cur == "" else cur + " " + w
            if cur != "" and text_width(cand, path, size) > width + 0.01:
                lines.append(cur)
                cur = w
            else:
                cur = cand
        lines.append(cur)
    return lines


def _rgb(c, default=(0, 0, 0)):
    if not c:
        return default
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))


# ====================================================================== объекты страницы
def _css_family(span_font: str, flags: int) -> tuple[str, str, bool, bool, bool]:
    fam, bold, italic = split_pdf_name(span_font)
    bold = bold or bool(flags & 16)
    italic = italic or bool(flags & 2)
    idx = FontIndex.get()
    face = idx.find(fam, bold, italic) if fam else None
    if face:
        path, family, exact = font_file(face.family, bold, italic)
        return family, path, bold, italic, exact and family == face.family
    hint = "Times" if flags & 4 else "Courier" if flags & 8 else "Arial"
    path, family, _ = font_file(hint, bold, italic)
    return family, path, bold, italic, False


def page_objects(src: str, index: int) -> dict:
    """Текст (строки одного шрифта), слова и изображения страницы — для инструментов правки."""
    doc = pymupdf.open(src)
    try:
        page = doc[index]
        # извлечение текста даёт координаты неповёрнутой страницы — переводим в видимые (как в pdf.js)
        m = page.rotation_matrix if page.rotation else None

        def vr(b):
            return list((pymupdf.Rect(b) * m).normalize()) if m else list(b)

        def vp(p):
            return list(pymupdf.Point(p) * m) if m else list(p)

        def vdir(dv):
            if not m:
                return tuple(dv)
            q = pymupdf.Point(dv) * pymupdf.Matrix(m.a, m.b, m.c, m.d, 0, 0)
            return (round(q.x, 3) + 0.0, round(q.y, 3) + 0.0)
        d = page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
        spans = []
        for b in d["blocks"]:
            for ln in b.get("lines", []):
                if vdir(ln["dir"]) != (1.0, 0.0):             # повёрнутый текст пока не правится
                    continue
                cur = None
                for s in ln["spans"]:
                    text = s["text"].replace("\xa0", " ")
                    if not text.strip() and cur is None:
                        continue
                    key = (s["font"], round(s["size"], 1), s["color"], s["flags"] & (2 | 16))
                    sb = vr(s["bbox"])
                    if cur and cur["_key"] == key and sb[0] - cur["bbox"][2] < s["size"] * 0.6:
                        cur["text"] += text
                        cur["bbox"][2] = max(cur["bbox"][2], sb[2])
                        cur["bbox"][1] = min(cur["bbox"][1], sb[1])
                        cur["bbox"][3] = max(cur["bbox"][3], sb[3])
                        continue
                    family, path, bold, italic, exact = _css_family(s["font"], s["flags"])
                    cur = {"_key": key, "text": text, "bbox": vr(s["bbox"]), "origin": vp(s["origin"]),
                           "size": round(s["size"], 2), "font": family, "pdf_font": s["font"],
                           "bold": bold, "italic": italic, "exact": exact,
                           "color": "#%06x" % s["color"]}
                    spans.append(cur)
        for s in spans:
            s.pop("_key")
            s["text"] = s["text"].rstrip()
            s["bbox"] = [round(v, 2) for v in s["bbox"]]
            s["origin"] = [round(v, 2) for v in s["origin"]]
        spans = [s for s in spans if s["text"]]
        words = [[*(round(v, 2) for v in vr(w[:4])), w[4].replace("\xa0", " "), f"{w[5]}.{w[6]}"]
                 for w in page.get_text("words")]
        images = []
        for im in page.get_image_info(xrefs=True):
            if im.get("xref"):
                images.append({"xref": im["xref"], "bbox": [round(v, 2) for v in vr(im["bbox"])],
                               "w": im["width"], "h": im["height"]})
        return {"spans": spans, "words": words, "images": images,
                "width": page.rect.width, "height": page.rect.height}
    finally:
        doc.close()


def page_annots(path: str, index: int) -> list[dict]:
    """Аннотации страницы (тип, рамка в видимых координатах, цвет) — для проверки результата."""
    doc = pymupdf.open(path)
    try:
        page = doc[index]
        out = []
        for a in page.annots():
            r = a.rect * page.rotation_matrix if page.rotation else a.rect
            out.append({"type": a.type[1], "rect": [round(v, 2) for v in r.normalize()],
                        "stroke": a.colors.get("stroke"), "content": a.info.get("content", "")})
        return out
    finally:
        doc.close()


def fonts_available(families: list[str]) -> dict:
    """Какие из семейств установлены (для списка шрифтов в интерфейсе)."""
    idx = FontIndex.get()
    have = {f.family.lower() for f in idx.faces}
    return {f: f.lower() in have for f in families}


# ====================================================================== применение правок
def _derot(page: pymupdf.Page):
    m = page.derotation_matrix if page.rotation else None
    def pt(x, y):
        p = pymupdf.Point(x, y)
        return p * m if m else p
    def rect(r):
        rr = pymupdf.Rect(r)
        return (rr * m).normalize() if m else rr
    return pt, rect


def _image_bytes(data: str) -> bytes:
    m = re.match(r"data:[^;]+;base64,(.*)", data, re.S)
    return base64.b64decode(m.group(1) if m else data)


def _xref_pixmap(doc: pymupdf.Document, xref: int):
    """Изображение файла с прозрачностью (SMask) — для переноса на новое место."""
    info = doc.extract_image(xref)
    if info and not info.get("smask") and info.get("ext") in ("jpeg", "jpg", "png") and info.get("colorspace", 3) in (1, 3):
        return {"stream": info["image"]}
    pix = pymupdf.Pixmap(doc, xref)
    if info and info.get("smask"):
        mask = pymupdf.Pixmap(doc, info["smask"])
        pix = pymupdf.Pixmap(pix, mask)
    if pix.colorspace and pix.colorspace.n > 3:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    return {"pixmap": pix}


def _insert_line(page, pt_fn, x, y, text, path, size, color, opacity, fontname):
    page.insert_text(pt_fn(x, y), text, fontsize=size, fontname=fontname, fontfile=path, color=color,
                     fill_opacity=opacity, rotate=page.rotation)


def apply_edits(page: pymupdf.Page, edits: list[dict]):
    if not edits:
        return
    pt, rect = _derot(page)
    doc = page.parent
    texted = [e for e in edits if e["type"] == "textedit"]
    imged = [e for e in edits if e["type"] == "imgedit"            # «перенос на то же место» — ничего не делать
             and not (e.get("rect") and max(abs(a - b) for a, b in zip(e["rect"], e["from"])) < 0.01)]

    # 1) удаление исходного: заменяемый текст (графика и картинки не трогаются) …
    if texted:
        for e in texted:
            x0, y0, x1, y1 = e["rect"]
            oy = e["origin"][1]
            s = float(e.get("orig_size") or e["size"])
            # узкая полоса по середине строки: соседние строки не задеваются
            page.add_redact_annot(rect((x0 + 0.3, oy - 0.55 * s, x1 - 0.3, oy - 0.15 * s)), fill=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    # … и перенесённые/удалённые картинки (текст и графика не трогаются)
    moved = []
    if imged:
        for e in imged:
            if e.get("rect"):
                try:
                    moved.append((e, _xref_pixmap(doc, int(e["xref"]))))
                except Exception:
                    moved.append((e, None))
            x0, y0, x1, y1 = e["from"]
            page.add_redact_annot(rect((x0 + 1, y0 + 1, x1 - 1, y1 - 1)), fill=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                              text=pymupdf.PDF_REDACT_TEXT_NONE)

    # 2) содержимое — в порядке правок (позже добавленное лежит выше)
    fonts: dict[str, str] = {}

    def fname(path):
        if path not in fonts:
            fonts[path] = f"DC{len(fonts)}"
        return fonts[path]

    for e, src in moved:
        if src:
            page.insert_image(rect(e["rect"]), keep_proportion=False, rotate=0, **src)
    for e in edits:
        t = e["type"]
        if t == "whiteout":
            page.draw_rect(rect(e["rect"]), color=None, fill=_rgb(e.get("fill"), (1, 1, 1)), overlay=True)
        elif t == "image":
            page.insert_image(rect(e["rect"]), stream=_image_bytes(e["data"]), keep_proportion=False,
                              overlay=True)
        elif t == "text":
            path, _, _ = font_file(e.get("font") or "Arial", bool(e.get("bold")), bool(e.get("italic")))
            size = float(e.get("size") or 12)
            x0, y0, x1, y1 = e["rect"]
            lines = wrap(e.get("text", ""), path, size, x1 - x0)
            align = int(e.get("align") or 0)
            for i, ln in enumerate(lines):
                if not ln:
                    continue
                w = text_width(ln, path, size)
                x = x0 if align == 0 else (x0 + (x1 - x0 - w) / 2 if align == 1 else x1 - w)
                _insert_line(page, pt, x, y0 + ASC_K * size + i * LINE_K * size, ln, path, size,
                             _rgb(e.get("color")), float(e.get("opacity", 1)), fname(path))
        elif t == "textedit":
            if not e.get("text"):
                continue
            path, _, _ = font_file(e.get("font") or "Arial", bool(e.get("bold")), bool(e.get("italic")))
            _insert_line(page, pt, e["origin"][0], e["origin"][1], e["text"], path, float(e["size"]),
                         _rgb(e.get("color")), 1.0, fname(path))

    # 3) аннотации — редактируемые в Acrobat и других программах
    for e in edits:
        t = e["type"]
        if t not in ANNOT_TYPES:
            continue
        op = float(e.get("opacity", 1))
        if t in ("highlight", "underline", "strike"):
            quads = [rect(r).quad for r in e["rects"]]
            a = {"highlight": page.add_highlight_annot, "underline": page.add_underline_annot,
                 "strike": page.add_strikeout_annot}[t](quads=quads)
            a.set_colors(stroke=_rgb(e.get("color"), (1, 0.85, 0)))
        elif t in ("rect", "ellipse"):
            a = (page.add_rect_annot if t == "rect" else page.add_circle_annot)(rect(e["rect"]))
            a.set_border(width=float(e.get("width", 1.5)))
            a.set_colors(stroke=_rgb(e.get("stroke"), (0.9, 0.1, 0.1)), fill=_rgb(e["fill"]) if e.get("fill") else None)
        elif t in ("line", "arrow"):
            (ax, ay), (bx, by) = e["points"]
            a = page.add_line_annot(pt(ax, ay), pt(bx, by))
            a.set_border(width=float(e.get("width", 1.5)))
            a.set_colors(stroke=_rgb(e.get("stroke"), (0.9, 0.1, 0.1)))
            if t == "arrow":
                a.set_line_ends(pymupdf.PDF_ANNOT_LE_NONE, pymupdf.PDF_ANNOT_LE_OPEN_ARROW)
        elif t == "ink":
            a = page.add_ink_annot([[tuple(pt(x, y)) for x, y in path] for path in e["paths"]])
            a.set_border(width=float(e.get("width", 2)))
            a.set_colors(stroke=_rgb(e.get("stroke"), (0.1, 0.2, 0.8)))
        elif t == "note":
            x0, y0 = e["rect"][:2]
            a = page.add_text_annot(pt(x0, y0), e.get("text", ""), icon="Comment")
            a.set_colors(stroke=_rgb(e.get("color"), (1, 0.8, 0.1)))
        a.set_info(title=e.get("author") or "DocConv Studio", content=e.get("text", "") if t != "note" else e.get("text", ""))
        a.update(opacity=op if op < 1 else None)
