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
  redact        {rects: [[x0,y0,x1,y1],…], fill}                               — сокрытие (безвозвратно)
  ocr           {src, index, lang}                                             — невидимый текст распознанного скана
  formval, field                                                               — формы (см. forms.py)

Порядок: удаление заменяемого → содержимое (текст, картинки, слой OCR) → сокрытие (убирает всё под
собой, включая только что добавленное) → аннотации и поля вне областей сокрытия.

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
    if face and face.index == 0:                     # .ttc — первый шрифт коллекции (его вставляет PyMuPDF)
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


# Знаки, которых нет в выбранном шрифте (китайский, японский, корейский, тайский, индийские письменности,
# символы), набираются шрифтом Windows, где они есть: строка делится на отрезки по шрифтам.
FALLBACK_FONTS = ["segoeui.ttf", "msyh.ttc", "YuGothR.ttc", "malgun.ttf", "Nirmala.ttf", "LeelawUI.ttf", "tahoma.ttf",
                  "ebrima.ttf", "gadugi.ttf", "seguisym.ttf", "arialuni.ttf", "seguiemj.ttf"]
_JOIN = {0x200B, 0x200D, 0xFE0F}


@lru_cache(maxsize=1)
def _fallbacks() -> tuple:
    return tuple(str(FONTS_DIR / f) for f in FALLBACK_FONTS if (FONTS_DIR / f).exists())


@lru_cache(maxsize=65536)
def covering_font(path: str, cp: int) -> str:
    """Файл шрифта, в котором есть знак cp: сам path или первый подходящий запасной."""
    if cp < 0x80 or _font_obj(path).has_glyph(cp):
        return path
    for fp in _fallbacks():
        if _font_obj(fp).has_glyph(cp):
            return fp
    return path


def text_runs(text: str, path: str) -> list[tuple[str, str]]:
    """[(отрезок, файл шрифта)] — пробелы и невидимые соединители остаются в текущем отрезке."""
    out: list[list] = []
    for ch in text:
        fp = out[-1][1] if out and (ch.isspace() or ord(ch) in _JOIN) else covering_font(path, ord(ch))
        if out and out[-1][1] == fp:
            out[-1][0] += ch
        else:
            out.append([ch, fp])
    return [(t, f) for t, f in out]


def text_width(text: str, path: str, size: float) -> float:
    return sum(_font_obj(f).text_length(t, fontsize=size) for t, f in text_runs(text, path))


