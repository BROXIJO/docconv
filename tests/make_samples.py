"""Генератор синтетических тестовых PDF с заранее известной (эталонной) геометрией.

Для каждого файла рядом пишется <имя>.truth.json: позиции текстов (базовая линия),
отрезков линий, изображений и сетки таблиц в миллиметрах от левого верхнего угла.
По этим эталонам измеряется точность парсера и, позже, экспорта.

Запуск:  .venv\\Scripts\\python.exe tests\\make_samples.py
"""
from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

MM = 72 / 25.4  # пунктов в миллиметре
OUT = Path(__file__).resolve().parent / "samples"
WINFONTS = Path(r"C:\Windows\Fonts")
FONT_FILES = {
    "arial": WINFONTS / "arial.ttf",
    "arial_b": WINFONTS / "arialbd.ttf",
    "arial_i": WINFONTS / "ariali.ttf",
    "times": WINFONTS / "times.ttf",
    "times_b": WINFONTS / "timesbd.ttf",
    "gost_i": WINFONTS / "GOST Common Italic.ttf",
}

THIN = 0.25   # мм, тонкая линия
THICK = 0.7   # мм, основная линия (ГОСТ 2.303)


class Sheet:
    """Одна страница + накопление эталонной геометрии."""

    def __init__(self, doc: pymupdf.Document, w_mm: float, h_mm: float):
        self.page = doc.new_page(width=w_mm * MM, height=h_mm * MM)
        self.truth: dict = {
            "page": {"width_mm": w_mm, "height_mm": h_mm},
            "texts": [], "segments": [], "images": [], "tables": [],
        }
        self._fonts: dict[str, pymupdf.Font] = {}

    def font(self, key: str) -> pymupdf.Font:
        if key not in self._fonts:
            self._fonts[key] = pymupdf.Font(fontfile=str(FONT_FILES[key]))
        return self._fonts[key]

    def text_width(self, s: str, font: str, size: float) -> float:
        return self.font(font).text_length(s, fontsize=size) / MM

    def text(self, x: float, y: float, s: str, font="arial", size=10.0,
             align="left", color=(0, 0, 0)) -> float:
        """x, y в мм; y — базовая линия. align задаёт, к чему относится x."""
        w = self.text_width(s, font, size)
        if align == "right":
            x -= w
        elif align == "center":
            x -= w / 2
        self.page.insert_text((x * MM, y * MM), s, fontsize=size, fontname=font,
                              fontfile=str(FONT_FILES[font]), color=color)
        self.truth["texts"].append({
            "text": s, "x_mm": round(x, 3), "baseline_mm": round(y, 3),
            "width_mm": round(w, 3), "font": font, "size_pt": size,
        })
        return w

    def line(self, x0, y0, x1, y1, width=THIN, color=(0, 0, 0), dashes=None, record=True):
        sh = self.page.new_shape()
        sh.draw_line((x0 * MM, y0 * MM), (x1 * MM, y1 * MM))
        sh.finish(width=width * MM, color=color, dashes=dashes)
        sh.commit()
        if record:
            self.truth["segments"].append({
                "x0": x0, "y0": y0, "x1": x1, "y1": y1, "width_mm": width,
                "dashed": bool(dashes),
            })

    def rect(self, x0, y0, x1, y1, width=THIN):
        self.line(x0, y0, x1, y0, width)
        self.line(x1, y0, x1, y1, width)
        self.line(x1, y1, x0, y1, width)
        self.line(x0, y1, x0, y0, width)

    def wrap(self, s: str, font: str, size: float, max_w: float) -> list[str]:
        lines, cur = [], ""
        for word in s.split():
            cand = f"{cur} {word}".strip()
            if not cur or self.text_width(cand, font, size) <= max_w:
                cur = cand
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
        return lines

    def image(self, x0, y0, x1, y1, path: Path, kind: str):
        self.page.insert_image(pymupdf.Rect(x0 * MM, y0 * MM, x1 * MM, y1 * MM),
                               filename=str(path), keep_proportion=False, overlay=True)
        self.truth["images"].append({"bbox_mm": [x0, y0, x1, y1], "kind": kind, "has_alpha": True})

    # ---------- таблица ----------
    def table(self, x0: float, y0: float, col_w: list[float], row_h: list[float],
              cells: list[dict], outer=THICK, inner=THIN, pad=1.5, name="table"):
        """cells: {r, c, rs=1, cs=1, text, align='left|right|center', font, size}.
        Рисует границы ячеек (с объединениями) и текст, пишет эталон сетки."""
        xs = [x0]
        for w in col_w:
            xs.append(xs[-1] + w)
        ys = [y0]
        for h in row_h:
            ys.append(ys[-1] + h)
        edges: set[tuple] = set()
        for cell in cells:
            r, c = cell["r"], cell["c"]
            rs, cs = cell.get("rs", 1), cell.get("cs", 1)
            cx0, cx1, cy0, cy1 = xs[c], xs[c + cs], ys[r], ys[r + rs]
            edges.add((cx0, cy0, cx1, cy0))
            edges.add((cx0, cy1, cx1, cy1))
            edges.add((cx0, cy0, cx0, cy1))
            edges.add((cx1, cy0, cx1, cy1))
        for (ax, ay, bx, by) in sorted(edges):
            is_outer = (ay == by and ay in (ys[0], ys[-1])) or (ax == bx and ax in (xs[0], xs[-1]))
            self.line(ax, ay, bx, by, outer if is_outer else inner)
        for cell in cells:
            txt = cell.get("text", "")
            if not txt:
                continue
            r, c = cell["r"], cell["c"]
            rs, cs = cell.get("rs", 1), cell.get("cs", 1)
            cx0, cx1, cy0, cy1 = xs[c], xs[c + cs], ys[r], ys[r + rs]
            font, size = cell.get("font", "arial"), cell.get("size", 9)
            align = cell.get("align", "left")
            lines = self.wrap(txt, font, size, cx1 - cx0 - 2 * pad)
            lh = size * 1.15 / MM
            block_h = lh * (len(lines) - 1)
            cap = size * 0.716 / MM  # высота прописных Arial
            base0 = (cy0 + cy1) / 2 - block_h / 2 + cap / 2
            for i, ln in enumerate(lines):
                bx = {"left": cx0 + pad, "right": cx1 - pad, "center": (cx0 + cx1) / 2}[align]
                self.text(bx, base0 + i * lh, ln, font, size, align)
        self.truth["tables"].append({
            "name": name, "x_mm": [round(v, 3) for v in xs], "y_mm": [round(v, 3) for v in ys],
            "cells": [{k: v for k, v in cell.items() if k in ("r", "c", "rs", "cs", "text")} for cell in cells],
        })
        return xs, ys


