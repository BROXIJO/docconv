"""Калибровка положения базовой линии при точном межстрочном интервале.

Строит DOCX из надписей с одной строкой (шрифт × кегль × высота строки), рендерит в LO и Word
и измеряет расстояние от верха надписи до базовой линии. Подгоняет модель
    baseline = top + L - descent + k * (L - natural),
где natural = (winAscent + winDescent) * кегль.
"""
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from docconv import docx_writer as dw  # noqa: E402
from docconv.fonts import FontIndex  # noqa: E402
from docconv.model import MM_TO_PT  # noqa: E402
from docconv.pdf_parser import parse_pdf  # noqa: E402
from docconv.verify import render_to_pdf  # noqa: E402
from docconv.word_render import render_docx_word  # noqa: E402

OUT = ROOT / "out" / "calib"
FONTS = [("Times New Roman", False, False), ("Arial", False, False), ("Arial", True, False),
         ("GOST Common", False, True), ("Calibri", False, False)]
SIZES = [7, 10, 12, 16]
FACTORS = [0.9, 1.0, 1.15, 1.3, 1.6, 2.0]


def build():
    ids = dw.Ids()
    runs, cases = [], []
    x, y, n = 10.0, 10.0, 0
    for fam, b, i in FONTS:
        for size in SIZES:
            for f in FACTORS:
                L = size / MM_TO_PT * f
                tok = f"Hx{n:03d}"
                fa = dw.esc(fam)
                rpr = (f'<w:rFonts w:ascii="{fa}" w:hAnsi="{fa}" w:cs="{fa}"/>' + ("<w:b/>" if b else "")
                       + ("<w:i/>" if i else "") + f'<w:sz w:val="{size * 2}"/>')
                p = (f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="{dw.tw(L)}" w:lineRule="exact"/>'
                     f'</w:pPr><w:r><w:rPr>{rpr}</w:rPr><w:t>{tok}</w:t></w:r></w:p>')
                runs.append(dw.textbox(ids, (x, y, x + 30, y + L + 2), p, "c", 1000 + n, wrap=False))
                cases.append({"tok": tok, "family": fam, "bold": b, "italic": i, "size": size, "L": L,
                              "top": y})
                n += 1
                x += 32
                if x > 180:
                    x, y = 10.0, y + 12
                if y > 280:
                    pass
    pages = []
    # разбиваем на страницы по 24 строки сетки
    per_page = 6 * 22
    for k in range(0, len(runs), per_page):
        pages.append(runs[k:k + per_page])
    # координаты y по страницам
    for idx, c in enumerate(cases):
        c["page"] = idx // per_page
        c["top"] = 10.0 + ((idx % per_page) // 6) * 12
    body = []
    ids2 = dw.Ids()
    for pi, pr in enumerate(pages):
        rr = []
        for j, c in enumerate(cases[pi * per_page:(pi + 1) * per_page]):
            xx = 10.0 + (j % 6) * 32
            fa = dw.esc(c["family"])
            rpr = (f'<w:rFonts w:ascii="{fa}" w:hAnsi="{fa}" w:cs="{fa}"/>' + ("<w:b/>" if c["bold"] else "")
                   + ("<w:i/>" if c["italic"] else "") + f'<w:sz w:val="{c["size"] * 2}"/>')
            p = (f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="{dw.tw(c["L"])}" w:lineRule="exact"/>'
                 f'</w:pPr><w:r><w:rPr>{rpr}</w:rPr><w:t>{c["tok"]}</w:t></w:r></w:p>')
            c["x"] = xx
            rr.append(dw.textbox(ids2, (xx, c["top"], xx + 30, c["top"] + c["L"] + 2), p, "c", 1000 + j, wrap=False))
        sect = ('<w:sectPr><w:type w:val="nextPage"/><w:pgSz w:w="11906" w:h="16838"/>'
                '<w:pgMar w:top="0" w:right="0" w:bottom="0" w:left="0" w:header="0" w:footer="0" w:gutter="0"/></w:sectPr>')
        body.append(dw.anchor_para("".join(rr), sect if pi < len(pages) - 1 else ""))
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {dw.NS}><w:body>'
                + "".join(body) + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="0" w:right="0" '
                'w:bottom="0" w:left="0" w:header="0" w:footer="0" w:gutter="0"/></w:sectPr></w:body></w:document>')
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / "lines.docx"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                   '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                   '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rS" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                   '<Relationship Id="rT" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/></Relationships>')
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", dw.STYLES)
        z.writestr("word/settings.xml", dw.SETTINGS)
    return p, cases


def measure(pdf, cases):
    m = parse_pdf(pdf)
    found = {}
    for pm in m.pages:
        for sp in pm.spans():
            t = sp.text.strip()
            if t.startswith("Hx"):
                found[(pm.index, t)] = (sp.origin[1], sp.origin[0])
    rows = []
    for c in cases:
        f = found.get((c["page"], c["tok"]))
        if f:
            rows.append({**c, "base_off": f[0] - c["top"], "x_off": f[1] - c["x"]})
    return rows


def main():
    p, cases = build()
    idx = FontIndex.get()
    res = {}
    for name, pdf in (("LO", render_to_pdf(p, OUT)), ("Word", render_docx_word(p, OUT / "lines.word.pdf"))):
        rows = measure(pdf, cases)
        res[name] = rows
        print(f"\n== {name}: измерено {len(rows)}/{len(cases)}")
        for fam, b, i in FONTS:
            face = idx.face_by_family(fam, b, i)
            vm = idx.vmetrics(face)
            rs = [r for r in rows if r["family"] == fam and r["bold"] == b and r["italic"] == i]
            # модель: off = L - D*s + k*(L - N*s), s — кегль в мм
            X, Y = [], []
            for r in rs:
                s = r["size"] / MM_TO_PT
                X.append([r["L"], s])
                Y.append(r["base_off"])
            A = np.array(X)
            coef, *_ = np.linalg.lstsq(A, np.array(Y), rcond=None)
            pred = A @ coef
            err = np.abs(pred - np.array(Y)).max()
            print(f"{fam:<16}{'Ж' if b else ' '}{'К' if i else ' '} off = {coef[0]:.3f}·L {coef[1]:+.3f}·s  "
                  f"(макс. ошибка {err:.3f} мм) | win asc {vm['win_ascent']:.3f} desc {vm['win_descent']:.3f} "
                  f"hhea {vm['hhea_ascent']:.3f}/{vm['hhea_descent']:.3f} gap {vm['line_gap']:.3f}")
            for r in rs[:6] if fam == "Times New Roman" else []:
                print(f"    s={r['size']} L={r['L']:.2f} off={r['base_off']:.3f} x_off={r['x_off']:.3f}")
    (OUT / "lines.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