def glyph_advances(family: str, bold: bool = False, italic: bool = False, chars: str = "") -> dict:
    """Ширины знаков (доли кегля) с учётом запасных шрифтов — для знаков, которых нет в font_metrics."""
    path = font_file(family, bold, italic)[0]
    return {"adv": {ord(c): round(_font_obj(covering_font(path, ord(c))).glyph_advance(ord(c)), 5) for c in set(chars)}}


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
        ocr = False
        if not words:                                      # скан, уже распознанный, — слова из кэша OCR
            from .search import ocr_words
            cached = ocr_words(src, index, cache_only=True)
            if cached:
                words, ocr = cached, True
        from .forms import page_fields
        fields = page_fields(page)
        images = []
        for im in page.get_image_info(xrefs=True):
            if im.get("xref"):
                images.append({"xref": im["xref"], "bbox": [round(v, 2) for v in vr(im["bbox"])],
                               "w": im["width"], "h": im["height"]})
        return {"spans": spans, "words": words, "images": images, "fields": fields, "ocr": ocr,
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


def insert_runs(page, pt_fn, x, y, text, path, size, color, opacity, fname, morph=None, overlay=True, oc=0):
    """Строка в содержимое страницы: по отрезкам, каждый — шрифтом, где есть его знаки (урезанная копия)."""
    text = text.replace(" ", " ").replace("­", "")
    for t, f in text_runs(text, path):
        fp = use_font(f)
        page.insert_text(pt_fn(x, y), t, fontsize=size, fontname=fname(fp), fontfile=fp, color=color,
                         fill_opacity=opacity, rotate=page.rotation, morph=morph, overlay=overlay, oc=oc)
        x += _font_obj(f).text_length(t, fontsize=size)


def _insert_line(page, pt_fn, x, y, text, path, size, color, opacity, fname, oc=0):
    insert_runs(page, pt_fn, x, y, text, path, size, color, opacity, fname, oc=oc)


# правки с пометкой «не печатать и не экспортировать» (noprint): при печати и экспорте их нет вовсе,
# в сохранённом PDF они видны на экране, но не печатаются — аннотации без флага «печать»,
# содержимое страницы — в слое (OCG), выключенном для печати
NOPRINT_TYPES = {"text", "image", "whiteout", "rect", "ellipse", "line", "arrow", "ink", "highlight", "underline",
                 "strike", "note", "stamp", "callout", "measure"}


def noprint(e: dict) -> bool:
    return bool(e.get("noprint")) and e.get("type") in NOPRINT_TYPES


def noprint_ocg(doc: pymupdf.Document) -> int:
    """Слой «Не печатать» документа: виден на экране, выключен при печати."""
    x = getattr(doc, "_dc_noprint", 0)
    if x:
        return x
    from .i18n import t as L
    x = doc.add_ocg(L("Не печатать"), on=True)
    doc.xref_set_key(x, "Usage", "<</Print<</PrintState/OFF>>/View<</ViewState/ON>>>>")
    cat = doc.pdf_catalog()
    doc.xref_set_key(cat, "OCProperties/D/AS",
                     f"[<</Event/Print/Category[/Print]/OCGs[{x} 0 R]>><</Event/View/Category[/View]/OCGs[{x} 0 R]>>]")
    doc._dc_noprint = x
    return x


def mark_noprint(annot, e: dict) -> None:
    if noprint(e):
        annot.set_flags(annot.flags & ~pymupdf.PDF_ANNOT_IS_PRINT)


def apply_edits(page: pymupdf.Page, edits: list[dict]) -> dict:
    """Применить правки к странице собранного документа. Возвращает сведения о сокрытии."""
    if not edits:
        return {}
    pt, rect = _derot(page)
    doc = page.parent
    texted = [e for e in edits if e["type"] == "textedit"]
    imged = [e for e in edits if e["type"] == "imgedit"            # «перенос на то же место» — ничего не делать
             and (e.get("data") or not (e.get("rect") and max(abs(a - b) for a, b in zip(e["rect"], e["from"])) < 0.01))]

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
                    # изменённое изображение (поворот, кадрирование, замена) — новые данные, иначе — исходное
                    moved.append((e, {"stream": _image_bytes(e["data"])} if e.get("data") else _xref_pixmap(doc, int(e["xref"]))))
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
        oc = noprint_ocg(page.parent) if noprint(e) else 0
        if t == "whiteout":
            page.draw_rect(rect(e["rect"]), color=None, fill=_rgb(e.get("fill"), (1, 1, 1)), overlay=True, oc=oc)
        elif t == "image":
            page.insert_image(rect(e["rect"]), stream=_image_bytes(e["data"]), keep_proportion=False,
                              overlay=True, oc=oc)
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
                             _rgb(e.get("color")), float(e.get("opacity", 1)), fname, oc=oc)
        elif t == "textedit":
            if not e.get("text"):
                continue
            path, _, _ = font_file(e.get("font") or "Arial", bool(e.get("bold")), bool(e.get("italic")))
            _insert_line(page, pt, e["origin"][0], e["origin"][1], e["text"], path, float(e["size"]),
                         _rgb(e.get("color")), 1.0, fname)
        elif t == "ocr":
            from .search import insert_text_layer, ocr_words
            insert_text_layer(page, ocr_words(e["src"], int(e["index"]), e.get("lang") or "rus+eng") or [])

    # 3) сокрытие: текст, части изображений, графика и аннотации под областью удаляются из файла
    info = {}
    areas = [pymupdf.Rect(r) for e in edits if e["type"] == "redact" for r in (e.get("rects") or [e["rect"]])]
    if areas:
        info = redact_page(page, [(rect(r), _rgb(e.get("fill"), (0, 0, 0)))
                                  for e in edits if e["type"] == "redact" for r in (e.get("rects") or [e["rect"]])])
        info["areas"] = [[round(v, 2) for v in r] for r in areas]

    def hidden(e) -> bool:
        if not areas:
            return False
        b = pymupdf.Rect(_edit_bbox(e))
        return any((b & a).get_area() > 0 for a in areas)

    # 4) аннотации — редактируемые в Acrobat и других программах
    for e in edits:
        t = e["type"]
        if t not in ANNOT_TYPES or hidden(e):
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
        mark_noprint(a, e)
        if t == "note" and e.get("replies"):
            from .extra import add_replies
            add_replies(page, a, e)
    if any(e["type"] in ("stamp", "callout", "measure") for e in edits):
        from .extra import apply_extra
        apply_extra(page, edits, pt, rect, hidden)

    # 5) формы: значения существующих полей и новые поля
    if any(e["type"] in ("formval", "field") for e in edits):
        from .forms import apply_form_edits
        apply_form_edits(page, [e for e in edits if not (e["type"] == "field" and hidden(e))], rect)
    return info


