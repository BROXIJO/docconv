"""Этап 4: слои (OCG), очистка сканов, изображения документа, масштаб чертежа, штампы, выноски,
измерения, ветки комментариев, автосохранение, текст страницы для озвучивания.

Правки (в page["edits"], координаты — видимая страница исходного файла):
  stamp    {rect, text, color, date}                      — штамп «Согласовано» и т. п. (аннотация Stamp)
  callout  {rect, point, text, color, size}              — выноска (FreeText со стрелкой)
  measure  {kind: distance|perimeter|area, points, scale, label, color}
  note     {..., replies: [{author, text, date}]}         — ветка обсуждения (ответы — /IRT)
"""
from __future__ import annotations

import base64
import datetime as dt
import io
import json
import math
import os
import re
import time
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import pymupdf
from .i18n import t as L

from ..paths import user_data

Progress = Optional[Callable[[int, int, str], None]]
MM = 72 / 25.4


def _rgb(c, d=(0, 0, 0)):
    from .edits import _rgb as r
    return r(c, d)


# ====================================================================== слои
def layers(path: str) -> dict:
    """Слои файла: [{name, on, locked}] (по имени — номера объектов меняются при сборке)."""
    with pymupdf.open(path) as d:
        ocgs = d.get_ocgs() or {}
        cfg = d.get_layer(-1) if ocgs else {}
        on, off, locked = set(cfg.get("on") or []), set(cfg.get("off") or []), set(cfg.get("locked") or [])
        out = [{"xref": x, "name": v["name"], "on": (x in on) or (x not in off and v.get("on", True)), "locked": x in locked}
               for x, v in ocgs.items()]
    return {"layers": out}


def apply_layers(doc: pymupdf.Document, state: dict) -> int:
    """state: {имя слоя: {"on": bool, "locked": bool}} — видимость и блокировка в итоговом файле."""
    ocgs = doc.get_ocgs() or {}
    if not ocgs or not state:
        return 0
    on, off, locked = [], [], []
    for x, v in ocgs.items():
        s = state.get(v["name"])
        visible = s["on"] if s else v.get("on", True)
        (on if visible else off).append(x)
        if s and s.get("locked"):
            locked.append(x)
    doc.set_layer(-1, on=on, off=off, locked=locked)
    return len(ocgs)


# ====================================================================== изображения документа
def raster_file(path: str, max_side: int = 2400) -> dict:
    """Картинка из файла, который интерфейс (Chromium) не открывает сам: метафайлы WMF/EMF (подписи и печати
    из старых программ) рисуются средствами Windows, TIFF читается Pillow. Результат — PNG data URL."""
    import base64
    import io
    from PIL import Image
    im = Image.open(path)
    if im.format in ("WMF", "EMF"):
        w, h = im.size                                   # размер при 72 dpi
        dpi = max(72, min(600, 72 * max_side / max(1, max(w, h))))
        im.load(dpi=int(dpi))
    else:
        im.seek(0)
        im.load()
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGBA" if "A" in im.mode or im.mode == "P" else "RGB")
    if max(im.size) > max_side:
        k = max_side / max(im.size)
        im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return {"data": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(), "w": im.width, "h": im.height}


def image_data(src: str, index: int, xref: int, max_side: int = 2400) -> dict:
    """Изображение из файла (с прозрачностью) — PNG для окна правки (поворот, кадрирование, замена)."""
    import io
    from PIL import Image
    from .cad import _image_png                          # прозрачность: SMask и маска-трафарет /Mask
    with pymupdf.open(src) as d:
        png, _size = _image_png(d, xref)
    im = Image.open(io.BytesIO(png))
    if max(im.size) > max_side:
        k = max_side / max(im.size)
        im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "PNG")
        png = buf.getvalue()
    return {"data": "data:image/png;base64," + base64.b64encode(png).decode(), "w": im.width, "h": im.height}


