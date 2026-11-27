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
from docconv.core import compare, extra, i18n, pages, search  # noqa: E402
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


# сканы на разных языках: слова с диакритикой должны распознаваться своей моделью
SCANS = [("por", "A coração da questão está na produção de informação."),
         ("spa", "El niño pequeño comió piña en España por la mañana."),
         ("ita", "Perché la città è più bella così, però è già tardi."),
         ("deu", "Die Größe der Straße ist für Bäume und Brücken wichtig."),
         ("fra", "Le garçon français a reçu une lettre très élégante à Noël.")]


def ocr_checks():
    have = set(search.ocr_langs()["langs"])
    check("OCR: установлены модели por, spa, ita, deu, fra", {"por", "spa", "ita", "deu", "fra"} <= have, sorted(have))
    for lang, text in SCANS:
        src = OUT / f"scan_{lang}.pdf"
        d = pymupdf.open()
        p = d.new_page()
        p.insert_textbox(pymupdf.Rect(60, 80, 540, 400), text + "\n" + text, fontsize=16, fontname="A", fontfile=ARIAL)
        pix = p.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
        scan = pymupdf.open()
        sp = scan.new_page(width=p.rect.width, height=p.rect.height)
        sp.insert_image(sp.rect, pixmap=pix)                     # страница-картинка без текстового слоя
        scan.save(src)
        scan.close()
        d.close()
        words = search.ocr_words(str(src), 0, lang + "+eng") or []
        got = " ".join(w[4] for w in words)
        want = [w.strip(".,") for w in text.split() if any(ord(c) > 127 for c in w)]
        hit = [w for w in want if w in got]
        check(f"OCR {lang}: слова с диакритикой распознаны", len(hit) >= len(want) - 1, f"{len(hit)}/{len(want)}: {got[:90]}")


def noprint_checks():
    src = OUT / "np_src.pdf"
    d = pymupdf.open()
    d.new_page()
    d.save(src)
    d.close()
    eds = [{"id": "a", "type": "text", "rect": [50, 50, 300, 80], "text": "ВСЕГДА", "font": "Arial", "size": 14, "color": "#000000"},
           {"id": "b", "type": "text", "rect": [50, 100, 300, 130], "text": "ЭКРАН", "font": "Arial", "size": 14, "color": "#c00000", "noprint": True},
           {"id": "c", "type": "rect", "rect": [50, 150, 200, 200], "stroke": "#ff0000", "width": 2, "fill": None, "noprint": True},
           {"id": "s", "type": "stamp", "rect": [300, 300, 460, 356], "text": "КОПИЯ", "color": "#7b3fe4", "date": "", "noprint": True},
           {"id": "r", "type": "rect", "rect": [50, 400, 200, 450], "stroke": "#0000ff", "width": 2, "fill": None}]
    pg = [{"kind": "pdf", "src": str(src), "index": 0, "w": 595, "h": 842, "edits": eds}]
    pages.assemble(pg, str(OUT / "np_save.pdf"))
    pages.assemble(pg, str(OUT / "np_out.pdf"), output=True)
    a, b = pymupdf.open(OUT / "np_save.pdf"), pymupdf.open(OUT / "np_out.pdf")
    flags = sorted((x.type[1], bool(x.flags & pymupdf.PDF_ANNOT_IS_PRINT)) for x in a[0].annots())
    ocg = next(iter(a.get_ocgs().values()), {})
    asx = a.xref_get_key(a.pdf_catalog(), "OCProperties/D/AS")[1]
    check("«не печатать»: в сохранённом PDF текст в слое без печати, аннотации без флага печати, обычные — печатаются",
          "ЭКРАН" in a[0].get_text() and ("Square", False) in flags and ("Stamp", False) in flags and ("Square", True) in flags
          and ocg.get("on") and "/Print" in asx, f"{flags}; {asx[:60]}")
    check("«не печатать»: при печати и экспорте таких объектов нет",
          "ЭКРАН" not in b[0].get_text() and "ВСЕГДА" in b[0].get_text() and [x.type[1] for x in b[0].annots()] == ["Square"])
    a.close()
    b.close()


def main():
    noprint_checks()
    lang_checks()
    format_checks()
    ocr_checks()
    ok = sum(1 for r in results if r[1])
    print(f"\nИтого: {ok}/{len(results)}")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