def _edit_bbox(e: dict) -> list:
    if e.get("rect"):
        r = e["rect"]
        return [min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3])]
    pts = e.get("points") or [p for path in e.get("paths", []) for p in path] or \
        [p for r in e.get("rects", []) for p in ((r[0], r[1]), (r[2], r[3]))]
    if not pts:
        return [0, 0, 0, 0]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)]


# ====================================================================== шрифты, вставленные программой
OWN_FONT = re.compile(r"^(DC|DM|F0$)")
_subsets: dict[str, str] = {}
ALIASES = {0xA0, 0xAD}          # неразрывный пробел и мягкий перенос делят глиф с пробелом и дефисом


def use_font(path: str) -> str:
    """Файл шрифта для вставки: урезанная копия, если она подготовлена для текущей сборки."""
    return _subsets.get(path, path)


def prepare_fonts(chars: dict[str, set]) -> None:
    """Урезанные копии шрифтов (только нужные знаки) — до вставки текста.
    Встроенная в PyMuPDF урезка после вставки путает одинаковые шрифты страницы (исходный Arial и
    наш) и теряет знаки; к тому же без псевдонимов U+00A0/U+00AD ToUnicode получается верной."""
    import hashlib
    from fontTools import subset as fts
    from fontTools.ttLib import TTFont
    from ..paths import user_data
    _subsets.clear()
    d = user_data() / "font_subsets"
    d.mkdir(parents=True, exist_ok=True)
    for path, cs in chars.items():
        if not path.lower().endswith((".ttf", ".otf", ".ttc")):
            continue
        cps = sorted({ord(c) for c in cs if ord(c) not in ALIASES and ord(c) >= 0x20} | {0x20, 0x2D, 0x3F})
        key = hashlib.sha1(f"{path}|{os.path.getsize(path)}|{','.join(map(str, cps))}".encode()).hexdigest()[:20]
        out = d / f"{Path(path).stem[:24]}-{key}.ttf"
        if not out.exists():
            try:
                opts = fts.Options()
                opts.layout_features = []
                opts.hinting = False
                opts.notdef_outline = True
                opts.name_IDs = ["*"]
                opts.drop_tables += ["DSIG", "GSUB", "GPOS", "kern", "meta"]
                # ленивое чтение: ~0,1 с на шрифт; .ttc — первый шрифт коллекции (его же берёт PyMuPDF)
                font = TTFont(path, lazy=True, fontNumber=0) if path.lower().endswith(".ttc") else TTFont(path, lazy=True)
                s = fts.Subsetter(opts)
                s.populate(unicodes=cps)
                s.subset(font)
                tmp = out.with_suffix(".tmp")
                font.save(tmp)
                os.replace(tmp, out)
            except Exception:                                  # noqa: BLE001 — вставим полный шрифт
                continue
        _subsets[path] = str(out)
    # старые копии — не больше 300 файлов
    files = sorted(d.glob("*.*"), key=lambda f: f.stat().st_mtime)
    for f in files[:-300]:
        try:
            f.unlink()
        except OSError:
            pass


