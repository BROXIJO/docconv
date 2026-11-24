"""Калибровка таблиц: где рендереры рисуют границы и текст ячеек при нулевых полях ячеек.

Таблица 3×3 в надписи в точке (X, Y), столбцы 30 мм, строки 10 мм; варианты толщин границ.
Измеряется: положение линий сетки и базовой линии/левого/правого края текста.
"""
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from docconv import docx_writer as dw  # noqa: E402
from docconv.geometry import merge_segments  # noqa: E402
from docconv.pdf_parser import parse_pdf  # noqa: E402
from docconv.verify import render_to_pdf  # noqa: E402
from docconv.word_render import render_docx_word  # noqa: E402

OUT = ROOT / "out" / "calib"
VARIANTS = [("none", None, None), ("aThin", 0.25, 0.25), ("bThick", 0.7, 0.7), ("mixed", 0.7, 0.25), ("half", 0.5, 0.5)]
TCMAR = "--tcmar" in sys.argv
MAR = next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--mar=")), 0)
X0, COLW, ROWH = 20.0, 30.0, 10.0
L = 5.0     # высота строки текста, мм


def cell_xml(tok, align, b):
    jc = {"left": "", "right": '<w:jc w:val="right"/>', "center": '<w:jc w:val="center"/>'}[align]
    p = (f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="{dw.tw(L)}" w:lineRule="exact"/>'
         f'<w:ind w:left="0" w:right="0"/>{jc}</w:pPr><w:r><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/>'
         f'<w:sz w:val="20"/></w:rPr><w:t>{tok}</w:t></w:r></w:p>')
    bord = "".join(dw._border(s, b[s]) for s in ("top", "left", "bottom", "right"))
    mar = ('<w:tcMar><w:top w:w="0" w:type="dxa"/><w:left w:w="%d" w:type="dxa"/>'
           '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="%d" w:type="dxa"/></w:tcMar>' % (MAR, MAR)) if TCMAR else ""
    return (f'<w:tc><w:tcPr><w:tcW w:w="{dw.tw(COLW)}" w:type="dxa"/><w:tcBorders>{bord}</w:tcBorders>'
            f'{mar}<w:vAlign w:val="top"/></w:tcPr>{p}</w:tc>')


def table(name, outer, inner, y0):
    rows = []
    for r in range(3):
        cells = []
        for c in range(3):
            def side(is_outer):
                w = outer if is_outer else inner
                return (w, "#000000") if w else None
            b = {"top": side(r == 0), "bottom": side(r == 2), "left": side(c == 0), "right": side(c == 2)}
            align = ["left", "center", "right"][c]
            cells.append(cell_xml(f"{name[0].upper()}{r}{c}q", align, b))
        rows.append(f'<w:tr><w:trPr><w:trHeight w:val="{dw.tw(ROWH)}" w:hRule="exact"/></w:trPr>{"".join(cells)}</w:tr>')
    tbl = ('<w:tbl><w:tblPr><w:tblW w:w="%d" w:type="dxa"/><w:tblInd w:w="0" w:type="dxa"/><w:tblLayout w:type="fixed"/>'
           '<w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="0" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/>'
           '<w:right w:w="0" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>' % dw.tw(3 * COLW)
           + "".join(f'<w:gridCol w:w="{dw.tw(COLW)}"/>' for _ in range(3)) + "</w:tblGrid>" + "".join(rows) + "</w:tbl>")
    return tbl


def main():
    ids = dw.Ids()
    runs = []
    for k, (name, o, i) in enumerate(VARIANTS):
        y0 = 20 + k * 45
        runs.append(dw.textbox(ids, (X0, y0, X0 + 3 * COLW, y0 + 3 * ROWH), table(name, o, i, y0) + dw.empty_para(), "t", 1000 + k))
    doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {dw.NS}><w:body>{dw.anchor_para("".join(runs))}'
           '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="0" w:right="0" w:bottom="0" w:left="0" '
           'w:header="0" w:footer="0" w:gutter="0"/></w:sectPr></w:body></w:document>')
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / "tables.docx"
    src = zipfile.ZipFile(OUT / "lines.docx")
    with zipfile.ZipFile(p, "w") as z:
        for n in src.namelist():
            z.writestr(n, doc if n == "word/document.xml" else src.read(n))
    for rname, pdf in (("LO", render_to_pdf(p, OUT)), ("Word", render_docx_word(p, OUT / "tables.word.pdf"))):
        pm = parse_pdf(pdf).pages[0]
        print(f"\n== {rname}")
        segs = merge_segments(pm.segments)
        words = {sp.text.strip(): sp for sp in pm.spans()}
        for k, (name, o, i) in enumerate(VARIANTS):
            y0 = 20 + k * 45
            hs = sorted({round(s.y0 - y0, 2) for s in segs if s.orient == "H" and y0 - 2 < s.y0 < y0 + 33})
            vs = sorted({round(s.x0 - X0, 2) for s in segs if s.orient == "V" and y0 - 2 < (s.y0 + s.y1) / 2 < y0 + 33})
            print(f"{name:<6} H: {hs}  V: {vs}")
            for r in range(3):
                out = []
                for c in range(3):
                    sp = words.get(f"{name[0].upper()}{r}{c}q")
                    if not sp:
                        out.append("—")
                        continue
                    cx0 = X0 + c * COLW
                    left = sp.chars[0].x0 - cx0
                    right = cx0 + COLW - sp.chars[-1].bbox[2]
                    base = sp.origin[1] - (y0 + r * ROWH)
                    out.append(f"L{left:+.2f} R{right:+.2f} B{base:.2f}")
                print("      ", " | ".join(out))


if __name__ == "__main__":
    main()
