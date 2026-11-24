"""Точка запуска программы (и для сборки в .exe).

  DocConv.exe [файл]                  — редактор
  DocConv.exe --selftest отчёт.txt    — самопроверка собранной программы без окна
"""
import sys


def selftest(report_path: str) -> int:
    import tempfile
    import time
    import traceback
    from pathlib import Path

    lines, ok = [], True

    def log(s):
        lines.append(s)

    try:
        from docconv import __version__, ocr
        from docconv.convert import analyze
        from docconv.docx_writer import write_docx
        from docconv.paths import FROZEN, PROJECT, resource, soffice_exe, tessdata_src, tesseract_exe
        from docconv.xlsx_writer import write_xlsx
        log(f"Версия {__version__}; сборка: {FROZEN}")
        log(f"Tesseract: {tesseract_exe()}; модели: {tessdata_src()} (rus: {(tessdata_src() / 'rus.traineddata').exists()})")
        log(f"LibreOffice: {soffice_exe()}")
        samples = resource("samples") if FROZEN else PROJECT / "tests" / "samples"
        tmp = Path(tempfile.mkdtemp(prefix="docconv_selftest_"))
        for pdf in sorted(samples.glob("*.pdf")):
            t = time.time()
            an = analyze(pdf)
            d = write_docx(an.layouts, an.fonts, an.pdf_path, tmp / f"{pdf.stem}.docx")
            x = write_xlsx(an, tmp / f"{pdf.stem}.xlsx")
            words = sum(len(l.text.split()) for p in an.model.pages for l in p.lines())
            log(f"{pdf.name}: слов {words}, таблиц {sum(len(l.tables) for l in an.layouts)}, "
                f"DOCX {d.stat().st_size // 1024} КБ, XLSX {x.stat().st_size // 1024} КБ, {time.time() - t:.1f} с")
            ok &= words > 0
        if soffice_exe():
            from docconv.verify import verify
            an = analyze(samples / "01_spec.pdf")
            d = write_docx(an.layouts, an.fonts, an.pdf_path, tmp / "check.docx")
            v = verify(an.pdf_path, an.model.pages, d, tmp)["pages"][0]
            log(f"Проверка наложением (LibreOffice): слов {v['words_matched']}/{v['words_total']}, "
                f"макс. смещение {v['max_mm']} мм, вне допуска {v['over_tol']}")
            ok &= v["over_tol"] == 0
        log("ИТОГ: " + ("OK" if ok else "ОШИБКИ"))
    except Exception:
        ok = False
        log(traceback.format_exc())
    Path(report_path).write_text("\n".join(lines), encoding="utf-8")
    return 0 if ok else 1


def main():
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        out = sys.argv[i + 1] if len(sys.argv) > i + 1 else "docconv_selftest.txt"
        sys.exit(selftest(out))
    from app.__main__ import main as run
    run()


if __name__ == "__main__":
    main()