def money(v: float) -> str:
    s = f"{v:,.2f}".replace(",", " ").replace(".", ",")
    return s


# ============================================================ 1. Спецификация
def make_spec(path: Path):
    doc = pymupdf.open()
    sh = Sheet(doc, 210, 297)
    sh.text(105, 18, "СПЕЦИФИКАЦИЯ", "arial_b", 14, "center")
    sh.text(105, 24, "оборудования, изделий и материалов", "arial", 11, "center")
    sh.text(20, 32, "Объект: Котельная, корпус 2. Раздел: Тепломеханические решения", "arial", 10)

    items = [
        ("ГОСТ 8732-78", "Труба стальная бесшовная горячедеформированная 57×3,5 мм, сталь 20", 120, 845.50, "м"),
        ("ГОСТ 8732-78", "Труба стальная бесшовная 89×4,0 мм", 64, 1390.00, "м"),
        ("ГОСТ 17375-2001", "Отвод 90° 57×3,5", 36, 215.75, "шт."),
        ("ГОСТ 17375-2001", "Отвод 90° 89×4,0", 18, 512.40, "шт."),
        ("ГОСТ 12820-80", "Фланец плоский приварной Ду50 Ру16", 24, 980.00, "шт."),
        ("ТУ 3742-001-2020", "Кран шаровой стальной фланцевый Ду50 Ру16 с рукояткой, присоединение фланцевое", 6, 12450.00, "шт."),
        ("ГОСТ 7798-70", "Болт М16×70.58", 192, 38.20, "шт."),
        ("ГОСТ 5915-70", "Гайка М16.5", 192, 9.85, "шт."),
        ("—", "Манометр показывающий МП-100, 0–1,6 МПа", 4, 2340.00, "шт."),
        ("—", "Термометр биметаллический ТБ-100, 0–150 °С", 4, 1875.50, "шт."),
    ]
    col_w = [10, 32, 63, 12, 13, 20, 25]  # = 175 мм
    hdr = dict(font="arial_b", size=8, align="center")
    cells = [
        dict(r=0, c=0, rs=2, text="Поз.", **hdr),
        dict(r=0, c=1, rs=2, text="Обозначение", **hdr),
        dict(r=0, c=2, rs=2, text="Наименование", **hdr),
        dict(r=0, c=3, rs=2, text="Ед. изм.", **hdr),
        dict(r=0, c=4, rs=2, text="Кол.", **hdr),
        dict(r=0, c=5, cs=2, text="Стоимость, руб.", **hdr),
        dict(r=1, c=5, text="Цена", **hdr),
        dict(r=1, c=6, text="Сумма", **hdr),
    ]
    row_h = [6.0, 6.0]
    total = 0.0
    for i, (des, name, qty, price, unit) in enumerate(items, start=1):
        r = len(row_h)
        n_lines = len(sh.wrap(name, "arial", 9, col_w[2] - 3))
        row_h.append(max(7.0, n_lines * 9 * 1.15 / MM + 3))
        s = qty * price
        total += s
        cells += [
            dict(r=r, c=0, text=str(i), align="center"),
            dict(r=r, c=1, text=des),
            dict(r=r, c=2, text=name),
            dict(r=r, c=3, text=unit, align="center"),
            dict(r=r, c=4, text=str(qty), align="right"),
            dict(r=r, c=5, text=money(price), align="right"),
            dict(r=r, c=6, text=money(s), align="right"),
        ]
    vat = round(total * 0.20, 2)
    for label, val in (("Итого:", total), ("НДС 20 %:", vat), ("Всего с НДС:", total + vat)):
        r = len(row_h)
        row_h.append(7.0)
        cells += [dict(r=r, c=0, cs=6, text=label, align="right", font="arial_b"),
                  dict(r=r, c=6, text=money(val), align="right", font="arial_b")]
    xs, ys = sh.table(20, 38, col_w, row_h, cells, name="spec")
    y = ys[-1] + 8
    sh.text(20, y, "Скидка поставщика: 5,5 %", "arial", 10)
    sh.text(20, y + 6, "Дата составления: 15.03.2025", "arial", 10)
    sh.text(20, y + 12, "Курс USD на дату: 91,2345", "arial", 10)
    doc.save(path, garbage=3, deflate=True)
    return sh.truth


