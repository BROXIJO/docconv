"""Экспорт в Word и Excel: файл должен открываться в Word и Excel.

Проверяет то, что ломало экспорт реальных документов:
- управляющие знаки из PDF в тексте (Word: «файл повреждён»);
- текст, начинающийся с «=» (openpyxl записывал формулой — Excel не открывал книгу);
- изображения в краске Separation (PyMuPDF не пишет их в PNG) и неверные номера изображений;
- подписи схем, нарисованные контурами поверх картинки с белым фоном (пропадали под картинкой).
Если есть out\\user\\sp50.pdf (СП 50.13330.2024, 74 стр.), он экспортируется целиком и открывается в Word/Excel.

Запуск: .venv\\Scripts\\python.exe tests\\test_core_export.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from docconv.core import pages as P  # noqa: E402
from docconv.core.batch import export_file, office_check  # noqa: E402

OUT = ROOT / "out" / "core" / "export"
OUT.mkdir(parents=True, exist_ok=True)
ARIAL = r"C:\Windows\Fonts\arial.ttf"
results, metrics = [], {}


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))


def fixture() -> Path:
    d = pymupdf.open(); p = d.new_page()
    p.insert_text((60, 80), "Обычный текст абзаца", fontsize=12, fontname="A", fontfile=ARIAL)
    p.insert_text((60, 110), "Знак\x07внутри строки", fontsize=12, fontname="A", fontfile=ARIAL)
    # таблица, в клетке — текст, начинающийся с «=»
    for r in range(2):
        for c in range(2):
            p.draw_rect(pymupdf.Rect(60 + c * 120, 150 + r * 24, 180 + c * 120, 174 + r * 24), width=0.8)
    p.insert_text((66, 167), "Параметр", fontsize=10, fontname="A", fontfile=ARIAL)
    p.insert_text((186, 167), "= 0,5", fontsize=10, fontname="A", fontfile=ARIAL)
    p.insert_text((66, 191), "Итого", fontsize=10, fontname="A", fontfile=ARIAL)
    p.insert_text((186, 191), "=A1+B2", fontsize=10, fontname="A", fontfile=ARIAL)
    # картинка с белым фоном и подпись контуром поверх неё
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 300, 200), False); pix.set_rect(pix.irect, (255, 255, 255))
    pix.set_rect(pymupdf.IRect(20, 90, 280, 110), (0, 0, 0))
    p.insert_image(pymupdf.Rect(60, 250, 360, 450), pixmap=pix)
    sh = p.new_shape(); sh.draw_circle((200, 300), 8); sh.finish(fill=(0, 0, 0), color=None); sh.commit()
    f = OUT / "export_fixture.pdf"
    d.save(f)
    return f


def word_open(docx: Path) -> int:
    from docconv.word_render import render_docx_word, word_available
    if not word_available():
        return -1
    pdf = render_docx_word(docx, docx.with_suffix(".word.pdf"), timeout=300)
    with pymupdf.open(pdf) as d:
        return d.page_count


def excel_open(xlsx: Path) -> int:
    ps = (f"$x = New-Object -ComObject Excel.Application; $x.Visible=$false; $x.DisplayAlerts=$false; "
          f"try {{ $w = $x.Workbooks.Open('{xlsx}'); $w.Worksheets.Count; $w.Close($false) }} catch {{ 'FAIL' }} "
          f"finally {{ $x.Quit(); [void][Runtime.InteropServices.Marshal]::ReleaseComObject($x) }}")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=300)
    out = r.stdout.strip().splitlines()
    return int(out[-1]) if out and out[-1].isdigit() else 0


def run(src: Path, tag: str, office: bool = True):
    with pymupdf.open(src) as d:
        n = d.page_count
    asm = OUT / f"{tag}_asm.pdf"
    P.assemble([{"kind": "pdf", "src": str(src), "index": i} for i in range(n)], str(asm))
    for fmt in ("docx", "xlsx"):
        out = OUT / f"{tag}.{fmt}"
        t0 = time.time()
        try:
            r = export_file(str(asm), str(out), fmt)
            ok, err = r["check"]["ok"], ""
        except Exception as e:                                  # noqa: BLE001
            ok, err = False, str(e)
        metrics[f"{tag}_{fmt}_s"] = round(time.time() - t0, 1)
        check(f"{tag}: экспорт {fmt.upper()} ({n} стр.) — файл без ошибок", ok, err or f"{metrics[f'{tag}_{fmt}_s']} с")
        if ok and office:
            got = word_open(out) if fmt == "docx" else excel_open(out)
            if got >= 0:
                check(f"{tag}: {'Word' if fmt == 'docx' else 'Excel'} открывает файл", got == n, f"{got} из {n}")


def main():
    f = fixture()
    run(f, "fixture")
    x = zipfile.ZipFile(OUT / "fixture.xlsx").read("xl/worksheets/sheet1.xml").decode()
    check("Excel: «= 0,5» и «=A1+B2» записаны текстом, не формулой", "<f>" not in x and "= 0,5" in (x + zipfile.ZipFile(OUT / "fixture.xlsx").read("xl/sharedStrings.xml").decode() if "xl/sharedStrings.xml" in zipfile.ZipFile(OUT / "fixture.xlsx").namelist() else x))
    doc = zipfile.ZipFile(OUT / "fixture.docx").read("word/document.xml").decode()
    import re
    joined = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", doc))     # строка разбита на отрезки (межбуквенный интервал)
    check("Word: управляющий знак заменён, текст строки на месте",
          not re.search("[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f]", doc) and "внутри строки" in joined)
    check("Word: графика на картинке — поверх неё", "Графика на изображении" in doc)
    sp = ROOT / "out" / "user" / "sp50.pdf"
    if sp.exists():
        run(sp, "sp50")
    ok = sum(1 for r in results if r[1])
    print(f"\nИтого: {ok}/{len(results)}")
    (ROOT / "out" / "core" / "export_metrics.json").write_text(json.dumps(
        {"checks": [{"name": a, "ok": b, "detail": c} for a, b, c in results], "metrics": metrics}, ensure_ascii=False, indent=1), "utf-8")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
