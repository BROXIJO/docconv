"""OCR сканов (Tesseract) с сохранением координат слов и уверенности распознавания.

Этапы:
 1. выравнивание наклона (по профилю проекций);
 2. цветные элементы (синие печати, подписи) → прозрачные графические слои на своих координатах;
 3. длинные линии (рамки, таблицы, подчёркивания) → векторные отрезки, чтобы работало
    распознавание таблиц и чтобы линии не мешали OCR;
 4. OCR по «очищенному» изображению; слова с координатами и уверенностью.
"""
from __future__ import annotations

import io
import os
import re
import shutil
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image

from .fonts import FontIndex
from .model import (PT_TO_MM, Char, DocumentModel, ImageItem, Issue, PageModel, Segment, TextBlock,
                    TextLine, TextSpan, VectorPath)

from .paths import tessdata_src, tesseract_exe, user_data
LOW_CONF = 70.0
DESCENDERS = set("руфдцщзqypgj,;()[]{}|")
TALL = set("АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789бйёdfhklbt№")


def tessdata_dir() -> Path:
    """Tesseract на Windows плохо переносит не-ASCII пути — копируем модели в ASCII-каталог."""
    src = tessdata_src()
    try:
        str(src).encode("ascii")
        return src
    except UnicodeEncodeError:
        dst = user_data() / "tessdata"
        dst.mkdir(parents=True, exist_ok=True)
        for f in src.glob("*.traineddata"):
            t = dst / f.name
            if not t.exists() or t.stat().st_size != f.stat().st_size:
                shutil.copy2(f, t)
        return dst


def available() -> bool:
    return tesseract_exe() is not None


# ------------------------------------------------------------------ наклон
def estimate_skew(gray: np.ndarray) -> float:
    """Угол (градусы) для PIL.rotate, выравнивающий строки текста."""
    small = Image.fromarray(((gray < 140) * 255).astype(np.uint8)).reduce(4)

    def score(a):
        r = np.asarray(small.rotate(a, resample=Image.NEAREST), dtype=np.float32)
        return float(np.var(r.sum(axis=1)))

    best = max(np.arange(-3, 3.01, 0.25), key=score)
    best = max(np.arange(best - 0.25, best + 0.251, 0.02), key=score)
    return round(float(best), 2)


# ------------------------------------------------------------------ цвет
def _color_mask(rgb: np.ndarray) -> np.ndarray:
    mx, mn = rgb.max(axis=2).astype(int), rgb.min(axis=2).astype(int)
    return ((mx - mn) > 35) & (mn < 220)


