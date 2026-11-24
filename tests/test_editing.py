"""Проверки операций редактирования: геометрия соседних элементов не меняется.

  .venv\\Scripts\\python.exe tests\\test_editing.py
"""
import copy
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from docconv import editing as ed  # noqa: E402
from docconv.convert import analyze  # noqa: E402
from docconv.docx_writer import write_docx  # noqa: E402
from docconv.xlsx_writer import write_xlsx  # noqa: E402

S = ROOT / "tests" / "samples"
results = []


def check(name, cond, info=""):
    results.append((name, bool(cond), info))
    print(("OK   " if cond else "FAIL ") + name + (f" — {info}" if info else ""))


def boxes(lay, skip=None):
    out = []
    for b in lay.blocks:
        if b is not skip:
            out.append(("b", tuple(round(v, 3) for v in b.box)))
    for t in lay.tables:
        if t is not skip:
            out.append(("t", tuple(round(v, 3) for v in t.box)))
    for im in lay.images:
        out.append(("i", tuple(round(v, 3) for v in im.item.bbox)))
    return out


def main():
    # --- письмо: правка абзаца не двигает остальное
    an = analyze(S / "03_letter_seal.pdf")
    ctx = ed.FontCtx(an.fonts)
    lay = an.layouts[0]
    blk = max(lay.blocks, key=lambda b: len(b.lines))
    before_others = boxes(lay, skip=blk)
    first = sorted(blk.lines, key=lambda l: l.baseline)
    orig1 = copy.deepcopy(first[1])
    txt = ed.block_text(blk).split("\n")
    txt[0] = txt[0].replace("уведомляем", "сообщаем")
    ed.set_block_text(blk, "\n".join(txt), ctx)
    new = sorted(blk.lines, key=lambda l: l.baseline)
    check("блок: изменённая строка на исходной базовой линии и левой точке",
          abs(new[0].baseline - first[0].baseline) < 1e-6 and abs(new[0].x0 - first[0].x0) < 1e-6)
    check("блок: неизменённая строка сохранила исходные позиции символов",
          [c.ch.x0 for c in new[1].items] == [c.ch.x0 for c in orig1.items])
    check("блок: соседние блоки, печать и подпись не сдвинулись", boxes(lay, skip=blk) == before_others)
    seal = [im for im in lay.images if im.kind == "seal"][0]
    check("печать заблокирована по умолчанию", seal.locked)

    # --- добавление строки + режим потока
    n_before = len(blk.lines)
    dy = ed.set_block_text(blk, ed.block_text(blk) + "\nДобавленная строка.", ctx)
    check("блок: добавлена строка с тем же шагом", len(blk.lines) == n_before + 1 and dy > 0, f"dy={dy:.2f} мм")
    below = [b for b in lay.blocks if b is not blk and b.box[1] > blk.box[3] - 0.5 and not b.locked]
    y_before = [b.box[1] for b in below]
    seal_before = tuple(seal.item.bbox)
    moved = ed.shift_below(lay, blk.box[3] - dy + 0.01, dy, exclude=blk)
    check("поток: нижние блоки сдвинуты, печать (заблокирована) — нет",
          moved >= 1 and all(abs(b.box[1] - y - dy) < 1e-6 for b, y in zip(below, y_before))
          and tuple(seal.item.bbox) == seal_before)

    # --- спецификация: правка ячейки, перенос, выравнивание, формат
    an2 = analyze(S / "01_spec.pdf")
    ctx2 = ed.FontCtx(an2.fonts)
    lay2 = an2.layouts[0]
    t = lay2.tables[0]
    xs, ys = list(t.xs), list(t.ys)
    name_cell = next(c for c in t.cells if c.text.startswith("Труба стальная бесшовная 89"))
    over = ed.set_cell_text(name_cell, "Труба стальная бесшовная горячедеформированная 89×4,0 мм, сталь 09Г2С, "
                                       "с антикоррозионным покрытием", ctx2, name_cell.lines[0].items[0].span)
    check("ячейка: длинный текст перенесён по ширине ячейки", len(name_cell.lines) >= 2,
          f"{len(name_cell.lines)} строк, переполнение: {over}")
    check("ячейка: сетка таблицы не изменилась", t.xs == xs and t.ys == ys)
    check("ячейка: строки в пределах ширины ячейки",
          all(l.x0 >= name_cell.box[0] and l.x0 + ed.line_width(l, ctx2) <= name_cell.box[2] + 0.01 for l in name_cell.lines))
    num = next(c for c in t.cells if c.text == "845,50")
    ed.set_cell_text(num, "1 845,50", ctx2, num.lines[0].items[0].span)
    l = num.lines[0]
    check("ячейка: число осталось выровнено вправо", abs(num.box[2] - ed.CELL_PAD - (l.x0 + ed.line_width(l, ctx2))) < 0.01)
    num.number_format = "#,##0.000"
    ed.set_cell_borders(t, num, ["top", "bottom", "left", "right"], 0.5)
    right_neighbor = next(c for c in t.cells if c.r == num.r and c.c == num.c + 1)
    check("границы: общая граница соседа изменилась тоже", right_neighbor.borders["left"] == (0.5, "#000000"))

    # --- стиль
    hdr = next(b for b in lay2.blocks if b.lines[0].text == "СПЕЦИФИКАЦИЯ")
    x_before = hdr.lines[0].x0
    hdr.lines = ed.apply_style(hdr.lines, ctx2, family="Times New Roman", size=16, italic=True)
    sp = hdr.lines[0].items[0].span
    check("стиль: шрифт/кегль/курсив применены, левая точка сохранена",
          ctx2.family(sp) == "Times New Roman" and sp.size_pt == 16 and sp.italic and abs(hdr.lines[0].x0 - x_before) < 1e-6)

    # --- поиск и замена
    hits = ed.find(an2.layouts, "ГОСТ")
    n = ed.replace_all(an2.layouts, "ГОСТ", "GOST", ctx2)
    check("поиск/замена: все вхождения заменены", n == len(hits) and not ed.find(an2.layouts, "ГОСТ"), f"{n} замен")

    # --- экспорт после правок
    with tempfile.TemporaryDirectory() as tmp:
        p1 = write_docx(an2.layouts, an2.fonts, an2.pdf_path, Path(tmp) / "e.docx")
        p2 = write_xlsx(an2, Path(tmp) / "e.xlsx")
        import openpyxl
        ws = openpyxl.load_workbook(p2).active
        vals = [(c.value, c.number_format) for row in ws.iter_rows() for c in row if c.value == 1845.5]
        check("экспорт: DOCX и XLSX записаны после правок", p1.stat().st_size > 0 and p2.stat().st_size > 0)
        check("XLSX: ручной формат числа применён", vals and vals[0][1] == "#,##0.000", str(vals))

    # --- штамп заблокирован, вставка изображения
    an3 = analyze(S / "02_drawing_gost.pdf")
    check("штамп заблокирован по умолчанию", an3.layouts[0].stamps[0].locked)
    png = (S / "assets" / "seal.png").read_bytes()
    im = ed.insert_image(an3.layouts[0], png, (100, 100, 130, 130))
    check("вставка изображения", im in an3.layouts[0].images and im.item.width_px == 800)

    bad = [r for r in results if not r[1]]
    print(f"\nИтого: {len(results) - len(bad)}/{len(results)} проверок пройдено")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
