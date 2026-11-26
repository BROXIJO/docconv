"""Поиск по тексту и по распознанному тексту сканов (OCR), замена по всему документу.

Текстовый слой берётся из PDF; страницы без текста с изображениями распознаются встроенным в
MuPDF движком Tesseract (модели rus+eng). Результат OCR кэшируется на диске по файлу и номеру
страницы, поэтому повторный поиск, разметка и «Распознать текст» не распознают страницу заново.

Координаты — пункты видимой страницы исходного файла (верх-лево), как у правок.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Callable, Optional

import pymupdf

from ..paths import user_data

Progress = Optional[Callable[[int, int, str], None]]
OCR_DPI = 300
_lock = threading.Lock()


# ====================================================================== ключи и кэши
def file_key(path: str) -> str:
    st = os.stat(path)
    return hashlib.sha1(f"{os.path.abspath(path)}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]


def _ocr_dir() -> Path:
    d = user_data() / "ocr_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ocr_file(src: str, index: int, lang: str) -> Path:
    return _ocr_dir() / f"{file_key(src)}-{index}-{lang.replace('+', '_')}.json"


def ocr_langs() -> dict:
    """Установленные модели распознавания: {"langs": ["deu", "eng", …]}."""
    return {"langs": sorted(p.stem for p in Path(tessdata()).glob("*.traineddata") if p.stem != "osd")}


def _lang(lang: str) -> str:
    """Оставить только установленные модели (неизвестный язык не должен ронять распознавание)."""
    have = set(ocr_langs()["langs"])
    ok = [x for x in (lang or "").split("+") if x in have]
    return "+".join(dict.fromkeys(ok)) or ("rus+eng" if {"rus", "eng"} <= have else "eng")


def tessdata() -> str:
    from ..ocr import tessdata_dir
    return str(tessdata_dir())


def vis_matrix(page: pymupdf.Page):
    """Координаты извлечения (неповёрнутая страница) → видимая страница."""
    return page.rotation_matrix if page.rotation else None


def _vr(m, b) -> list:
    r = (pymupdf.Rect(b) * m).normalize() if m else pymupdf.Rect(b)
    return [round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)]


def needs_ocr(page: pymupdf.Page) -> bool:
    """Страница без текстового слоя, но с изображением заметной площади (скан)."""
    if page.get_text("text").strip():
        return False
    area = abs(page.rect)
    covered = 0.0
    for im in page.get_image_info():
        covered += abs(pymupdf.Rect(im["bbox"]) & page.rect)
    return covered > area * 0.15


def ocr_words(src: str, index: int, lang: str = "rus+eng", page: Optional[pymupdf.Page] = None,
              cache_only: bool = False) -> Optional[list]:
    """Слова скана: [[x0, y0, x1, y1, текст, "блок.строка"], …] в видимых координатах (с кэшем)."""
    lang = _lang(lang)
    f = _ocr_file(src, index, lang)
    if f.exists():
        try:
            return json.loads(f.read_text("utf-8"))["words"]
        except Exception:
            pass
    if cache_only:
        return None
    own = page is None
    doc = pymupdf.open(src) if own else None
    try:
        pg = doc[index] if own else page
        if pg.rotation:
            # MuPDF распознаёт страницу без учёта поворота (скан «боком» даёт мусор): растр в видимой
            # ориентации кладём на временную страницу того же видимого размера и распознаём её
            pix = pg.get_pixmap(dpi=OCR_DPI, colorspace=pymupdf.csGRAY, alpha=False)
            tmp = pymupdf.open()
            tp_page = tmp.new_page(width=pg.rect.width, height=pg.rect.height)
            tp_page.insert_image(tp_page.rect, pixmap=pix)
        else:
            tmp, tp_page = None, pg
        try:
            with _lock:
                tp = tp_page.get_textpage_ocr(language=lang, dpi=OCR_DPI, full=True, tessdata=tessdata())
            words = [[round(w[0], 2), round(w[1], 2), round(w[2], 2), round(w[3], 2), w[4], f"{w[5]}.{w[6]}"]
                     for w in tp_page.get_text("words", textpage=tp) if w[4].strip()]
        finally:
            if tmp:
                tmp.close()
    finally:
        if own:
            doc.close()
    f.write_text(json.dumps({"words": words, "lang": lang, "dpi": OCR_DPI}, ensure_ascii=False), "utf-8")
    return words


# ====================================================================== текст страницы с координатами знаков
class PageText:
    """Строка текста страницы и рамки знаков (для точной подсветки и сокрытия части слова)."""
    __slots__ = ("text", "boxes", "ocr")

    def __init__(self, text: str, boxes: list, ocr: bool):
        self.text, self.boxes, self.ocr = text, boxes, ocr


_text_cache: "OrderedDict[tuple, PageText]" = OrderedDict()


def _from_page(page: pymupdf.Page) -> PageText:
    m = vis_matrix(page)
    chars, boxes = [], []
    d = page.get_text("rawdict", flags=pymupdf.TEXT_PRESERVE_LIGATURES | pymupdf.TEXT_PRESERVE_WHITESPACE
                      | pymupdf.TEXT_MEDIABOX_CLIP)
    for b in d["blocks"]:
        for ln in b.get("lines", []):
            if chars and chars[-1] != " ":
                chars.append(" ")
                boxes.append(None)
            for s in ln["spans"]:
                for c in s["chars"]:
                    # мягкий перенос в PDF из многих программ — это видимый дефис (общий глиф)
                    ch = c["c"].replace("\xa0", " ").replace("­", "-")
                    if not ch:
                        continue
                    chars.append(ch)
                    boxes.append(_vr(m, c["bbox"]))
    return PageText("".join(chars), boxes, False)


def _from_words(words: list) -> PageText:
    """Слова OCR → знаки с рамками по доле ширины слова."""
    chars, boxes = [], []
    prev_line = None
    for x0, y0, x1, y1, t, line in words:
        if chars:
            chars.append(" ")
            boxes.append(None)
        n = max(1, len(t))
        for i, ch in enumerate(t):
            chars.append(ch)
            boxes.append([round(x0 + (x1 - x0) * i / n, 2), y0, round(x0 + (x1 - x0) * (i + 1) / n, 2), y1])
        prev_line = line
    return PageText("".join(chars), boxes, True)


def page_text(doc: pymupdf.Document, src: str, index: int, ocr: str = "cache", lang: str = "rus+eng") -> PageText:
    """ocr: "no" — только текстовый слой; "cache" — плюс уже распознанное; "run" — распознать при нужде."""
    key = (src, index, file_key(src), ocr != "no", lang)
    pt = _text_cache.get(key)
    if pt is not None:
        _text_cache.move_to_end(key)
        if not (pt.text == "" and ocr == "run"):
            return pt
    page = doc[index]
    pt = _from_page(page)
    if not pt.text.strip() and ocr != "no":
        words = ocr_words(src, index, lang, page, cache_only=(ocr == "cache") or not needs_ocr(page))
        if words:
            pt = _from_words(words)
    _text_cache[key] = pt
    while len(_text_cache) > 4000:
        _text_cache.popitem(last=False)
    return pt


# ====================================================================== шаблон
PRESETS = {
    "email": r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
    "phone": r"(?<!\d)(?:\+7|8)[\s(-]*\d{3}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}(?!\d)",
    "card": r"(?<!\d)(?:\d{4}[ -]?){3}\d{4}(?!\d)",
    "inn": r"(?<!\d)(?:\d{10}|\d{12})(?!\d)",
    "snils": r"(?<!\d)\d{3}-\d{3}-\d{3}[ -]\d{2}(?!\d)",
    "passport": r"(?<!\d)\d{2}\s?\d{2}\s?№?\s?\d{6}(?!\d)",
    "date": r"(?<!\d)\d{1,2}[./]\d{1,2}[./]\d{2,4}(?!\d)",
}


def compile_query(query: str, regex: bool = False, case: bool = False, whole: bool = False,
                  presets: Optional[list] = None) -> re.Pattern:
    parts = []
    if query:
        src = query if regex else r"\s+".join(re.escape(w) for w in query.split())
        if whole:
            src = rf"(?<!\w)(?:{src})(?!\w)"
        parts.append(src)
    for p in presets or []:
        parts.append(PRESETS[p])
    if not parts:
        raise ValueError("Пустой запрос.")
    try:
        return re.compile("|".join(f"(?:{p})" for p in parts), 0 if case else re.IGNORECASE)
    except re.error as e:
        raise ValueError(f"Ошибка в регулярном выражении: {e}") from None


def match_rects(pt: PageText, a: int, b: int) -> list:
    """Рамки знаков [a, b) → прямоугольники по строкам."""
    out = []
    for bx in pt.boxes[a:b]:
        if bx is None:
            continue
        if out:
            r = out[-1]
            same_line = abs((r[1] + r[3]) / 2 - (bx[1] + bx[3]) / 2) < max(2.0, (r[3] - r[1]) * 0.45) and bx[0] >= r[0] - 1
            if same_line:
                r[0], r[1], r[2], r[3] = min(r[0], bx[0]), min(r[1], bx[1]), max(r[2], bx[2]), max(r[3], bx[3])
                continue
        out.append(list(bx))
    return [[round(v, 2) for v in r] for r in out]


def _context(text: str, a: int, b: int, n: int = 40) -> list:
    s = max(0, a - n)
    e = min(len(text), b + n)
    return [("…" if s > 0 else "") + text[s:a], text[a:b], text[b:e] + ("…" if e < len(text) else "")]


# ====================================================================== поиск по документу
def search(pages: list[dict], query: str = "", regex: bool = False, case: bool = False, whole: bool = False,
           ocr: str = "cache", lang: str = "rus+eng", presets: Optional[list] = None, limit: int = 20000,
           progress: Progress = None) -> dict:
    """Поиск по страницам документа редактора. ocr: "no" | "cache" | "run".
    Возвращает попадания и номера страниц-сканов без текста (их можно распознать)."""
    t0 = time.time()
    rx = compile_query(query, regex, case, whole, presets)
    hits, need_ocr, ocr_pages = [], [], 0
    opened: dict[str, pymupdf.Document] = {}
    try:
        total = len(pages)
        for i, pg in enumerate(pages):
            if pg.get("kind", "pdf") != "pdf":
                continue
            src = pg["src"]
            d = opened.get(src) or opened.setdefault(src, pymupdf.open(src))
            pt = page_text(d, src, pg["index"], ocr, lang)
            if pt.ocr:
                ocr_pages += 1
            elif not pt.text.strip() and ocr != "run" and needs_ocr(d[pg["index"]]):
                need_ocr.append(i)
            for m in rx.finditer(pt.text):
                if m.end() == m.start():
                    continue
                rects = match_rects(pt, m.start(), m.end())
                if rects:
                    hits.append({"i": i, "rects": rects, "ctx": _context(pt.text, m.start(), m.end()), "ocr": pt.ocr})
                if len(hits) >= limit:
                    break
            if progress and (i % 20 == 0 or ocr == "run"):
                progress(i + 1, total, "Распознавание и поиск" if ocr == "run" else "Поиск")
            if len(hits) >= limit:
                break
    finally:
        for d in opened.values():
            d.close()
    return {"hits": hits, "count": len(hits), "need_ocr": need_ocr, "ocr_pages": ocr_pages,
            "truncated": len(hits) >= limit, "seconds": round(time.time() - t0, 3)}


def ocr_pages(pages: list[dict], lang: str = "rus+eng", force: bool = False, progress: Progress = None) -> dict:
    """Распознать страницы-сканы (результат — в кэш). Возвращает номера распознанных страниц."""
    t0 = time.time()
    done, skipped, words_total = [], [], 0
    opened: dict[str, pymupdf.Document] = {}
    try:
        for i, pg in enumerate(pages):
            if pg.get("kind", "pdf") != "pdf":
                continue
            src = pg["src"]
            d = opened.get(src) or opened.setdefault(src, pymupdf.open(src))
            page = d[pg["index"]]
            if not force and not needs_ocr(page):
                skipped.append(i)
                continue
            if progress:
                progress(i, len(pages), "Распознавание текста")
            w = ocr_words(src, pg["index"], lang, page)
            words_total += len(w or [])
            done.append(i)
    finally:
        for d in opened.values():
            d.close()
    _text_cache.clear()
    return {"pages": done, "skipped": skipped, "words": words_total, "seconds": round(time.time() - t0, 3)}


# ====================================================================== невидимый текстовый слой (OCR)
OCR_FONT = "DCOCR"


def _ocr_font_path() -> str:
    from .edits import font_file
    return font_file("Arial")[0]


def insert_text_layer(page: pymupdf.Page, words: list) -> int:
    """Невидимый текст (режим 3) поверх скана: каждое слово — по месту и ширине распознанного,
    поэтому поиск, выделение и копирование в любой программе попадают в нужное место.
    Один поток содержимого на страницу (вставка по словам через insert_text в ~100 раз медленнее)."""
    if not words:
        return 0
    from .edits import _font_obj, use_font
    path = use_font(_ocr_font_path())
    font = _font_obj(path)
    page.insert_font(fontname=OCR_FONT, fontfile=path)
    page.wrap_contents()
    # видимая страница → пространство PDF (низ-лево, без поворота)
    M = (page.derotation_matrix if page.rotation else pymupdf.Identity) * ~page.transformation_matrix
    lin = pymupdf.Matrix(M.a, M.b, M.c, M.d, 0, 0)
    ex, ey = pymupdf.Point(1, 0) * lin, pymupdf.Point(0, -1) * lin
    out = ["q BT 3 Tr"]
    n = 0
    for x0, y0, x1, y1, text, *_ in words:
        gids = []
        for ch in text:
            g = font.has_glyph(ord(ch))
            gids.append(g if g else font.has_glyph(0x3F))
        if not gids:
            continue
        h = max(1.0, y1 - y0)
        size = h * 0.92
        natural = font.text_length(text, fontsize=size)
        tz = 100.0 * (x1 - x0) / natural if natural > 0 else 100.0
        P = pymupdf.Point(x0, y1 - h * 0.21) * M                 # базовая линия ≈ низ рамки − нижний вынос
        out.append(f"/{OCR_FONT} {size:.2f} Tf {tz:.2f} Tz {ex.x:.4f} {ex.y:.4f} {ey.x:.4f} {ey.y:.4f} {P.x:.2f} {P.y:.2f} Tm "
                   f"<{''.join(f'{g:04X}' for g in gids)}> Tj")
        n += 1
    out.append("ET Q")
    doc = page.parent
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, "\n".join(out).encode("latin-1"))
    kind, val = doc.xref_get_key(page.xref, "Contents")
    old = [int(x) for x in re.findall(r"(\d+) 0 R", val)] if kind in ("xref", "array") else []
    doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{x} 0 R" for x in [*old, xref]) + "]")
    return n


# ====================================================================== замена по всему документу
def replace_plan(pages: list[dict], query: str, repl: str, regex: bool = False, case: bool = False,
                 whole: bool = False) -> dict:
    """Замена текста: для каждой изменённой строки — правка «textedit» (как ручная правка строки).
    Строки, уже изменённые в редакторе, заменяются в их текущем тексте. Возвращает для каждой
    затронутой страницы полный новый список правок."""
    from .edits import page_objects
    rx = compile_query(query, regex, case, whole)
    if not regex:
        repl = repl.replace("\\", "\\\\")
    out, count = [], 0
    for i, pg in enumerate(pages):
        if pg.get("kind", "pdf") != "pdf":
            continue
        edits = list(pg.get("edits") or [])
        by_span = {e.get("span"): k for k, e in enumerate(edits) if e.get("type") == "textedit"}
        objs = None
        changed = False
        # быстрый отсев по тексту страницы
        if not any(rx.search(e.get("text", "")) for e in edits if e.get("type") == "textedit"):
            with pymupdf.open(pg["src"]) as d:
                if not rx.search(d[pg["index"]].get_text("text").replace("\xa0", " ")):
                    continue
        objs = page_objects(pg["src"], pg["index"])
        for si, sp in enumerate(objs["spans"]):
            k = by_span.get(si)
            cur = edits[k]["text"] if k is not None else sp["text"]
            new, n = rx.subn(repl, cur)
            if not n or new == cur:
                continue
            count += n
            changed = True
            if k is not None:
                edits[k] = {**edits[k], "text": new}
            else:
                edits.append({"id": f"r{i}_{si}_{int(time.time() * 1000) % 100000}", "type": "textedit", "span": si,
                              "rect": sp["bbox"], "origin": sp["origin"], "text": new, "orig": sp["text"],
                              "font": sp["font"], "size": sp["size"], "orig_size": sp["size"], "color": sp["color"],
                              "bold": sp["bold"], "italic": sp["italic"]})
        if changed:
            out.append({"i": i, "edits": edits})
    return {"pages": out, "count": count}
