"""Смоук-тест интерфейса без участия пользователя: правки, отмена/повтор, замена, экспорт, скриншоты.

  .venv\\Scripts\\python.exe tests\\smoke_ui.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# безоконной платформе Qt нужно явно указать каталог шрифтов, иначе вместо букв — квадраты
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
os.environ["DOCCONV_SETTINGS"] = "editor-test"     # отдельные настройки: тест не трогает настройки пользователя

from PySide6.QtWidgets import QApplication  # noqa: E402

from app import theme  # noqa: E402
from app.canvas import Sel  # noqa: E402
from app.main_window import MainWindow  # noqa: E402
from docconv import editing as ed  # noqa: E402
from docconv.convert import analyze  # noqa: E402

S = ROOT / "tests" / "samples"
OUT = ROOT / "out" / "ui"
results = []


def check(name, cond, info=""):
    results.append(bool(cond))
    print(("OK   " if cond else "FAIL ") + name + (f" — {info}" if info else ""))


def pump():
    for _ in range(5):
        QApplication.processEvents()


def shot(w, name):
    OUT.mkdir(parents=True, exist_ok=True)
    pump()
    w.grab().save(str(OUT / name))


def main():
    app = QApplication(sys.argv)
    from PySide6.QtCore import QSettings
    QSettings("docconv", "editor-test").clear()
    app.setStyle("Fusion")
    theme.apply(app, "light")
    w = MainWindow()
    w.resize(1500, 950)
    w.show()
    shot(w, "00_welcome.png")

    # ---------------- спецификация
    w.load_analysis(analyze(S / "01_spec.pdf"), str(S / "01_spec.pdf"))
    pump()
    check("открыт документ, сцена страницы построена", w.view.scene() is not None and w.thumbs.count() == 1)
    lay = w.an.layouts[0]
    t = lay.tables[0]
    ci = next(i for i, c in enumerate(t.cells) if c.text == "845,50")
    w.select(Sel("table", 0, ci))
    pump()
    check("выбор ячейки показывает свойства", "ячейка" in w.props.title.text() and w.props.g_cell.isVisible(),
          w.props.title.text())
    check("определён тип значения ячейки", "число" in w.props.cell_info.text().lower(), w.props.cell_info.text())
    w.apply_text("1 845,50")
    check("правка ячейки применена", w.an.layouts[0].tables[0].cells[ci].text == "1 845,50")
    w.undo.undo(); pump()
    check("отмена вернула текст", w.an.layouts[0].tables[0].cells[ci].text == "845,50")
    w.undo.redo(); pump()
    check("повтор снова применил правку", w.an.layouts[0].tables[0].cells[ci].text == "1 845,50")
    w.apply_numfmt("#,##0.000")
    check("ручной формат числа", w.an.layouts[0].tables[0].cells[ci].number_format == "#,##0.000")

    bi = next(i for i, b in enumerate(w.an.layouts[0].blocks) if b.lines[0].text == "СПЕЦИФИКАЦИЯ")
    w.select(Sel("block", bi)); pump()
    w.apply_style({"italic": True})
    check("курсив применён к блоку", w.an.layouts[0].blocks[bi].lines[0].items[0].span.italic)
    box0 = w.an.layouts[0].blocks[bi].box
    w.on_moved(Sel("block", bi), 5.0, 2.0); pump()
    box1 = w.an.layouts[0].blocks[bi].box
    check("перемещение блока", abs(box1[0] - box0[0] - 5) < 1e-6 and abs(box1[1] - box0[1] - 2) < 1e-6)
    w.undo.undo(); pump()
    check("отмена перемещения", abs(w.an.layouts[0].blocks[bi].box[0] - box0[0]) < 1e-6)

    n_hits = len(ed.find(w.an.layouts, "ГОСТ"))
    w.replace_all("ГОСТ", "GOST", False); pump()
    check("заменить все", not ed.find(w.an.layouts, "ГОСТ") and len(ed.find(w.an.layouts, "GOST")) == n_hits,
          f"{n_hits} вхождений")
    w.undo.undo(); pump()
    check("отмена «заменить все» одним шагом", len(ed.find(w.an.layouts, "ГОСТ")) == n_hits)
    w.select(Sel("table", 0, ci)); pump()
    shot(w, "01_spec_cell.png")
    w.show_find(); w.findbar.what.setText("ГОСТ"); w.find_next("ГОСТ", False); pump()
    check("строка поиска находит вхождения", "из" in w.findbar.status.text(), w.findbar.status.text())
    shot(w, "01b_find.png")
    w.findbar.close_bar()

    with tempfile.TemporaryDirectory() as tmp:
        d = w.export(str(Path(tmp) / "spec.docx"))
        x = w.export(str(Path(tmp) / "spec.xlsx"))
        check("сохранение в DOCX и XLSX", Path(d).stat().st_size > 0 and Path(x).stat().st_size > 0)

    # ---------------- чертёж: штамп заблокирован
    w.undo.setClean()
    w.load_analysis(analyze(S / "02_drawing_gost.pdf"), str(S / "02_drawing_gost.pdf"))
    pump()
    st = next(i for i, tt in enumerate(w.an.layouts[0].tables) if tt.kind == "stamp")
    cell = next(i for i, c in enumerate(w.an.layouts[0].tables[st].cells) if c.text == "Корпус\nнасоса")
    w.select(Sel("table", st, cell)); pump()
    before = w.an.layouts[0].tables[st].cells[cell].text
    w.apply_text("Крышка")
    check("штамп заблокирован: правка не проходит без снятия блокировки",
          w.an.layouts[0].tables[st].cells[cell].text == before)
    w.apply_lock(False); pump()
    w.select(Sel("table", st, cell)); pump()
    w.apply_text("Крышка\nнасоса")
    t2 = w.an.layouts[0].tables[st]
    check("после разблокировки текст штампа изменён, сетка штампа на месте",
          t2.cells[cell].text == "Крышка\nнасоса" and t2.xs[0] == 20.0 and t2.ys[-1] == 292.0)
    shot(w, "02_drawing_stamp.png")

    # ---------------- письмо: печать заблокирована, подложка
    w.undo.setClean()
    w.load_analysis(analyze(S / "03_letter_seal.pdf"), str(S / "03_letter_seal.pdf"))
    pump()
    si = next(i for i, im in enumerate(w.an.layouts[0].images) if im.kind == "seal")
    b0 = tuple(w.an.layouts[0].images[si].item.bbox)
    w.select(Sel("image", si)); pump()
    w.apply_position(10, 10)
    check("печать не сдвигается, пока заблокирована", tuple(w.an.layouts[0].images[si].item.bbox) == b0)
    w.a_under.setChecked(True); w.toggle_underlay(True)
    bi = max(range(len(w.an.layouts[0].blocks)), key=lambda i: len(w.an.layouts[0].blocks[i].lines))
    w.select(Sel("block", bi)); pump()
    shot(w, "03_letter_block.png")

    # ---------------- скан: подсветка низкой уверенности
    w.undo.setClean()
    w.a_under.setChecked(False); w.toggle_underlay(False)
    w.load_analysis(analyze(S / "04_scan.pdf"), str(S / "04_scan.pdf"))
    pump()
    w.toggle_problems(); pump()
    check("отчёт о проблемах открывается", w.problems.isVisible() and w.problems.list.count() > 0)
    shot(w, "04_scan.png")
    w.toggle_problems()

    # ---------------- тёмная тема (с возвратом светлой, чтобы не менять настройку пользователя)
    w.a_theme.setChecked(True); w.toggle_theme(True); pump()
    w.select(Sel("table", st if False else 0, 0)) if w.an.layouts[0].tables else None
    bi = max(range(len(w.an.layouts[0].blocks)), key=lambda i: len(w.an.layouts[0].blocks[i].lines))
    w.select(Sel("block", bi)); pump()
    check("тёмная тема: интерфейс пересобран, документ на месте", w.view.scene() is not None and w.thumbs.count() == 1)
    shot(w, "05_dark.png")
    w.a_theme.setChecked(False); w.toggle_theme(False); pump()

    ok = sum(results)
    print(f"\nИтого: {ok}/{len(results)}; скриншоты: {OUT}")
    w.undo.setClean()
    w.close()
    sys.exit(0 if ok == len(results) else 1)


if __name__ == "__main__":
    main()

