"""Тестовые наборы для редактора: документы на 1, 100 и 1000 страниц и файлы разных типов для объединения.

Каждая страница подписана «Стр. N/T» — по этому тексту тесты проверяют порядок страниц.
Закладки: уровень 1 — разделы по 50 страниц («Раздел K»), уровень 2 — каждые 10 страниц.
На первой странице каждого раздела напечатана фраза «НАЧАЛО РАЗДЕЛА» — для разбиения по тексту.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402

OUT = ROOT / "tests" / "pages"
FONT = r"C:\Windows\Fonts\arial.ttf"
MM = 72 / 25.4


def make_doc(n: int, path: Path):
    doc = pymupdf.open()
    toc = []
    for i in range(n):
        landscape = i % 37 == 36                       # иногда альбомный лист — как в комплектах чертежей
        w, h = (297 * MM, 210 * MM) if landscape else (210 * MM, 297 * MM)
        pg = doc.new_page(width=w, height=h)
        pg.insert_font(fontname="F0", fontfile=FONT)
        sec = i // 50 + 1
        if i % 50 == 0:
            toc.append([1, f"Раздел {sec}", i + 1])
            pg.insert_text((20 * MM, 40 * MM), "НАЧАЛО РАЗДЕЛА", fontname="F0", fontsize=14, color=(0.1, 0.3, 0.9))
        if i % 10 == 0:
            toc.append([2, f"Пункт {sec}.{i % 50 // 10 + 1}", i + 1])
        pg.insert_text((20 * MM, 25 * MM), f"Стр. {i + 1}/{n}", fontname="F0", fontsize=28)
        # «содержимое»: таблица и текст, чтобы отрисовка была не пустой
        x0, y0 = 20 * MM, 60 * MM
        sh = pg.new_shape()
        for r in range(9):
            sh.draw_line((x0, y0 + r * 8 * MM), (w - 20 * MM, y0 + r * 8 * MM))
        for c in range(5):
            x = x0 + c * (w - 40 * MM) / 4
            sh.draw_line((x, y0), (x, y0 + 64 * MM))
        sh.finish(width=0.5, color=(0, 0, 0))
        sh.commit()
        for r in range(8):
            pg.insert_text((x0 + 2 * MM, y0 + r * 8 * MM + 5.5 * MM), f"Позиция {r + 1}: деталь {i * 8 + r + 1}",
                           fontname="F0", fontsize=9)
        pg.insert_text((20 * MM, h - 15 * MM), f"Раздел {sec} · лист {i + 1}", fontname="F0", fontsize=8,
                       color=(0.4, 0.4, 0.4))
    doc.set_toc(toc)
    doc.save(path, garbage=3, deflate=True)
    print(f"{path.name}: {n} стр., {path.stat().st_size / 2**20:.1f} МБ")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "tests" / "samples" / "01_spec.pdf", OUT / "pages_1.pdf")
    print("pages_1.pdf: 1 стр. (спецификация)")
    make_doc(100, OUT / "pages_100.pdf")
    make_doc(1000, OUT / "pages_1000.pdf")
    # файлы других типов для объединения
    shutil.copy2(ROOT / "tests" / "samples" / "assets" / "seal.png", OUT / "seal.png")
    src = ROOT / "out" / "tests" / "01_spec"
    for ext in ("docx", "xlsx"):
        f = src / f"01_spec.{ext}"
        if f.exists():
            shutil.copy2(f, OUT / f"spec.{ext}")
            print(f"spec.{ext}: из результатов конвертера")


if __name__ == "__main__":
    main()
