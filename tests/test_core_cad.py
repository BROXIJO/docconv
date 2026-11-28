"""Чертежи AutoCAD: DWG/DXF → страницы (каждый лист — своего формата) и страницы → DXF/DWG.

1. plan.dxf / plan.dwg (tests/make_dwg.py): два листа — A3 альбомный и A4 книжный, названия листов — закладки.
2. DWG читается и через ODA File Converter, и встроенным LibreDWG (если ODA нет).
3. Страницы PDF → DXF и DWG: число листов, размеры листов, текст и картинки; файл снова открывается.

Запуск: .venv\\Scripts\\python.exe tests\\test_core_cad.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from docconv.core import cad  # noqa: E402

OUT = ROOT / "out" / "core" / "dwg"
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), str(detail)))
    print(("OK   " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def mm(p):
    return (round(p.rect.width * 25.4 / 72), round(p.rect.height * 25.4 / 72))


def main():
    import make_dwg
    dxf = make_dwg.make(OUT / "plan.dxf")
    st = cad.status()
    check("установлены модули DWG", st["libredwg"], st)
    dwg = OUT / "plan.dwg"
    if st["oda"]:
        cad.convert_cad(str(dxf), str(dwg))
    for src, tag in ((dxf, "DXF"), (dwg, "DWG (ODA)" if st["oda"] else "DWG")):
        if not src.exists():
            continue
        out = OUT / f"check_{src.suffix[1:]}.pdf"
        r = cad.cad_to_pdf(str(src), str(out))
        d = pymupdf.open(out)
        sizes = [mm(p) for p in d]
        ink = [sum(1 for v in p.get_pixmap(dpi=20, colorspace=pymupdf.csGRAY).samples if v < 200) for p in d]
        check(f"{tag}: листы → страницы своего формата, закладки по названиям",
              r["names"] == ["Лист1", "Лист2"] and sizes == [(420, 297), (210, 297)] and [t[1] for t in d.get_toc()] == ["Лист1", "Лист2"]
              and all(k > 50 for k in ink), f"{sizes}; заполнено {ink}")
        d.close()
    if dwg.exists() and st["libredwg"]:                     # без ODA — встроенный LibreDWG
        keep = cad.oda_exe
        cad.oda_exe = lambda: None
        try:
            r = cad.cad_to_pdf(str(dwg), str(OUT / "check_libredwg.pdf"))
            check("DWG читается и без ODA (LibreDWG)", r["pages"] == 2, r)
        except Exception as e:                              # noqa: BLE001
            check("DWG читается и без ODA (LibreDWG)", False, e)
        finally:
            cad.oda_exe = keep
    # надписи как в DWG из Revit/AutoCAD: стиль GOST со сжатием 0,9, коды \W.9; и кавычки «»
    import ezdxf
    d2 = ezdxf.new("R2018")
    d2.styles.add("GOST Common", font="GOST_Common.ttf").dxf.width = 0.9
    ms = d2.modelspace()
    a = ms.add_mtext("Обустройство", dxfattribs={"style": "GOST Common", "char_height": 2.5})
    b = ms.add_mtext("\\fGOST Common|b0|i0|c204|p34|;\\W.9;.", dxfattribs={"style": "GOST Common", "char_height": 2.5})
    c = ms.add_mtext("«Обустройство»", dxfattribs={"style": "GOST Common", "char_height": 2.5})
    cad._fix_mtext(d2)
    check("надписи: сжатие стиля 0,9 подставлено, код \\W.9; исправлен, кавычки — другим шрифтом",
          a.text.startswith("\\W0.9;") and "\\W0.9;" in b.text and "9;." not in b.plain_text() and "{\\fArial" in c.text,
          f"{a.text[:12]!r} {b.text[-10:]!r}")
    # DXF от LibreDWG: русские буквы кодами U+0412, перепутанные номера видовых экранов листа
    bs = "\\"
    d3 = ezdxf.new("R2018")
    lay3 = d3.layouts.get("Layout1")
    t3 = lay3.add_mtext(bs + "U+0412" + bs + "U+0435" + bs + "U+0434")
    d3.blocks.new("FRAME").add_attdef("A", text=bs + "U+041B")
    ins = lay3.add_blockref("FRAME", (0, 0))
    ins.add_attrib("A", bs + "U+0418" + bs + "U+041E" + bs + "U+0421")
    for v in list(lay3.query("VIEWPORT")):
        lay3.delete_entity(v)
    content = lay3.add_viewport((100, 100), (180, 120), (0, 0), 120)
    own = lay3.add_viewport((6, 4.5), (12, 9), (6, 4.5), 9)
    content.dxf.id, content.dxf.status, content.dxf.flags = 1, 1, 32768
    own.dxf.id, own.dxf.status, own.dxf.flags = 2, 1, 32800
    lay3.dxf_layout.dxf.discard("viewport_handle")
    cad._fix_unicode(d3)
    cad._fix_viewports(d3)
    check("LibreDWG: коды U+ стали буквами, экран с планом рисуется",
          t3.text == "Вед" and ins.attribs[0].dxf.text == "ИОС" and own.dxf.status == 1 and content.dxf.status == 2,
          f"{t3.text!r} {ins.attribs[0].dxf.text!r} status {own.dxf.status}/{content.dxf.status}")
    # страницы → чертёж
    src = OUT / "export_src.pdf"
    d = pymupdf.open()
    for w, h in ((842, 595), (595, 842)):
        p = d.new_page(width=w, height=h)
        p.draw_rect(pymupdf.Rect(30, 30, w - 30, h - 30), width=1.5)
        p.insert_text((60, 90), "Лист чертежа Ø 25", fontsize=14, fontname="A", fontfile=r"C:\Windows\Fonts\arial.ttf")
        sh = p.new_shape(); sh.draw_circle((w / 2, h / 2), 60); sh.finish(fill=(1, 0.8, 0), color=(0, 0, 1)); sh.commit()
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 20), False); pix.set_rect(pix.irect, (200, 30, 30))
        p.insert_image(pymupdf.Rect(w - 150, h - 90, w - 70, h - 50), pixmap=pix)
    d.save(src)
    d.close()
    fmts = ["dxf"] + (["dwg"] if st["oda"] else [])
    for fmt in fmts:
        out = OUT / f"export.{fmt}"
        r = cad.pdf_to_cad(str(src), str(out))
        import ezdxf
        if fmt == "dxf":
            doc = ezdxf.readfile(out)
            lays = [lay for lay in doc.layouts if not lay.is_modelspace]
            texts = [e.dxf.text for lay in lays for e in lay.query("TEXT")]
            ok = len(lays) == 2 and any("Ø 25" in t for t in texts) and r["images"] == 2 and all(len(lay.query("HATCH")) for lay in lays)
            check("PDF → DXF: две страницы — два листа, текст, заливки, картинки", ok, f"{len(lays)} листа, текст {texts[:2]}, картинок {r['images']}")
        back = cad.cad_to_pdf(str(out), str(OUT / f"export_back_{fmt}.pdf"))
        b = pymupdf.open(OUT / f"export_back_{fmt}.pdf")
        check(f"PDF → {fmt.upper()} → снова страницы того же формата", [mm(p) for p in b] == [(297, 210), (210, 297)], [mm(p) for p in b])
        b.close()
    ok = sum(1 for r in results if r[1])
    print(f"\nИтого: {ok}/{len(results)}")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "tests"))
    sys.exit(main())