def clear_fonts() -> None:
    _subsets.clear()


def collect_chars(pages: list[dict], marks: Optional[dict], title: str) -> dict[str, set]:
    """Знаки, которые программа вставит при сборке, по файлам шрифтов."""
    out: dict[str, set] = {}

    def add(path, text):
        out.setdefault(path, set()).update(text or "")
    for pg in pages:
        for e in pg.get("edits") or ():
            t = e.get("type")
            if t in ("text", "textedit"):
                fp = font_file(e.get("font") or "Arial", bool(e.get("bold")), bool(e.get("italic")))[0]
                for run, f in text_runs(e.get("text") or "", fp):
                    add(f, run)
            elif t == "ocr":
                from .search import ocr_words
                ws = ocr_words(e["src"], int(e["index"]), e.get("lang") or "rus+eng", cache_only=True) or []
                add(font_file("Arial")[0], "".join(w[4] for w in ws))
    if marks:
        base = "0123456789.,:-/ " + (title or "")
        b = marks.get("bates") or {}
        base += str(b.get("prefix", "")) + str(b.get("suffix", ""))
        hf = base + "".join((marks.get(k) or {}).get(s, "") for k in ("header", "footer") for s in ("left", "center", "right"))
        for run, f in text_runs(hf, font_file(marks.get("font") or "Arial")[0]):
            add(f, run)
        wm = marks.get("watermark") or {}
        if wm.get("text"):
            for run, f in text_runs(wm["text"] + base, font_file(wm.get("font") or "Arial", bool(wm.get("bold", True)))[0]):
                add(f, run)
    return out


def finalize_fonts(doc: pymupdf.Document) -> dict:
    """Исправить ToUnicode наших шрифтов, если вставлен полный шрифт (урезка не удалась): MuPDF строит
    её по cmap шрифта, где пробел и дефис делят глиф с U+00A0 и U+00AD, — при копировании и поиске
    «123-45» читалось бы как «123\\u00ad45»."""
    own = set()
    for page in doc:
        for f in page.get_fonts():
            if f[2] == "Type0" and OWN_FONT.match(f[4] or ""):
                own.add(f[0])
    if not own:
        return {"fonts": 0}
    fixed = 0
    for x in own:
        k, v = doc.xref_get_key(x, "ToUnicode")
        if k != "xref":
            continue
        tu = int(v.split()[0])
        s = doc.xref_stream(tu).decode("latin-1")
        s2 = re.sub(r"(?im)^(<[0-9a-f]{4}>)\s*<00a0>$", r"\1 <0020>", s)
        s2 = re.sub(r"(?im)^(<[0-9a-f]{4}>)\s*<00ad>$", r"\1 <002d>", s2)
        if s2 != s:
            doc.update_stream(tu, s2.encode("latin-1"))
            fixed += 1
    return {"fonts": len(own), "fixed": fixed}


# ====================================================================== сокрытие
def redact_page(page: pymupdf.Page, areas: list) -> dict:
    """areas: [(Rect в координатах страницы PyMuPDF без поворота, цвет заливки)].
    Удаляются: знаки текста (в т.ч. невидимый слой OCR), пиксели изображений под областью, векторная
    графика целиком внутри области, аннотации, поля форм и ссылки, задевающие область."""
    removed_chars = 0
    for r, _ in areas:
        d = page.get_text("rawdict", clip=r)
        removed_chars += sum(1 for b in d["blocks"] for ln in b.get("lines", []) for s in ln["spans"]
                             for c in s["chars"] if pymupdf.Rect(c["bbox"]).intersects(r) and c["c"].strip())
    killed = 0
    for a in list(page.annots() or []):
        if any(a.rect.intersects(r) for r, _ in areas):
            page.delete_annot(a)
            killed += 1
    for w in list(page.widgets() or []):
        if any(w.rect.intersects(r) for r, _ in areas):
            page.delete_widget(w)
            killed += 1
    for ln in page.get_links():
        if any(pymupdf.Rect(ln["from"]).intersects(r) for r, _ in areas):
            page.delete_link(ln)
    for r, fill in areas:
        page.add_redact_annot(r, fill=fill)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                          graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    return {"chars": removed_chars, "annots": killed}