# ============================================================ 2. Чертёж с рамкой и штампом
def make_drawing(path: Path):
    doc = pymupdf.open()
    sh = Sheet(doc, 210, 297)
    G = "gost_i"
    # Рамка: 20 мм слева, 5 мм с остальных сторон (ГОСТ 2.104)
    FX0, FY0, FX1, FY1 = 20, 5, 205, 292
    sh.rect(FX0, FY0, FX1, FY1, THICK)

    # Основная надпись, форма 1: 185 × 55 мм в правом нижнем углу
    X0, Y0 = FX1 - 185, FY1 - 55          # 20, 237
    left = [X0, X0 + 7, X0 + 17, X0 + 40, X0 + 55, X0 + 65]   # графы 14–18
    xm, xr = X0 + 65, X0 + 135                                  # 70 мм и 50 мм
    rows = [Y0 + 5 * i for i in range(12)]                       # 11 строк по 5 мм
    sh.line(X0, Y0, FX1, Y0, THICK)                               # верх штампа
    # левая часть: сетка 5 × 11
    for i, y in enumerate(rows[1:-1], start=1):
        w = THICK if i in (5, 6) else THIN
        sh.line(X0, y, xm, y, w)
    for k, x in enumerate(left[1:-1], start=1):
        if k == 1:   # граница «Изм.|Лист» только в верхних 6 строках
            sh.line(x, Y0, x, rows[6], THICK)
        else:
            sh.line(x, Y0, x, FY1, THICK)
    sh.line(xm, Y0, xm, FY1, THICK)
    # средняя и правая часть
    sh.line(xm, Y0 + 15, FX1, Y0 + 15, THICK)            # под графой 2 (обозначение)
    sh.line(xm, Y0 + 40, FX1, Y0 + 40, THICK)            # над графами 3 и 8
    sh.line(xr, Y0 + 15, xr, FY1, THICK)
    sh.line(xr, Y0 + 20, FX1, Y0 + 20, THICK)            # под «Лит. Масса Масштаб»
    sh.line(xr, Y0 + 35, FX1, Y0 + 35, THICK)            # над «Лист / Листов»
    for x in (xr + 5, xr + 10):
        sh.line(x, Y0 + 20, x, Y0 + 35, THIN)
    for x in (xr + 15, xr + 32):
        sh.line(x, Y0 + 15, x, Y0 + 35, THICK)
    sh.line(xr + 20, Y0 + 35, xr + 20, Y0 + 40, THICK)

    def tx(x, y, s, size=10, align="left"):
        sh.text(x, y, s, G, size, align)

    for x, s in zip(left[:5], ["Изм.", "Лист", "№ докум.", "Подп.", "Дата"]):
        tx(x + 0.7, rows[6] - 1.2, s, 7)
    for i, s in enumerate(["Разраб.", "Пров.", "Т.контр.", "Н.контр.", "Утв."]):
        tx(X0 + 0.7, rows[6 + i] + 3.8, s, 7)
    tx(left[2] + 0.7, rows[7] - 1.2, "Иванов", 7)
    tx(left[2] + 0.7, rows[8] - 1.2, "Петров", 7)
    tx(left[4] + 0.5, rows[7] - 1.2, "15.03.25", 6)
    tx((xm + FX1) / 2, Y0 + 10, "АБВГ.301234.005", 16, "center")
    tx((xm + xr) / 2, Y0 + 26, "Корпус", 14, "center")
    tx((xm + xr) / 2, Y0 + 33, "насоса", 14, "center")
    tx((xm + xr) / 2, Y0 + 49, "Сталь 45 ГОСТ 1050-2013", 10, "center")
    for x0, x1, s in ((xr, xr + 15, "Лит."), (xr + 15, xr + 32, "Масса"), (xr + 32, FX1, "Масштаб")):
        tx((x0 + x1) / 2, Y0 + 18.8, s, 7, "center")
    tx(xr + 2.5, Y0 + 29, "О", 10, "center")
    tx(xr + 23.5, Y0 + 29, "1,25", 10, "center")
    tx(xr + 41, Y0 + 29, "1:2", 10, "center")
    tx(xr + 1, Y0 + 39, "Лист 1", 7)
    tx(xr + 21, Y0 + 39, "Листов 1", 7)
    tx((xr + FX1) / 2, Y0 + 49, "ООО «Ромашка»", 10, "center")
    # «Формат A4» под рамкой
    tx(FX1 - 30, 296, "Формат A4", 7)

    # Изображение детали: прямоугольник с отверстиями, осевые линии, размер
    px0, py0, px1, py1 = 55, 70, 175, 150
    sh.rect(px0, py0, px1, py1, THICK)
    pg = sh.page
    for cx in (80, 150):
        s2 = pg.new_shape()
        s2.draw_circle((cx * MM, 110 * MM), 8 * MM)
        s2.finish(width=THICK * MM, color=(0, 0, 0))
        s2.commit()
    sh.line(45, 110, 185, 110, THIN, dashes="[6 2 1 2] 0")
    for cx in (80, 150):
        sh.line(cx, 60, cx, 160, THIN, dashes="[6 2 1 2] 0")
    # размерная линия 120
    sh.line(px0, py1, px0, 170, THIN)
    sh.line(px1, py1, px1, 170, THIN)
    sh.line(px0, 167, px1, 167, THIN)
    for x, d in ((px0, 1), (px1, -1)):
        s3 = pg.new_shape()
        s3.draw_polyline([((x + d * 5) * MM, 166.1 * MM), (x * MM, 167 * MM), ((x + d * 5) * MM, 167.9 * MM)])
        s3.finish(width=THIN * MM, color=(0, 0, 0), fill=(0, 0, 0), closePath=True)
        s3.commit()
    tx(115, 165.5, "120", 10, "center")
    tx(30, 200, "1. *Размеры для справок.", 10)
    tx(30, 206, "2. Неуказанные предельные отклонения размеров: H14, h14, ±IT14/2.", 10)
    doc.save(path, garbage=3, deflate=True)
    return sh.truth


