"""Язык ядра и листы разного формата.

1. Язык: после set_lang("en") отчёт сравнения, единицы измерений, имена полей формы и страница
   «Содержание» пишутся по-английски; после set_lang("ru") — снова по-русски.
2. Форматы: документ из листов A4, A4 альбомный, A3, A5, Letter, Legal и нестандартного размера
   экспортируется в Word (размер каждого раздела совпадает с листом) и Excel (бумага задана или
   «вписать в страницу»); оба файла проходят строгую проверку office_check.

Запуск: .venv\\Scripts\\python.exe tests\\test_core_langs.py
"""
from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from docconv.core import compare, extra, i18n, pages  # noqa: E402
from docconv.core.batch import export_file, office_check  # noqa: E402

OUT = ROOT / "out" / "core" / "langs"
OUT.mkdir(parents=True, exist_ok=True)
ARIAL = r"C:\Windows\Fonts\arial.ttf"
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), str(detail)))
    print(("OK   " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def text_pdf(path, lines):
    d = pymupdf.open()
    for t in lines:
        p = d.new_page()
        p.insert_text((72, 100), t, fontsize=14, fontname="A", fontfile=ARIAL)
    d.save(path)
    d.close()


def lang_checks():
    a, b = OUT / "cmp_a.pdf", OUT / "cmp_b.pdf"
    text_pdf(a, ["First page", "Second page"])
    text_pdf(b, ["First page", "Second page changed"])
    res = compare.compare(str(a), str(b))
    for lang, title, unit, toc in (("en", "Document comparison", "mm", "Contents"), ("pt", "Comparação de documentos", "mm", "Sumário"),
                                   ("ru", "Сравнение документов", "мм", "Содержание")):
        i18n.set_lang(lang)
        rep = OUT / f"cmp_report_{lang}.pdf"
        compare.compare_report(res, str(rep))
        d = pymupdf.open(rep)
        txt = d[0].get_text().replace(chr(160), " ")
        d.close()
        label = extra.measure_label("distance", [[0, 0], [72, 0]], 1.0)
        out = OUT / f"toc_{lang}.pdf"
        pages.assemble([{"kind": "pdf", "src": str(a), "index": 0}, {"kind": "pdf", "src": str(a), "index": 1}], str(out),
                       toc=[[1, "A", 0], [1, "B", 1]], toc_page=True)
        d = pymupdf.open(out)
        first, bm = d[0].get_text(), [t for _, t, _ in d.get_toc()]
        d.close()
        check(f"ядро {lang}: отчёт сравнения, единицы и «Содержание» на нужном языке",
              title in txt and label.endswith(" " + unit) and toc in first and toc in bm, f"{label}; {bm[:2]}")
    i18n.set_lang("ru")


# (ширина, высота) в пунктах и ожидаемый номер бумаги Excel (None — «вписать в страницу»)
SIZES = [("A4", 595, 842, 9), ("A4 альбомный", 842, 595, 9), ("A3", 842, 1191, 8), ("A5", 420, 595, 11),
         ("Letter", 612, 792, 1), ("Legal", 612, 1008, 5), ("нестандартный", 500, 300, None)]


def format_checks():
    src = OUT / "formats.pdf"
    d = pymupdf.open()
    for name, w, h, _ in SIZES:
        p = d.new_page(width=w, height=h)
        p.insert_text((40, 60), f"{name}: {w}×{h}", fontsize=14, fontname="A", fontfile=ARIAL)
        p.draw_rect(pymupdf.Rect(30, 80, w - 30, h - 30), color=(0, 0, 0), width=1)
    d.save(src)
    d.close()

    docx = OUT / "formats.docx"
    export_file(str(src), str(docx), "docx")
    oc = office_check(str(docx))
    xml = zipfile.ZipFile(docx).read("word/document.xml").decode("utf-8")
    sizes = [(int(w), int(h)) for w, h in re.findall(r'<w:pgSz[^>]*?w:w="(\d+)"[^>]*?w:h="(\d+)"', xml)]
    want = [(w * 20, h * 20) for _, w, h, _ in SIZES]
    near = len(sizes) == len(want) and all(abs(a - c) <= 40 and abs(b - e) <= 40 for (a, b), (c, e) in zip(sizes, want))
    check("Word: 7 листов разного формата — размер каждого раздела как у листа", oc.get("ok") and near, f"{sizes} / {want}")

    xlsx = OUT / "formats.xlsx"
    export_file(str(src), str(xlsx), "xlsx")
    oc = office_check(str(xlsx))
    z = zipfile.ZipFile(xlsx)
    sheets = sorted((n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)), key=lambda n: int(re.search(r"\d+", n.rsplit("/", 1)[1]).group()))
    got = []
    for n in sheets:
        x = z.read(n).decode("utf-8")
        m = re.search(r'paperSize="(\d+)"', x)
        got.append(int(m.group(1)) if m else ("fit" if "fitToPage" in x else None))
    want = [p if p else "fit" for *_, p in SIZES]
    land = [bool(re.search(r'orientation="landscape"', z.read(n).decode("utf-8"))) for n in sheets]
    check("Excel: 7 листов — бумага и ориентация по формату листа", oc.get("ok") and got == want and land[1] and not land[0], f"{got}; альбомные: {land}")


def main():
    lang_checks()
    format_checks()
    ok = sum(1 for r in results if r[1])
    print(f"\nИтого: {ok}/{len(results)}")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