# ====================================================================== масштаб чертежа
SCALE_RX = re.compile(r"(?:\b[МMмm]\s*|масштаб\s*:?\s*)?(\d{1,2})\s*:\s*(\d{1,4})(?![\d:/.])", re.I)


def detect_scale(src: str, index: int) -> dict:
    """Масштаб листа по надписи (штамп: «М 1:100», «Масштаб 1:50», графа масштаба). Предпочтение —
    надписям рядом со словом «Масштаб» или в правом нижнем углу листа (основная надпись)."""
    with pymupdf.open(src) as d:
        page = d[index]
        W, H = page.rect.width, page.rect.height
        best = None
        for b in page.get_text("blocks"):
            t = b[4].replace("\xa0", " ")
            for m in SCALE_RX.finditer(t):
                a, c = int(m.group(1)), int(m.group(2))
                if a == 0 or c == 0 or c / a > 5000 or (a > 1 and c > 1 and a != 1 and c != 1):
                    continue
                # «12:30» — время, не масштаб
                if a > 1 and c < 60 and ":" in m.group(0) and not re.search(r"масштаб|[МM]\s*\d", m.group(0) + t, re.I):
                    continue
                score = 0
                if re.search(r"масштаб", t, re.I) or re.match(r"[МMмm]\s*\d", m.group(0)):
                    score += 2
                if b[0] > W * 0.5 and b[1] > H * 0.6:
                    score += 1
                scale = c / a                                   # 1:100 → 100 мм в натуре на 1 мм листа
                if best is None or score > best[0]:
                    best = (score, scale, f"{a}:{c}", [round(v, 1) for v in b[:4]])
        if not best:
            return {"scale": None}
        return {"scale": best[1], "text": best[2], "rect": best[3], "confident": best[0] >= 2}


def measure_label(kind: str, points: list, scale: float = 1.0) -> str:
    """Подпись измерения в натуральных миллиметрах (по масштабу листа)."""
    pts = [(p[0], p[1]) for p in points]
    to_mm = 25.4 / 72 * (scale or 1)
    if kind == "distance":
        v = math.dist(pts[0], pts[1]) * to_mm
        return _fmt_len(v)
    per = sum(math.dist(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts) if kind != "polyline" else len(pts) - 1)) * to_mm
    if kind == "perimeter":
        return f"P = {_fmt_len(per)}"
    area = abs(sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))) / 2 * to_mm ** 2
    return f"S = {_fmt_area(area)}; P = {_fmt_len(per)}"


def _num(v: float, n: int = 1) -> str:
    return f"{v:,.{n}f}".replace(",", " ").replace(".", ",")


def _fmt_len(mm: float) -> str:
    return f"{_num(mm / 1000, 3)} {L('м')}" if mm >= 10000 else f"{_num(mm)} {L('мм')}"


def _fmt_area(mm2: float) -> str:
    return f"{_num(mm2 / 1e6, 3)} {L('м²')}" if mm2 >= 1e6 else f"{_num(mm2 / 100, 2)} {L('см²')}"


# ====================================================================== штамп
STAMP_COLORS = {"СОГЛАСОВАНО": "#12a150", "УТВЕРЖДАЮ": "#2f6bff", "ОТКЛОНЕНО": "#e5372b", "ЧЕРНОВИК": "#7a7f87",
                "КОПИЯ": "#7b3fe4", "ПОЛУЧЕНО": "#2f6bff"}


