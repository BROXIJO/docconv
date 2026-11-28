"""Парсер геометрии PDF на PyMuPDF.

Извлекает по координатам (а не «по смыслу»): текст до уровня символов со шрифтом,
начертанием, цветом и базовой линией; векторные пути и отрезки линий с толщиной;
изображения с прозрачностью; сведения о шрифтах (встроен ли, подмножество, тип).
Вся работа с PyMuPDF сосредоточена в этом модуле, чтобы при необходимости
заменить движок (например, на pypdfium2) без изменений остального кода.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import pymupdf

from .geometry import box_area, box_intersection
from .model import (PT_TO_MM, Char, DocumentModel, FontInfo, ImageItem, Issue,
                    PageModel, Segment, TextBlock, TextLine, TextSpan, VectorPath)

FLAG_ITALIC = 2
FLAG_BOLD = 16
SUBSET_RE = re.compile(r"^[A-Z]{6}\+")
THIN_FILL_MAX_MM = 1.0      # залитый прямоугольник тоньше — это линия
AXIS_TOL = 0.02             # допустимый наклон (доля длины) для H/V
SCAN_COVER = 0.85           # доля площади страницы под изображением
SCAN_MAX_CHARS = 30


def mm(v: float) -> float:
    return v * PT_TO_MM


def color_hex(c) -> str | None:
    if c is None:
        return None
    if isinstance(c, int):
        return f"#{c:06x}"
    if len(c) == 1:
        c = (c[0],) * 3
    if len(c) == 4:  # CMYK → RGB, приближённо
        k = c[3]
        c = ((1 - c[0]) * (1 - k), (1 - c[1]) * (1 - k), (1 - c[2]) * (1 - k))
    return "#" + "".join(f"{max(0, min(255, round(v * 255))):02x}" for v in c[:3])


def strip_subset(name: str) -> str:
    return SUBSET_RE.sub("", name or "")


def style_from_name(name: str) -> tuple[bool, bool]:
    n = name.lower()
    bold = any(k in n for k in ("bold", "black", "heavy", "semibold", "demi"))
    italic = any(k in n for k in ("italic", "oblique", "kursiv"))
    return bold, italic


class PdfParser:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self.doc = pymupdf.open(self.path)
        if self.doc.needs_pass:
            raise ValueError("PDF защищён паролем")

    # ------------------------------------------------------------------ public
    def parse(self, pages: list[int] | None = None) -> DocumentModel:
        model = DocumentModel(path=self.path, page_count=self.doc.page_count)
        for pno in (pages if pages is not None else range(self.doc.page_count)):
            self._collect_fonts(pno, model)
            model.pages.append(self.parse_page(pno, model))
        self._font_issues(model)
        return model

    # ------------------------------------------------------------------ fonts
    def _collect_fonts(self, pno: int, model: DocumentModel) -> None:
        for xref, ext, ftype, basefont, name, encoding, *_ in self.doc.get_page_fonts(pno, full=True):
            fi = model.fonts.get(xref)
            if fi is None:
                base = strip_subset(basefont)
                bold, italic = style_from_name(base)
                fi = FontInfo(
                    xref=xref, name=name, base_font=base, font_type=ftype,
                    embedded=ext not in ("n/a", ""), subset=bool(SUBSET_RE.match(basefont or "")),
                    encoding=encoding, ext=ext, bold=bold, italic=italic,
                )
                model.fonts[xref] = fi
            if pno not in fi.pages:
                fi.pages.append(pno)

    def _font_issues(self, model: DocumentModel) -> None:
        for fi in model.fonts.values():
            pages = ", ".join(str(p + 1) for p in fi.pages)
            if fi.font_type == "Type3":
                model.issues.append(Issue("warning", "font_type3",
                    f"Шрифт «{fi.base_font}» — Type3 (глифы-рисунки); будет заменён, проверьте метрики. Стр.: {pages}"))
            elif not fi.embedded:
                model.issues.append(Issue("warning", "font_not_embedded",
                    f"Шрифт «{fi.base_font}» не встроен в PDF. Потребуется замена с сохранением "
                    f"ширин символов. Стр.: {pages}"))
            if fi.undecodable_chars:
                model.issues.append(Issue("error", "undecodable_text",
                    f"Шрифт «{fi.base_font}»: {fi.undecodable_chars} символов без Unicode "
                    f"(нет ToUnicode) — текст не расшифрован, нужен OCR. Стр.: {pages}"))

    # ------------------------------------------------------------------ page
    def parse_page(self, pno: int, model: DocumentModel) -> PageModel:
        page = self.doc[pno]
        rect = page.rect  # уже с учётом /Rotate
        pm = PageModel(index=pno, width_mm=mm(rect.width), height_mm=mm(rect.height),
                       rotation=page.rotation)
        # Координаты извлечения в PyMuPDF даны для неповёрнутой страницы.
        self._mat = page.rotation_matrix if page.rotation else None
        font_by_base = {}
        for fi in model.fonts.values():
            if pno in fi.pages:
                font_by_base.setdefault(fi.base_font, fi)
                pm.font_xrefs.append(fi.xref)
        self._text(page, pm, font_by_base)
        self._drawings(page, pm)
        self._images(page, pm)
        self._detect_scan(page, pm, model)
        return pm

    def _pt(self, x: float, y: float) -> tuple[float, float]:
        m = self._mat
        if m is not None:                       # арифметикой: объекты Point на миллионе точек — десятки секунд
            x, y = m.a * x + m.c * y + m.e, m.b * x + m.d * y + m.f
        return x * PT_TO_MM, y * PT_TO_MM

    def _box(self, b) -> tuple[float, float, float, float]:
        r = pymupdf.Rect(b)
        if self._mat is not None:
            r = r * self._mat
        return (round(mm(r.x0), 3), round(mm(r.y0), 3), round(mm(r.x1), 3), round(mm(r.y1), 3))

    # ------------------------------------------------------------------ text
    def _text(self, page, pm: PageModel, font_by_base: dict) -> None:
        flags = (pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_LIGATURES
                 | pymupdf.TEXT_MEDIABOX_CLIP)
        raw = page.get_text("rawdict", flags=flags)
        for b in raw["blocks"]:
            if b.get("type") != 0:
                continue
            block = TextBlock(bbox=self._box(b["bbox"]))
            for ln in b["lines"]:
                dx, dy = ln["dir"]
                line = TextLine(bbox=self._box(ln["bbox"]), baseline=0.0,
                                angle_deg=round(-math.degrees(math.atan2(dy, dx)), 2) + 0.0,
                                wmode=ln.get("wmode", 0))
                for sp in ln["spans"]:
                    chars = []
                    text = []
                    for ch in sp["chars"]:
                        c = ch["c"]
                        ox, _ = self._pt(*ch["origin"])
                        cb = self._box(ch["bbox"])
                        # Глиф пробела/дефиса часто отображён в ToUnicode как NBSP/мягкий перенос.
                        # Видимый (имеющий ширину) мягкий перенос — это обычный дефис.
                        if c == " ":
                            c = " "
                        elif c == "­" and cb[2] - cb[0] > 0.05:
                            c = "-"
                        elif c and (ord(c[0]) < 32 or 0xD800 <= ord(c[0]) <= 0xDFFF or ord(c[0]) in (0xFFFE, 0xFFFF)):
                            c = " "             # управляющие знаки из PDF недопустимы в DOCX/XLSX (файл не откроется)
                        text.append(c)
                        chars.append(Char(c=c, x0=round(ox, 3), x1=cb[2], bbox=cb))
                    if not chars:
                        continue
                    fname = strip_subset(sp["font"])
                    fi = font_by_base.get(fname) or self._match_font(fname, font_by_base)
                    bold_n, italic_n = style_from_name(fname)
                    undecodable = sum(1 for c in text if c == "�")
                    if fi and undecodable:
                        fi.undecodable_chars += undecodable
                    span = TextSpan(
                        text="".join(text), bbox=self._box(sp["bbox"]),
                        origin=tuple(round(v, 3) for v in self._pt(*sp["origin"])),
                        font=fname, font_xref=fi.xref if fi else 0,
                        size_pt=round(sp["size"], 2),
                        bold=bool(sp["flags"] & FLAG_BOLD) or bold_n,
                        italic=bool(sp["flags"] & FLAG_ITALIC) or italic_n,
                        color=color_hex(sp["color"]), alpha=round(sp.get("alpha", 255) / 255, 3),
                        ascender=sp.get("ascender", 0.0), descender=sp.get("descender", 0.0),
                        chars=chars,
                    )
                    line.spans.append(span)
                    pm.char_count += len(chars)
                if line.spans:
                    line.baseline = line.spans[0].origin[1]
                    block.lines.append(line)
            if block.lines:
                pm.blocks.append(block)
        # невидимый текст (режим 3 — типичный OCR-слой поверх скана)
        try:
            for tr in page.get_texttrace():
                if tr.get("type") == 3 or tr.get("opacity", 1) == 0:
                    pm.invisible_char_count += len(tr.get("chars", ()))
        except Exception:
            pass

    @staticmethod
    def _match_font(name: str, font_by_base: dict):
        # rawdict иногда отдаёт укороченное имя (например, «Arial» вместо «Arial,Bold»)
        for base, fi in font_by_base.items():
            if base.startswith(name) or name.startswith(base):
                return fi
        return None

    # ------------------------------------------------------------------ vector
    def _drawings(self, page, pm: PageModel) -> None:
        for idx, p in enumerate(page.get_drawings()):
            stroke = color_hex(p.get("color")) if "s" in p["type"] else None
            fill = color_hex(p.get("fill")) if "f" in p["type"] else None
            width = mm(p.get("width") or 0.0) if stroke else 0.0
            dashes = p.get("dashes")
            dashed = bool(dashes) and not dashes.strip().startswith("[]")
            items = []
            for it in p["items"]:
                op = it[0]
                if op == "l":
                    items.append(["l", *self._pt(*it[1]), *self._pt(*it[2])])
                elif op == "c":
                    items.append(["c", *(v for q in it[1:5] for v in self._pt(*q))])
                elif op == "re":
                    items.append(["re", *self._box(it[1])])
                elif op == "qu":
                    q = it[1]
                    items.append(["qu", *(v for q2 in (q.ul, q.ur, q.lr, q.ll) for v in self._pt(*q2))])
            vp = VectorPath(index=idx, bbox=self._box(p["rect"]), items=items, stroke=stroke, fill=fill,
                            width_mm=round(width, 4), dashes=dashes if dashed else None,
                            closed=bool(p.get("closePath")), even_odd=bool(p.get("even_odd")),
                            stroke_opacity=p.get("stroke_opacity") or 1.0,
                            fill_opacity=p.get("fill_opacity") or 1.0, seqno=p.get("seqno", idx))
            pm.paths.append(vp)
            self._path_segments(vp, pm)

    def _path_segments(self, vp: VectorPath, pm: PageModel) -> None:
        def add(x0, y0, x1, y1, w, color, from_fill=False):
            dx, dy = x1 - x0, y1 - y0
            length = math.hypot(dx, dy)
            if length < 0.05:
                return
            if abs(dy) <= AXIS_TOL * length:
                y = (y0 + y1) / 2
                orient, y0, y1 = "H", y, y
                if x0 > x1:
                    x0, x1 = x1, x0
            elif abs(dx) <= AXIS_TOL * length:
                x = (x0 + x1) / 2
                orient, x0, x1 = "V", x, x
                if y0 > y1:
                    y0, y1 = y1, y0
            else:
                orient = "D"
            pm.segments.append(Segment(round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3),
                                       round(w, 4), color, orient, bool(vp.dashes), from_fill, vp.index))

        if vp.stroke:
            for it in vp.items:
                op, v = it[0], it[1:]
                if op == "l":
                    add(*v, vp.width_mm, vp.stroke)
                elif op == "re":
                    x0, y0, x1, y1 = v
                    for a in ((x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)):
                        add(*a, vp.width_mm, vp.stroke)
                elif op == "qu":
                    pts = list(zip(v[0::2], v[1::2]))
                    for i in range(4):
                        add(*pts[i], *pts[(i + 1) % 4], vp.width_mm, vp.stroke)
        elif vp.fill:
            # Тонкий залитый прямоугольник — это линия (так рисуют таблицы многие генераторы)
            x0, y0, x1, y1 = vp.bbox
            w, h = x1 - x0, y1 - y0
            curves = any(it[0] == "c" for it in vp.items)
            if not curves and min(w, h) <= THIN_FILL_MAX_MM and max(w, h) >= 3 * max(min(w, h), 0.01):
                if w >= h:
                    add(x0, (y0 + y1) / 2, x1, (y0 + y1) / 2, h, vp.fill, True)
                else:
                    add((x0 + x1) / 2, y0, (x0 + x1) / 2, y1, w, vp.fill, True)

    # ------------------------------------------------------------------ images
    def _images(self, page, pm: PageModel) -> None:
        infos = page.get_image_info(xrefs=True)
        # порядок рисования картинок — номер в журнале операций страницы (как seqno у векторов): по нему
        # писатели решают, что лежит выше — картинка или графика (белая «замазка» поверх чёрной заливки)
        try:
            log = [i for i, (kind, _r) in enumerate(page.get_bboxlog()) if "image" in kind or "imgmask" in kind]
        except Exception:                                   # noqa: BLE001
            log = []
        order = log if len(log) == len(infos) else [-1] * len(infos)
        for k, info in enumerate(infos):
            xref = info.get("xref", 0)
            has_alpha = bool(info.get("has-mask"))
            if not has_alpha and xref:
                try:
                    has_alpha = any(self.doc.xref_get_key(xref, k)[0] != "null" for k in ("SMask", "Mask"))
                except Exception:
                    pass
            t = info.get("transform", (1, 0, 0, 1, 0, 0))
            pm.images.append(ImageItem(
                bbox=self._box(info["bbox"]), xref=xref, width_px=info["width"], height_px=info["height"],
                colorspace=info.get("cs-name", ""), bpc=info.get("bpc", 8), has_alpha=has_alpha,
                angle_deg=round(math.degrees(math.atan2(t[1], t[0])), 2),
                dpi=(info.get("xres", 0), info.get("yres", 0)), seqno=order[k],
            ))

    # ------------------------------------------------------------------ scan
    def _detect_scan(self, page, pm: PageModel, model: DocumentModel) -> None:
        page_box = (0, 0, pm.width_mm, pm.height_mm)
        page_area = box_area(page_box)
        cover = max((box_intersection(im.bbox, page_box) / page_area for im in pm.images), default=0)
        visible = pm.char_count - pm.invisible_char_count
        if cover >= SCAN_COVER and visible < SCAN_MAX_CHARS:
            pm.is_scan = True
            pm.scan_reason = (f"изображение покрывает {cover:.0%} страницы, видимого текста {visible} симв."
                              + (f"; есть невидимый OCR-слой ({pm.invisible_char_count} симв.)"
                                 if pm.invisible_char_count else ""))
            model.issues.append(Issue("info", "scan_page",
                f"Страница {pm.index + 1} — скан ({pm.scan_reason}). Будет применён OCR.", pm.index))


def parse_pdf(path: str | Path, pages: list[int] | None = None) -> DocumentModel:
    parser = PdfParser(path)
    try:
        return parser.parse(pages)
    finally:
        parser.doc.close()          # иначе файл остаётся занятым (Windows не даст удалить временную папку)