def _components(mask: np.ndarray, k: int = 8, min_cells: int = 4, join_mm_px: int = 40):
    """Связные области цветных пикселей; близкие области объединяются."""
    h, w = mask.shape
    gh, gw = h // k, w // k
    g = mask[: gh * k, : gw * k].reshape(gh, k, gw, k).sum(axis=(1, 3)) > 2
    seen = np.zeros_like(g)
    boxes = []
    for y in range(gh):
        for x in range(gw):
            if g[y, x] and not seen[y, x]:
                stack, cells = [(y, x)], []
                seen[y, x] = True
                while stack:
                    cy, cx = stack.pop()
                    cells.append((cy, cx))
                    for dy in range(-3, 4):
                        for dx in range(-3, 4):
                            ny, nx = cy + dy, cx + dx
                            if 0 <= ny < gh and 0 <= nx < gw and g[ny, nx] and not seen[ny, nx]:
                                seen[ny, nx] = True
                                stack.append((ny, nx))
                if len(cells) >= min_cells:
                    ys = [c[0] for c in cells]
                    xs = [c[1] for c in cells]
                    boxes.append([min(xs) * k, min(ys) * k, (max(xs) + 1) * k, (max(ys) + 1) * k])
    merged = True
    while merged:  # подпись из нескольких росчерков — один слой
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                if (a[0] - join_mm_px <= b[2] and b[0] - join_mm_px <= a[2]
                        and a[1] - join_mm_px <= b[3] and b[1] - join_mm_px <= a[3]):
                    boxes[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    del boxes[j]
                    merged = True
                    break
            if merged:
                break
    return boxes


# ------------------------------------------------------------------ линии
def _runs(binary: np.ndarray, min_len: int):
    """Горизонтальные серии тёмных пикселей длиной ≥ min_len: (строка, x0, x1)."""
    out = []
    for y in range(binary.shape[0]):
        row = binary[y]
        if row.sum() < min_len:
            continue
        d = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
        starts, ends = np.where(d == 1)[0], np.where(d == -1)[0]
        for s, e in zip(starts, ends):
            if e - s >= min_len:
                out.append((y, s, e))
    return out


def _group_runs(runs):
    lines = []  # [y0, y1, x0, x1]
    for y, s, e in runs:
        for ln in lines:
            if y - ln[1] <= 1 and min(e, ln[3]) - max(s, ln[2]) > 0.8 * (e - s):
                ln[1] = y
                ln[2], ln[3] = min(ln[2], s), max(ln[3], e)
                break
        else:
            lines.append([y, y, s, e])
    return lines


def detect_lines(binary: np.ndarray, px_mm: float, min_mm: float = 15.0):
    """Длинные горизонтальные и вертикальные линии скана → (сегменты в мм, маска для удаления)."""
    min_len = int(min_mm / px_mm)
    erase = np.zeros_like(binary)
    segs = []
    for orient, img in (("H", binary), ("V", binary.T)):
        for y0, y1, x0, x1 in _group_runs(_runs(img, min_len)):
            th = (y1 - y0 + 1)
            if th * px_mm > 1.5:      # толстое пятно, не линия
                continue
            yc = (y0 + y1 + 1) / 2 * px_mm
            if orient == "H":
                segs.append(Segment(x0 * px_mm, yc, x1 * px_mm, yc, round(th * px_mm, 3), "#000000", "H"))
                erase[max(0, y0 - 1): y1 + 2, x0:x1] = True
            else:
                segs.append(Segment(yc, x0 * px_mm, yc, x1 * px_mm, round(th * px_mm, 3), "#000000", "V"))
                erase[x0:x1, max(0, y0 - 1): y1 + 2] = True
    return segs, erase


# ------------------------------------------------------------------ OCR
def ocr_page(pdf_path: str, pm: PageModel, model: DocumentModel, dpi: int = 300,
             font_family: str = "Times New Roman", deskew: bool = True) -> list[tuple[ImageItem, bytes]]:
    """Распознаёт страницу-скан: заполняет pm.blocks/segments/paths, возвращает цветные слои."""
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = str(tesseract_exe())   # окно консоли pytesseract скрывает сам
    doc = pymupdf.open(pdf_path)
    pix = doc[pm.index].get_pixmap(dpi=dpi)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    px_mm = 25.4 / dpi

    angle = estimate_skew(np.asarray(img.convert("L"))) if deskew else 0.0
    if abs(angle) >= 0.05:
        img = img.rotate(angle, resample=Image.BICUBIC, fillcolor=(255, 255, 255))
    rgb = np.asarray(img)

    # цветные слои: печати и подписи
    mask = _color_mask(rgb)
    layers = []
    for (x0, y0, x1, y1) in _components(mask):
        pad = 6
        x0, y0 = max(0, x0 - pad), max(0, y0 - pad)
        x1, y1 = min(rgb.shape[1], x1 + pad), min(rgb.shape[0], y1 + pad)
        crop = rgb[y0:y1, x0:x1]
        sat = crop.max(axis=2).astype(int) - crop.min(axis=2).astype(int)
        alpha = np.clip((sat - 20) * 5, 0, 255).astype(np.uint8)
        buf = io.BytesIO()
        Image.fromarray(np.dstack([crop, alpha]), "RGBA").save(buf, "PNG")
        layers.append((ImageItem(bbox=(x0 * px_mm, y0 * px_mm, x1 * px_mm, y1 * px_mm), xref=0,
                                 width_px=x1 - x0, height_px=y1 - y0, colorspace="RGBA", bpc=8,
                                 has_alpha=True, angle_deg=0.0, dpi=(dpi, dpi)), buf.getvalue()))

    # серое по максимальному каналу: цветные чернила светлеют, чёрный текст остаётся
    gray = rgb.max(axis=2).astype(np.uint8).copy()
    gray[mask & (gray > 100)] = 255          # светлые цветные чернила убираем полностью
    segs, erase = detect_lines(gray < 128, px_mm)
    gray[erase] = 255
    layer_boxes = [it.bbox for it, _ in layers]
    pm.segments = []
    pm.paths = []
    for i, s in enumerate(segs):
        s.path_index = i
        pm.segments.append(s)
        pm.paths.append(VectorPath(i, (min(s.x0, s.x1), min(s.y0, s.y1), max(s.x0, s.x1), max(s.y0, s.y1)),
                                   [["l", s.x0, s.y0, s.x1, s.y1]], "#000000", None, s.width_mm,
                                   None, False, False, 1.0, 1.0, i))

    data = pytesseract.image_to_data(
        Image.fromarray(gray), lang="rus+eng",
        config=f"--psm 3 --tessdata-dir {tessdata_dir().as_posix()} -c preserve_interword_spaces=1",
        output_type=pytesseract.Output.DICT)

    lines: dict[tuple, list[dict]] = {}
    dropped = 0
    for i, txt in enumerate(data["text"]):
        t = txt.strip()
        if data["level"][i] != 5 or not t:
            continue
        conf = float(data["conf"][i])
        if conf < 30 and (re.search(r"(.)\1{4,}", t) or not re.search(r"\w", t)):
            dropped += 1          # мусор от линий/пятен
            continue
        cx = (data["left"][i] + data["width"][i] / 2) * px_mm
        cy = (data["top"][i] + data["height"][i] / 2) * px_mm
        if conf < 50 and any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in layer_boxes):
            dropped += 1          # остатки печати/подписи
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append({
            "t": t, "conf": conf,
            "x0": data["left"][i] * px_mm, "y0": data["top"][i] * px_mm,
            "x1": (data["left"][i] + data["width"][i]) * px_mm,
            "y1": (data["top"][i] + data["height"][i]) * px_mm,
        })

    idx = FontIndex.get()
    face = idx.face_by_family(font_family, False, False)
    pdf_font = font_family.replace(" ", "") + ("PSMT" if "Times" in font_family else "")
    low = 0
    pm.blocks = []
    for key in sorted(lines, key=lambda k: (min(w["y0"] for w in lines[k]), k)):
        words = sorted(lines[key], key=lambda w: w["x0"])
        plain = [w for w in words if not (set(w["t"]) & DESCENDERS)]
        base = float(np.median([w["y1"] for w in (plain or words)]))
        if not plain:
            base -= 0.2 * (base - min(w["y0"] for w in words))
        tall = [base - w["y0"] for w in words if set(w["t"]) & TALL]
        cap = float(np.median(tall)) if tall else (base - min(w["y0"] for w in words)) * 1.4
        size_h = cap / 0.68 / PT_TO_MM           # по высоте прописных (завышается растеканием краски)
        # по ширине слов: надёжнее — ширина набора в шрифте известна точно
        ratios = []
        if face:
            for w in words:
                if len(w["t"]) >= 3:
                    nat = idx.text_width_mm(face, w["t"], 1.0)
                    if nat > 0:
                        ratios.append((w["x1"] - w["x0"]) / nat)
        size_w = float(np.median(ratios)) if ratios else size_h
        size = size_w if abs(size_w - size_h) < 0.25 * size_h else size_h
        size_pt = max(4.0, round(size * 2) / 2)
        top = base - cap
        line = TextLine(bbox=(words[0]["x0"], top, words[-1]["x1"], max(w["y1"] for w in words)),
                        baseline=round(base, 3), angle_deg=0.0, wmode=0)
        for j, w in enumerate(words):
            adv = [idx.advance_em(face, c) or 0.5 for c in w["t"]] if face else [1.0] * len(w["t"])
            scale = (w["x1"] - w["x0"]) / (sum(adv) or 1)
            chars, x = [], w["x0"]
            for c, a in zip(w["t"], adv):
                chars.append(Char(c, round(x, 3), round(x + a * scale, 3),
                                  (round(x, 3), round(top, 3), round(x + a * scale, 3), round(base + 0.3 * cap, 3))))
                x += a * scale
            if j < len(words) - 1:
                nx = words[j + 1]["x0"]
                chars.append(Char(" ", round(x, 3), round(nx, 3), (round(x, 3), round(top, 3), round(nx, 3), round(base, 3))))
            span = TextSpan(text="".join(c.c for c in chars), bbox=(w["x0"], w["y0"], w["x1"], w["y1"]),
                            origin=(w["x0"], round(base, 3)), font=pdf_font, font_xref=0, size_pt=size_pt,
                            bold=False, italic=False, color="#000000", alpha=1.0, ascender=0.9,
                            descender=-0.22, chars=chars, conf=w["conf"])
            low += w["conf"] < LOW_CONF
            line.spans.append(span)
        pm.blocks.append(TextBlock(bbox=line.bbox, lines=[line]))
    _smooth_sizes(pm)
    pm.char_count = sum(len(s.chars) for s in pm.spans())
    pm.ocr_done = True
    n_words = sum(len(v) for v in lines.values())
    model.issues.append(Issue("info" if low == 0 else "warning", "ocr",
        f"Стр. {pm.index + 1}: OCR — {n_words} слов, из них {low} с низкой уверенностью (< {LOW_CONF:.0f} %), "
        f"они подсвечены. Наклон скана исправлен на {angle:+.2f}°. Линий: {len(segs)}, "
        f"цветных слоёв (печати/подписи): {len(layers)}, отброшено мусорных фрагментов: {dropped}.", pm.index))
    return layers


def _smooth_sizes(pm: PageModel):
    """Соседние строки с близким кеглем — один кегль (медиана), как в исходном наборе."""
    lines = pm.lines()
    i = 0
    while i < len(lines):
        j = i
        while j + 1 < len(lines) and abs(lines[j + 1].spans[0].size_pt - lines[i].spans[0].size_pt) <= 1.0 \
                and 0 < lines[j + 1].baseline - lines[j].baseline < 10:
            j += 1
        if j > i:
            m = round(float(np.median([l.spans[0].size_pt for l in lines[i:j + 1]])) * 2) / 2
            for l in lines[i:j + 1]:
                for s in l.spans:
                    s.size_pt = m
        i = j + 1
