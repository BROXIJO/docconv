"""Точка запуска программы (и для сборки в .exe).

  DocConv.exe [файл]                  — редактор
  DocConv.exe --selftest отчёт.txt    — самопроверка собранной программы без окна
"""
import sys


def selftest(report_path: str, samples_dir: str | None = None) -> int:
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
        from docconv.paths import FROZEN, PROJECT, soffice_exe, tessdata_src, tesseract_exe
        from docconv.xlsx_writer import write_xlsx
        log(f"Версия {__version__}; сборка: {FROZEN}")
        log(f"Tesseract: {tesseract_exe()}; модели: {tessdata_src()} (rus: {(tessdata_src() / 'rus.traineddata').exists()})")
        log(f"LibreOffice: {soffice_exe()}")
        samples = Path(samples_dir) if samples_dir else PROJECT / "tests" / "samples"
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
        # интерфейс: экран ожидания с анимацией во время долгой операции (на нём программа однажды падала)
        errors = []
        sys.excepthook = lambda *exc: errors.append("".join(traceback.format_exception(*exc)))
        import os
        os.environ["DOCCONV_SETTINGS"] = "editor-test"      # не трогать настройки пользователя
        from PySide6.QtCore import QEventLoop, QTimer
        from PySide6.QtWidgets import QApplication
        from app import theme
        from app.main_window import MainWindow
        qapp = QApplication.instance() or QApplication(sys.argv)
        theme.apply(qapp, "light")
        w = MainWindow()
        w.show()
        w.busy.start("Самопроверка", "Анимация ожидания")
        loop = QEventLoop()
        QTimer.singleShot(1500, loop.quit)
        loop.exec()
        w.busy.stop()
        w.close()
        log("Интерфейс (экран ожидания 1,5 с): " + ("OK" if not errors else "ОШИБКА\n" + errors[0]))
        ok &= not errors
        log("ИТОГ: " + ("OK" if ok else "ОШИБКИ"))
    except Exception:
        ok = False
        log(traceback.format_exc())
    Path(report_path).write_text("\n".join(lines), encoding="utf-8")
    return 0 if ok else 1


def setup_logging():
    """У оконной программы нет консоли: stdout/stderr отсутствуют, и библиотека на C, попытавшись
    что-то напечатать, обрушивает процесс (0xC0000409). Направляем вывод Python и дескрипторы 1/2
    уровня C в файл журнала; при аварии туда же пишется место сбоя (faulthandler)."""
    import faulthandler
    import os
    from docconv.paths import user_data
    log_path = user_data() / "docconv.log"
    try:
        if log_path.exists() and log_path.stat().st_size > 2 * 2**20:
            log_path.replace(log_path.with_suffix(".old.log"))
        log = open(log_path, "a", encoding="utf-8", buffering=1)
    except OSError:
        return
    import time
    log.write(f"\n=== запуск {time.strftime('%d.%m.%Y %H:%M:%S')} ===\n")
    for fd in (1, 2):
        try:
            os.dup2(log.fileno(), fd)
        except OSError:
            pass
    if sys.stdout is None or getattr(sys, "frozen", False):
        sys.stdout = log
    if sys.stderr is None or getattr(sys, "frozen", False):
        sys.stderr = log
    faulthandler.enable(file=log, all_threads=True)


def main():
    setup_logging()
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        out = sys.argv[i + 1] if len(sys.argv) > i + 1 else "docconv_selftest.txt"
        samples = sys.argv[i + 2] if len(sys.argv) > i + 2 else None
        sys.exit(selftest(out, samples))
    from app.__main__ import main as run
    run()


if __name__ == "__main__":
    main()