def verify_redactions(path: str, items: list[dict]) -> dict:
    """Проверка сохранённого файла: под каждой областью сокрытия нет знаков текста, нет аннотаций,
    пиксели изображений под областью однородны (стёрты), нет векторной графики целиком внутри.
    items: [{"page": номер, "areas": [[x0,y0,x1,y1] в видимых координатах]}]."""
    leaks, checked = [], 0
    with pymupdf.open(path) as doc:
        for it in items:
            page = doc[it["page"]]
            m = page.derotation_matrix if page.rotation else None
            for vr in it["areas"]:
                checked += 1
                r = pymupdf.Rect(vr) * m if m else pymupdf.Rect(vr)
                r = r.normalize()
                inner = pymupdf.Rect(r.x0 + 0.75, r.y0 + 0.75, r.x1 - 0.75, r.y1 - 0.75)
                if inner.is_empty:
                    continue
                d = page.get_text("rawdict", clip=inner)
                chars = [c["c"] for b in d["blocks"] for ln in b.get("lines", []) for s in ln["spans"] for c in s["chars"]
                         if c["c"].strip() and inner.contains(pymupdf.Rect(c["bbox"]).tl + (pymupdf.Rect(c["bbox"]).br - pymupdf.Rect(c["bbox"]).tl) * 0.5)]
                if chars:
                    leaks.append({"page": it["page"], "kind": "text", "detail": f"{len(chars)} знаков"})
                for a in page.annots() or []:
                    if a.rect.intersects(inner):
                        leaks.append({"page": it["page"], "kind": "annot", "detail": a.type[1]})
                for info in page.get_image_info(xrefs=True):
                    bb = pymupdf.Rect(info["bbox"])
                    if not info.get("xref") or not bb.intersects(inner):
                        continue
                    if not _image_blank_under(doc, info, inner):
                        leaks.append({"page": it["page"], "kind": "image", "detail": f"xref {info['xref']}"})
                for dr in page.get_drawings():
                    rr = pymupdf.Rect(dr["rect"])
                    if inner.contains(rr) and not rr.is_empty and dr.get("type") != "f":
                        leaks.append({"page": it["page"], "kind": "graphics", "detail": "контур"})
                        break
    return {"ok": not leaks, "checked": checked, "leaks": leaks}


def _image_blank_under(doc: pymupdf.Document, info: dict, area: pymupdf.Rect) -> bool:
    """Пиксели изображения под областью (в координатах страницы) одного цвета."""
    try:
        pix = pymupdf.Pixmap(doc, info["xref"])
    except Exception:
        return True
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
    # страница → пиксели изображения: обратная матрица размещения картинки (единичный квадрат → bbox)
    t = pymupdf.Matrix(info["transform"])
    inv = ~t
    q = (area * inv).normalize()                      # в единичном квадрате изображения (0..1)
    x0, x1 = max(0, int(q.x0 * pix.width) + 1), min(pix.width, int(q.x1 * pix.width) - 1)
    y0, y1 = max(0, int(q.y0 * pix.height) + 1), min(pix.height, int(q.y1 * pix.height) - 1)
    if x1 <= x0 or y1 <= y0:
        return True
    import numpy as np
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[y0:y1, x0:x1]
    return bool(a.size == 0 or (a.max(axis=(0, 1)) - a.min(axis=(0, 1))).max() <= 2)
