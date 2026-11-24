"""Калибровка: смещения слов по типу контейнера (надпись / ячейка) и выравниванию, LO и Word."""
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from docconv.convert import analyze  # noqa: E402
from docconv.docx_writer import write_docx  # noqa: E402
from docconv.pdf_parser import parse_pdf  # noqa: E402
from docconv.verify import compare_words, page_words, render_to_pdf  # noqa: E402
from docconv.word_render import render_docx_word  # noqa: E402

OUT = ROOT / "out" / "calib"


def where(an, w):
    lay = an.layouts[0]
    for t in lay.tables:
        b = t.box
        if b[0] <= w.x0 <= b[2] and b[1] <= w.base <= b[3]:
            return t.kind
    return "text"


def main(names):
    for f in names:
        an = analyze(ROOT / "tests" / "samples" / f"{f}.pdf")
        p = write_docx(an.layouts, an.fonts, an.pdf_path, OUT / f"{f}.docx")
        lo = render_to_pdf(p, OUT)
        wd = render_docx_word(p, OUT / f"{f}.docx.word.pdf")
        o = page_words(an.model.pages[0])
        for name, pdf in (("LO", lo), ("Word", wd)):
            m, miss = compare_words(o, page_words(parse_pdf(pdf).pages[0]))
            groups = {}
            for x in m:
                groups.setdefault(where(an, x.word), []).append(x)
            line = [f"{f:<18} {name:<5} найдено {len(m)}/{len(o)}"]
            for g, xs in sorted(groups.items()):
                line.append(f"{g}: dx {statistics.median(x.dx for x in xs):+.2f} dy {statistics.median(x.dy for x in xs):+.2f}"
                            f" max {max(x.dist for x in xs):.2f}")
            print(" | ".join(line))


if __name__ == "__main__":
    main(sys.argv[1:] or ["01_spec", "02_drawing_gost", "03_letter_seal"])