def stamp_pixmap(text: str, color: str, w: float, h: float, date: str = "", k: float = 4.0) -> pymupdf.Pixmap:
    """Вид штампа (рамка со скруглением, крупная надпись, дата) — растр с прозрачным фоном."""
    from .edits import font_file
    bold = font_file("Arial", True)[0]
    reg = font_file("Arial")[0]
    doc = pymupdf.open()
    pg = doc.new_page(width=w, height=h)
    col = _rgb(color, (0.07, 0.63, 0.31))
    bw = max(1.2, min(w, h) * 0.045)
    pg.draw_rect(pymupdf.Rect(bw, bw, w - bw, h - bw), color=col, width=bw, radius=0.12)
    pg.draw_rect(pymupdf.Rect(bw * 2.6, bw * 2.6, w - bw * 2.6, h - bw * 2.6), color=col, width=bw * 0.45, radius=0.1)
    fb = pymupdf.Font(fontfile=bold)
    main_h = h * (0.46 if date else 0.56)
    size = min(main_h, (w - bw * 8) / max(1e-6, fb.text_length(text, 1)))
    y = h / 2 + size * 0.36 - (h * 0.1 if date else 0)
    pg.insert_text(((w - fb.text_length(text, size)) / 2, y), text, fontsize=size, fontname="B", fontfile=bold, color=col)
    if date:
        fr = pymupdf.Font(fontfile=reg)
        ds = min(h * 0.18, (w - bw * 8) / max(1e-6, fr.text_length(date, 1)))
        pg.insert_text(((w - fr.text_length(date, ds)) / 2, h - bw * 4), date, fontsize=ds, fontname="R", fontfile=reg, color=col)
    pix = pg.get_pixmap(matrix=pymupdf.Matrix(k, k), alpha=True)
    doc.close()
    return pix