# ============================================================ 3. Письмо с печатью и подписью
def make_seal_png(path: Path):
    S = 800
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    blue = (35, 60, 170, 225)
    d.ellipse((12, 12, S - 12, S - 12), outline=blue, width=16)
    d.ellipse((150, 150, S - 150, S - 150), outline=blue, width=7)
    f_ring = ImageFont.truetype(str(FONT_FILES["arial_b"]), 54)
    ring = "ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ * МОСКВА * "
    r = S / 2 - 85
    for i, ch in enumerate(ring):
        ang = -90 + 360 * i / len(ring)
        a = math.radians(ang)
        cx, cy = S / 2 + r * math.cos(a), S / 2 + r * math.sin(a)
        tile = Image.new("RGBA", (90, 90), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((45, 45), ch, font=f_ring, fill=blue, anchor="mm")
        tile = tile.rotate(-(ang + 90), resample=Image.BICUBIC)
        img.alpha_composite(tile, (int(cx - 45), int(cy - 45)))
    f_c = ImageFont.truetype(str(FONT_FILES["arial_b"]), 64)
    d.multiline_text((S / 2, S / 2), "«РОМАШКА»\nОГРН\n1027700000000", font=f_c, fill=blue,
                     anchor="mm", align="center", spacing=14)
    # неравномерность оттиска
    rnd = random.Random(7)
    a = img.getchannel("A")
    px = a.load()
    for _ in range(9000):
        x, y = rnd.randrange(S), rnd.randrange(S)
        px[x, y] = int(px[x, y] * 0.3)
    img.putalpha(a.filter(ImageFilter.GaussianBlur(0.6)))
    img.save(path)


def make_signature_png(path: Path):
    W, H = 900, 320
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pts = []
    for t in range(1400):
        u = t / 1400
        x = 60 + 760 * u + 45 * math.sin(u * 26)
        y = 170 + 80 * math.sin(u * 17 + 1) * math.exp(-u * 1.2) + 28 * math.cos(u * 43)
        pts.append((x, y))
    d.line(pts, fill=(20, 30, 110, 255), width=7, joint="curve")
    d.line([(120, 250), (820, 205)], fill=(20, 30, 110, 255), width=5)
    img.save(path)


def make_letter(path: Path, assets: Path):
    seal, sign = assets / "seal.png", assets / "signature.png"
    make_seal_png(seal)
    make_signature_png(sign)
    doc = pymupdf.open()
    sh = Sheet(doc, 210, 297)
    T, TB = "times", "times_b"
    sh.text(25, 20, "ООО «Ромашка»", TB, 14)
    for i, s in enumerate(["123456, г. Москва, ул. Примерная, д. 1, офис 101",
                           "ИНН 7700000000  КПП 770001001",
                           "тел.: +7 (495) 000-00-00"]):
        sh.text(25, 26 + i * 4.5, s, T, 9)
    sh.line(25, 41, 195, 41, 0.5)
    sh.text(25, 49, "Исх. № 125 от 15.03.2025", T, 11)
    for i, s in enumerate(["Генеральному директору", "ООО «Василёк»", "П. П. Петрову"]):
        sh.text(130, 49 + i * 5.5, s, T, 12)
    sh.text(105, 80, "УВЕДОМЛЕНИЕ", TB, 13, "center")
    body = ("Настоящим уведомляем, что в соответствии с п. 4.2 договора поставки № 17/2024 "
            "от 10.01.2024 срок отгрузки продукции по спецификации № 3 переносится на 28.03.2025. "
            "Стоимость поставки остаётся неизменной и составляет 1 254 300,00 руб., в том числе "
            "НДС 20 % — 209 050,00 руб. Просим подтвердить согласие с изменением сроков в течение "
            "пяти рабочих дней с даты получения настоящего уведомления.")
    y = 92
    for para in (body, "Приносим извинения за доставленные неудобства."):
        lines = sh.wrap(para, T, 12, 160)
        for j, ln in enumerate(lines):
            sh.text(25 + (12.5 if j == 0 else 0), y, ln, T, 12)
            y += 12 * 1.5 / MM
        y += 2
    ys = y + 25
    sh.text(25, ys, "Генеральный директор", T, 12)
    sh.text(185, ys, "И. И. Иванов", T, 12, "right")
    sh.line(100, ys + 1, 145, ys + 1, 0.3)
    sh.image(102, ys - 14, 142, ys + 0.5, sign, "signature")
    sh.image(52, ys - 22, 92, ys + 18, seal, "seal")
    sh.text(25, 275, "Исп. Сидорова А. А.", T, 9)
    sh.text(25, 279, "+7 (495) 000-00-01", T, 9)
    doc.save(path, garbage=3, deflate=True)
    return sh.truth


# ============================================================ 4. Скан (из письма)
def make_scan(src: Path, path: Path, truth: dict, dpi=200, angle=0.4):
    src_doc = pymupdf.open(src)
    pix = src_doc[0].get_pixmap(dpi=dpi)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    img = img.rotate(angle, resample=Image.BICUBIC, fillcolor=(255, 255, 255))
    rnd = random.Random(3)
    noise = Image.effect_noise(img.size, 18).convert("L")
    img = Image.blend(img, Image.merge("RGB", (noise, noise, noise)), 0.06)
    img = img.filter(ImageFilter.GaussianBlur(0.4))
    for _ in range(300):  # пыль
        x, y = rnd.randrange(img.width), rnd.randrange(img.height)
        ImageDraw.Draw(img).point((x, y), fill=(90, 90, 90))
    jpg = path.with_suffix(".jpg")
    img.save(jpg, quality=72)
    doc = pymupdf.open()
    page = doc.new_page(width=src_doc[0].rect.width, height=src_doc[0].rect.height)
    page.insert_image(page.rect, filename=str(jpg))
    doc.save(path, garbage=3, deflate=True)
    jpg.unlink()
    t = json.loads(json.dumps(truth))
    t["scan"] = {"dpi": dpi, "rotation_deg": angle, "note": "координаты текста повернуты вокруг центра"}
    t["segments"], t["images"] = [], []
    return t


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    assets = OUT / "assets"
    assets.mkdir(exist_ok=True)
    results = {
        "01_spec.pdf": make_spec(OUT / "01_spec.pdf"),
        "02_drawing_gost.pdf": make_drawing(OUT / "02_drawing_gost.pdf"),
        "03_letter_seal.pdf": make_letter(OUT / "03_letter_seal.pdf", assets),
    }
    results["04_scan.pdf"] = make_scan(OUT / "03_letter_seal.pdf", OUT / "04_scan.pdf",
                                       results["03_letter_seal.pdf"])
    for name, truth in results.items():
        (OUT / name).with_suffix(".truth.json").write_text(
            json.dumps(truth, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{name}: текстов {len(truth['texts'])}, линий {len(truth['segments'])}, "
              f"изображений {len(truth['images'])}, таблиц {len(truth['tables'])}")


if __name__ == "__main__":
    main()