def stamp_preview(text: str, color: str = "", w: float = 160, h: float = 56, date: str = "") -> dict:
    pix = stamp_pixmap(text, color or STAMP_COLORS.get(text, "#12a150"), w, h, date)
    return {"png": "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode()}


# ====================================================================== применение правок этапа 4
def apply_extra(page: pymupdf.Page, edits: list[dict], pt, rect, hidden) -> None:
    """Аннотации этапа 4: штампы, выноски, измерения; ветки ответов к заметкам — в edits.apply_edits."""
    from .edits import mark_noprint
    for e in edits:
        t = e["type"]
        if t not in ("stamp", "callout", "measure") or hidden(e):
            continue
        author = e.get("author") or "DocConv Studio"
        if t == "stamp":
            r = pymupdf.Rect(e["rect"]).normalize()
            pix = stamp_pixmap(e.get("text", "СОГЛАСОВАНО"), e.get("color") or STAMP_COLORS.get(e.get("text"), "#12a150"),
                               r.width, r.height, e.get("date", ""))
            if page.rotation:                           # штамп «прямо» для читателя повёрнутой страницы
                pix = _rotate_pixmap(pix, page.rotation)
            a = page.add_stamp_annot(rect(e["rect"]), stamp=pix)
            a.set_info(title=author, content=e.get("text", ""), subject=L("Штамп"))
            mark_noprint(a, e)
            a.update()
        elif t == "callout":
            col = _rgb(e.get("color"), (0.9, 0.2, 0.15))
            size = float(e.get("size") or 10)
            html = "".join(f"<p>{_esc(ln) or '&nbsp;'}</p>" for ln in (e.get("text") or "").split("\n"))
            tip = pt(*e["point"])
            r = rect(e["rect"])
            # излом выноски — у ближнего края рамки
            knee = pymupdf.Point(r.x0 if abs(tip.x - r.x0) < abs(tip.x - r.x1) else r.x1, (r.y0 + r.y1) / 2)
            a = page.add_freetext_annot(r, html, fontsize=size, richtext=True, callout=(tip, knee), line_end=pymupdf.PDF_ANNOT_LE_OPEN_ARROW,
                                        border_color=col, fill_color=(1, 1, 1), border_width=1, rotate=page.rotation,
                                        style=f"font-family: Arial; font-size: {size}pt; color: #{''.join(f'{int(c * 255):02x}' for c in col)}")
            a.set_info(title=author, content=e.get("text", ""))
            mark_noprint(a, e)
            a.update()
        elif t == "measure":
            col = _rgb(e.get("color"), (0.12, 0.42, 1.0))
            label = e.get("label") or measure_label(e["kind"], e["points"], float(e.get("scale") or 1))
            pts = [pt(x, y) for x, y in e["points"]]
            if e["kind"] == "distance":
                a = page.add_line_annot(pts[0], pts[1])
                a.set_line_ends(pymupdf.PDF_ANNOT_LE_OPEN_ARROW, pymupdf.PDF_ANNOT_LE_OPEN_ARROW)
            else:
                a = page.add_polygon_annot(pts)
                a.set_colors(stroke=col, fill=col)
                a.update(fill_color=col, opacity=None)
            a.set_border(width=float(e.get("width") or 1))
            a.set_colors(stroke=col, fill=col if e["kind"] != "distance" else None)
            a.set_info(title=author, content=label, subject=L("Измерение"))
            mark_noprint(a, e)
            a.update(opacity=0.35 if e["kind"] != "distance" else None)
            # подпись значения — отдельной надписью рядом (видна в любой программе)
            xs, ys = [p[0] for p in e["points"]], [p[1] for p in e["points"]]
            cx, cy = (sum(xs) / len(xs), sum(ys) / len(ys)) if e["kind"] != "distance" else ((xs[0] + xs[1]) / 2, (ys[0] + ys[1]) / 2)
            fs = float(e.get("size") or 9)
            from .edits import _font_obj, font_file
            tw = _font_obj(font_file("Arial")[0]).text_length(label, fontsize=fs)
            lr = rect([cx - tw / 2 - 3, cy - fs - 4, cx + tw / 2 + 3, cy - 2])
            hex_ = "#%02x%02x%02x" % tuple(int(c * 255) for c in col)
            t_ = page.add_freetext_annot(lr, f"<p>{_esc(label)}</p>", fontsize=fs, richtext=True, fill_color=(1, 1, 1), rotate=page.rotation,
                                         style=f"font-family: Arial; font-size: {fs}pt; color: {hex_}")
            t_.set_info(title=author, content=label, subject=L("Измерение"))
            mark_noprint(t_, e)
            t_.update()


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _rotate_pixmap(pix: pymupdf.Pixmap, rot: int) -> pymupdf.Pixmap:
    from PIL import Image
    im = Image.frombytes("RGBA", (pix.width, pix.height), pix.samples)
    im = im.rotate(rot, expand=True)                    # против часовой — как derotation страницы
    buf = io.BytesIO(); im.save(buf, "PNG")
    return pymupdf.Pixmap(buf.getvalue())


def add_replies(page: pymupdf.Page, note_annot, e: dict) -> int:
    """Ответы к заметке — аннотации Text с /IRT (ветка обсуждения в Acrobat)."""
    n = 0
    for r in e.get("replies") or []:
        a = page.add_text_annot(note_annot.rect.tl, r.get("text", ""), icon="Comment")
        a.set_irt_xref(note_annot.xref)
        a.set_info(title=r.get("author") or "DocConv Studio", content=r.get("text", ""),
                   creationDate=_pdf_date(r.get("date")), modDate=_pdf_date(r.get("date")))
        a.update()
        n += 1
    return n


def _pdf_date(iso: Optional[str]) -> str:
    try:
        t = dt.datetime.fromisoformat(iso) if iso else dt.datetime.now().astimezone()
    except ValueError:
        t = dt.datetime.now().astimezone()
    off = t.strftime("%z") or "+0000"
    return t.strftime("D:%Y%m%d%H%M%S") + f"{off[:3]}'{off[3:]}'"


def comments(path: str) -> dict:
    """Комментарии файла с ветками: [{page, author, text, date, replies: [...]}] (для проверки и импорта)."""
    out = []
    with pymupdf.open(path) as d:
        for pno, page in enumerate(d):
            annots = [a for a in page.annots() if a.type[0] == pymupdf.PDF_ANNOT_TEXT]
            by_x = {a.xref: a for a in annots}
            roots = [a for a in annots if not a.irt_xref]
            for a in roots:
                reps = [b for b in annots if b.irt_xref == a.xref]
                out.append({"page": pno, "author": a.info.get("title", ""), "text": a.info.get("content", ""),
                            "replies": [{"author": b.info.get("title", ""), "text": b.info.get("content", "")} for b in reps]})
    return {"comments": out}


# ====================================================================== очистка сканов
def _deskew_angle(gray: np.ndarray) -> float:
    from ..ocr import estimate_skew
    try:
        return float(estimate_skew(gray))
    except Exception:
        return 0.0


def _despeckle(dark: np.ndarray, win: int = 5, max_n: int = 3) -> np.ndarray:
    """Одиночные точки (не больше max_n тёмных пикселей в окне win×win) — пятна, не текст."""
    pad = win // 2
    a = np.pad(dark.astype(np.int32), pad)
    ii = a.cumsum(0).cumsum(1)
    ii = np.pad(ii, ((1, 0), (1, 0)))
    h, w = dark.shape
    s = ii[win:win + h, win:win + w] - ii[0:h, win:win + w] - ii[win:win + h, 0:w] + ii[0:h, 0:w]
    return dark & (s <= max_n)


def clean_scan(pages: list[dict], out: str = "", deskew: bool = True, despeckle: bool = True, crop: bool = True,
               dpi: int = 300, progress: Progress = None) -> dict:
    """Выпрямление, удаление пятен, обрезка тёмных краёв и лишних полей. Результат — новый PDF
    (страница на каждую ссылку), размер листа сохраняется, кроме обрезки полей."""
    from PIL import Image
    t0 = time.time()
    if not out:
        d = user_data() / "cleaned"
        d.mkdir(parents=True, exist_ok=True)
        out = str(d / f"clean-{int(time.time() * 1000)}.pdf")
    res = pymupdf.open()
    report = []
    opened: dict[str, pymupdf.Document] = {}
    try:
        for k, pg in enumerate(pages):
            if progress:
                progress(k, len(pages), L("Очистка сканов"))
            src = opened.get(pg["src"]) or opened.setdefault(pg["src"], pymupdf.open(pg["src"]))
            page = src[pg["index"]]
            W, H = page.rect.width, page.rect.height
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            gray = np.asarray(img.convert("L"))
            info = {"skew": 0.0, "specks": 0, "crop": None}
            if crop:
                # тёмные полосы сканера идут вдоль краёв исходного растра — убираем до выпрямления
                arr0 = np.asarray(img).copy()
                d0 = gray < 150
                h0, w0 = d0.shape
                rows, cols = d0.mean(1), d0.mean(0)
                top = next((i for i in range(h0 // 4) if rows[i] < 0.5), 0)
                bot = next((i for i in range(h0 - 1, h0 - h0 // 4, -1) if rows[i] < 0.5), h0 - 1)
                left = next((i for i in range(w0 // 4) if cols[i] < 0.5), 0)
                right = next((i for i in range(w0 - 1, w0 - w0 // 4, -1) if cols[i] < 0.5), w0 - 1)
                if top or left or bot < h0 - 1 or right < w0 - 1:
                    arr0[:top] = 255; arr0[bot + 1:] = 255; arr0[:, :left] = 255; arr0[:, right + 1:] = 255
                    img = Image.fromarray(arr0)
                    gray = np.asarray(img.convert("L"))
            if deskew:
                ang = _deskew_angle(gray)
                if 0.05 < abs(ang) < 15:
                    img = img.rotate(ang, resample=Image.BICUBIC, expand=False, fillcolor=(255, 255, 255))
                    info["skew"] = round(ang, 2)
                    gray = np.asarray(img.convert("L"))
            arr = np.asarray(img).copy()
            dark = gray < 150
            if despeckle:
                # пятно — не больше ~0,3 мм² тёмного в окне ~0,8 мм (точки и запятые мелкого шрифта крупнее)
                win = max(3, int(round(0.8 / 25.4 * dpi)) | 1)
                sp = _despeckle(dark, win, max(2, int((0.3 / 25.4 * dpi) ** 2 * 0.6)))
                info["specks"] = int(sp.sum())
                arr[sp] = 255
                dark = dark & ~sp
            box = (0, 0, arr.shape[1], arr.shape[0])
            if crop:
                # рамка содержимого + поле 5 мм
                h, w = dark.shape
                ys, xs = np.nonzero(dark)
                if len(xs) > 50:
                    m = int(5 / 25.4 * dpi)
                    box = (max(0, xs.min() - m), max(0, ys.min() - m), min(w, xs.max() + m + 1), min(h, ys.max() + m + 1))
                    info["crop"] = [round(v * 72 / dpi, 1) for v in box]
            out_img = Image.fromarray(arr).crop(box)
            mono = float(np.abs(np.asarray(out_img, dtype=np.int16)[..., 0] - np.asarray(out_img, dtype=np.int16)[..., 2]).mean()) < 2.0
            if mono:
                out_img = out_img.convert("L")
            buf = io.BytesIO()
            out_img.save(buf, "JPEG", quality=85, optimize=True) if not mono else out_img.save(buf, "PNG", optimize=True)
            pw, ph = (box[2] - box[0]) * 72 / dpi, (box[3] - box[1]) * 72 / dpi
            np_ = res.new_page(width=pw, height=ph)
            np_.insert_image(np_.rect, stream=buf.getvalue())
            report.append(info)
        res.save(out, garbage=3, deflate=True)
        sizes = [[round(p.rect.width, 2), round(p.rect.height, 2)] for p in res]
    finally:
        res.close()
        for d in opened.values():
            d.close()
    return {"path": out, "pages": report, "sizes": sizes, "seconds": round(time.time() - t0, 2)}


# ====================================================================== автосохранение
def _auto_dir() -> Path:
    d = user_data() / "autosave"
    d.mkdir(parents=True, exist_ok=True)
    return d


def autosave_write(key: str, data: dict) -> dict:
    """Снимок несохранённого документа (ссылки на страницы, правки, закладки, оформление)."""
    key = re.sub(r"[^\w-]", "_", key)[:60]
    f = _auto_dir() / f"{key}.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({**data, "saved": time.time()}, ensure_ascii=False), "utf-8")
    os.replace(tmp, f)
    return {"path": str(f), "size": f.stat().st_size}


def autosave_list() -> dict:
    out = []
    for f in sorted(_auto_dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            d = json.loads(f.read_text("utf-8"))
        except Exception:
            continue
        srcs = {p.get("src") for p in d.get("pages", []) if p.get("src")}
        out.append({"key": f.stem, "title": d.get("title", f.stem), "saved": d.get("saved"), "pages": len(d.get("pages", [])),
                    "missing": [s for s in srcs if not os.path.exists(s)]})
    return {"items": out}


def autosave_read(key: str) -> dict:
    return json.loads((_auto_dir() / f"{re.sub(r'[^\w-]', '_', key)[:60]}.json").read_text("utf-8"))


def autosave_remove(key: str) -> dict:
    f = _auto_dir() / f"{re.sub(r'[^\w-]', '_', key)[:60]}.json"
    if f.exists():
        f.unlink()
    return {"ok": True}


# ====================================================================== текст страницы (озвучивание)
def page_plain(src: str, index: int) -> dict:
    """Текст страницы по абзацам в порядке чтения (для скана — распознанный, если есть)."""
    with pymupdf.open(src) as d:
        page = d[index]
        blocks = [b[4].replace("\xa0", " ").replace("\u00ad", "-").strip() for b in page.get_text("blocks", sort=True) if b[6] == 0]
        text = "\n".join(re.sub(r"\s*\n\s*", " ", b) for b in blocks if b)
        if not text.strip():
            from .search import ocr_words
            ws = ocr_words(src, index, cache_only=True) or []
            lines: dict = {}
            for w in ws:
                lines.setdefault(w[5], []).append(w[4])
            text = "\n".join(" ".join(v) for v in lines.values())
    return {"text": text}
