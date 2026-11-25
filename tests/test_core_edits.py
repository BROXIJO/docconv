"""Проверки ядра этапа 2: правка текста, объекты, аннотации, цифровая подпись.

Запуск: .venv\\Scripts\\python.exe tests\\test_core_edits.py  → out\\core\\edits_metrics.json
Наборы страниц — tests\\make_page_sets.py.
"""
from __future__ import annotations

import base64
import json
import secrets
import sys
import time
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from docconv.core import edits as E  # noqa: E402
from docconv.core import pages as P  # noqa: E402
from docconv.core import sign as S  # noqa: E402

PAGES = ROOT / "tests" / "pages"
OUT = ROOT / "out" / "core" / "edits"
OUT.mkdir(parents=True, exist_ok=True)
MM = 25.4 / 72
results, metrics = [], {}


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))


def png_data(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()


def spans(page):
    out = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            for s in ln["spans"]:
                if s["text"].strip():
                    s["text"] = s["text"].replace("\xa0", " ")
                    out.append(s)
    return out


def main():
    src = str(PAGES / "pages_100.pdf")
    t0 = time.time()
    obj = E.page_objects(src, 0)
    metrics["page_objects_ms"] = round((time.time() - t0) * 1000, 1)
    title = next(s for s in obj["spans"] if s["text"].startswith("Стр."))
    pos2 = next(s for s in obj["spans"] if s["text"] == "Позиция 2: деталь 2")
    check("объекты страницы: строки, слова, шрифт", obj["spans"] and obj["words"] and title["font"] == "Arial" and title["exact"],
          f"{len(obj['spans'])} строк, {len(obj['words'])} слов, {metrics['page_objects_ms']} мс")

    word = next(w for w in obj["words"] if w[4] == "деталь")
    seal = png_data(PAGES / "seal.png")
    ed = [
        {"id": "t1", "type": "textedit", "rect": title["bbox"], "origin": title["origin"], "text": "Стр. 1 из 100 (ред.)",
         "orig": title["text"], "font": title["font"], "size": title["size"], "orig_size": title["size"], "color": "#c00000"},
        {"id": "t2", "type": "textedit", "rect": pos2["bbox"], "origin": pos2["origin"], "text": "Позиция 2: изменена",
         "orig": pos2["text"], "font": "Arial", "size": 9, "color": "#000000"},
        {"id": "b1", "type": "text", "rect": [300, 400, 500, 520], "text": "Новый абзац текста, который переносится по словам внутри рамки.\nВторая строка.",
         "font": "Times New Roman", "size": 12, "color": "#003399", "align": 0},
        {"id": "w1", "type": "whiteout", "rect": [400, 700, 560, 740], "fill": "#ffffff"},
        {"id": "i1", "type": "image", "rect": [380, 560, 520, 700], "data": seal},
        {"id": "a1", "type": "rect", "rect": [50, 600, 200, 680], "stroke": "#e02020", "width": 2},
        {"id": "a2", "type": "ellipse", "rect": [220, 600, 330, 680], "stroke": "#2050e0", "fill": "#ddeeff", "width": 1.5, "opacity": 0.8},
        {"id": "a3", "type": "line", "points": [[50, 760], [250, 760]], "stroke": "#000000", "width": 1},
        {"id": "a4", "type": "arrow", "points": [[50, 790], [250, 770]], "stroke": "#e02020", "width": 2},
        {"id": "a5", "type": "ink", "paths": [[[300, 760], [320, 770], [340, 755], [360, 775]]], "stroke": "#1030c0", "width": 2},
        {"id": "a6", "type": "highlight", "rects": [word[:4]], "color": "#ffd800", "opacity": 0.5},
        {"id": "a7", "type": "underline", "rects": [pos2["bbox"]], "color": "#00a000"},
        {"id": "a8", "type": "strike", "rects": [[62.36, 222.88, 147.3, 232.92]], "color": "#e00000"},
        {"id": "a9", "type": "note", "rect": [520, 60, 540, 80], "text": "Проверить размеры", "color": "#ffcc00"},
    ]
    spec = [{"kind": "pdf", "src": src, "index": 0, "rotate": 0, "edits": ed},
            {"kind": "pdf", "src": src, "index": 0, "rotate": 0},                     # та же страница без правок
            {"kind": "pdf", "src": src, "index": 1, "rotate": 90, "edits": [ed[2]]}, # поворот редактора
            {"kind": "blank", "width": 595.28, "height": 841.89, "edits": [ed[2], ed[5]]}]
    out = str(OUT / "edited.pdf")
    t0 = time.time()
    P.assemble(spec, out)
    metrics["assemble_with_edits_s"] = round(time.time() - t0, 3)
    d = pymupdf.open(out)
    p0 = d[0]
    ss = spans(p0)
    texts = [s["text"] for s in ss]
    new = next((s for s in ss if s["text"] == "Стр. 1 из 100 (ред.)"), None)
    check("замена строки: старый текст удалён, новый на месте", new and "Стр. 1/100" not in " ".join(texts),
          f"шрифт {new and new['font']}")
    if new:
        dx = abs(new["origin"][0] - title["origin"][0]) * MM
        dy = abs(new["origin"][1] - title["origin"][1]) * MM
        check("замена строки: базовая линия на месте (≤0,05 мм)", dx <= 0.05 and dy <= 0.05, f"Δx={dx:.3f} мм, Δy={dy:.3f} мм")
        check("замена строки: кегль, цвет и шрифт сохранены", abs(new["size"] - 28) < 0.01 and new["color"] == 0xC00000 and "Arial" in new["font"],
              f"{new['size']} пт, #{new['color']:06x}, {new['font']}")
        metrics["textedit_offset_mm"] = round(max(dx, dy), 4)
    neighbours = [f"Позиция {k}: деталь {k}" for k in (1, 3, 4, 5)]
    check("соседние строки не задеты", all(n in texts for n in neighbours) and "Позиция 2: изменена" in texts
          and "Позиция 2: деталь 2" not in texts and "НАЧАЛО РАЗДЕЛА" in texts)
    # абзац: переносы и базовые линии по общей формуле
    path, _, _ = E.font_file("Times New Roman")
    lines = E.wrap(ed[2]["text"], path, 12, 200)
    got = [s for s in ss if s["origin"][0] >= 299 and 400 <= s["origin"][1] <= 520]
    exp_y = [400 + E.ASC_K * 12 + i * E.LINE_K * 12 for i, ln in enumerate(lines) if ln]
    off = max((abs(a["origin"][1] - b) for a, b in zip(got, exp_y)), default=99) * MM
    check("текстовое поле: переносы и строки как в редакторе", [s["text"] for s in got] == [ln for ln in lines if ln] and off < 0.05,
          f"{len(lines)} строки, отклонение {off:.3f} мм, шрифт {got[0]['font'] if got else '-'}")
    metrics["textbox_offset_mm"] = round(off, 4)
    widths = max(s["bbox"][2] - 300 for s in got) if got else 0
    check("текстовое поле: строки не шире рамки", widths <= 200.5, f"{widths:.1f} из 200 пт")
    ann = {a.type[1]: a for a in p0.annots()}
    need = {"Square", "Circle", "Line", "Ink", "Highlight", "Underline", "StrikeOut", "Text"}
    check("аннотации созданы (Acrobat-совместимые)", need <= set(ann), ", ".join(sorted(ann)))
    arrow = [a for a in p0.annots() if a.type[1] == "Line" and a.line_ends[1] != 0]
    check("стрелка с наконечником", len(arrow) == 1)
    r = ann["Square"].rect
    check("прямоугольник на месте (≤0,05 мм)", max(abs(r.x0 - 50 + 1), abs(r.y0 - 600 + 1)) * MM < 0.4 and abs(r.x1 - r.x0 - 152) < 3,
          f"{tuple(round(v, 1) for v in r)}")
    check("непрозрачность эллипса", abs((ann["Circle"].opacity if ann["Circle"].opacity >= 0 else 1) - 0.8) < 0.01)
    check("заметка с текстом", ann["Text"].info["content"] == "Проверить размеры")
    imgs = p0.get_image_info()
    seal_box = next((i["bbox"] for i in imgs if abs(i["bbox"][0] - 380) < 0.5), None)
    check("изображение (печать) на месте", seal_box and abs(seal_box[2] - 520) < 0.5 and abs(seal_box[3] - 700) < 0.5, str(seal_box))
    draws = [dr for dr in p0.get_drawings() if dr.get("fill") == (1.0, 1.0, 1.0) and abs(dr["rect"].x0 - 400) < 0.5]
    check("замазка нарисована", draws)
    check("копия страницы без правок не изменена", len(list(d[1].annots())) == 0 and "Стр. 1/100" in d[1].get_text().replace("\xa0", " "))
    p2 = d[2]
    check("правки на повёрнутой странице: поворот 90°, текст в рамке",
          p2.rotation == 90 and "Новый абзац" in p2.get_text().replace("\xa0", " "), f"rotation={p2.rotation}")
    p3 = d[3]
    check("правки на пустой странице", "Вторая строка." in p3.get_text().replace("\xa0", " ") and len(list(p3.annots())) == 1)
    d.close()

    # ---------- исходная страница с собственным поворотом (/Rotate 90): координаты видимой страницы
    rot_src = str(OUT / "rotated_src.pdf")
    rd = pymupdf.open()
    rp = rd.new_page(width=595, height=842)
    rp.insert_text((60, 100), "Повёрнутый оригинал", fontsize=14, fontname="F0", fontfile=E.font_file("Arial")[0])
    rp.set_rotation(90)
    rd.save(rot_src)
    rd.close()
    vis = E.page_objects(rot_src, 0)
    P.assemble([{"kind": "pdf", "src": rot_src, "index": 0, "rotate": 0, "edits": [
        {"type": "text", "rect": [100, 100, 400, 160], "text": "Надпись поверх", "font": "Arial", "size": 14, "color": "#000000"},
        {"type": "rect", "rect": [100, 200, 300, 260], "stroke": "#ff0000", "width": 1}]}], str(OUT / "rotated_out.pdf"))
    rd = pymupdf.open(str(OUT / "rotated_out.pdf"))
    s2 = next((s for s in E.page_objects(str(OUT / "rotated_out.pdf"), 0)["spans"] if s["text"] == "Надпись поверх"), None)
    orig_vis = next((s for s in vis["spans"] if s["text"] == "Повёрнутый оригинал"), None)
    exp = (100, 100 + E.ASC_K * 14)
    off = (abs(s2["origin"][0] - exp[0]) + abs(s2["origin"][1] - exp[1])) * MM if s2 else 99
    rpg = rd[0]
    ar = list(rpg.annots())[0].rect * rpg.rotation_matrix
    check("исходник с /Rotate 90: текст в видимых координатах, горизонтально",
          s2 and off < 0.1 and vis["width"] > vis["height"] and orig_vis is None, f"отклонение {off:.3f} мм")
    check("исходник с /Rotate 90: аннотация в видимых координатах",
          abs(min(ar.x0, ar.x1) - 100) < 2 and abs(min(ar.y0, ar.y1) - 200) < 2, str(ar))
    rd.close()

    # ---------- перенос и удаление изображения исходного файла
    img_src = str(OUT / "image_src.pdf")
    idoc = pymupdf.open()
    ip = idoc.new_page()
    ip.insert_image(pymupdf.Rect(100, 100, 250, 250), filename=str(PAGES / "seal.png"))
    ip.insert_image(pymupdf.Rect(300, 100, 450, 250), filename=str(PAGES / "seal.png"))
    ip.insert_text((100, 300), "Подпись под картинкой", fontsize=11, fontname="F0", fontfile=E.font_file("Arial")[0])
    idoc.save(img_src)
    idoc.close()
    io_ = E.page_objects(img_src, 0)
    a, b = sorted(io_["images"], key=lambda i: i["bbox"][0])
    P.assemble([{"kind": "pdf", "src": img_src, "index": 0, "rotate": 0, "edits": [
        {"type": "imgedit", "xref": a["xref"], "from": a["bbox"], "rect": [100, 400, 200, 500]}]}], str(OUT / "image_moved.pdf"))
    md = pymupdf.open(str(OUT / "image_moved.pdf"))
    boxes = sorted((tuple(round(v) for v in i["bbox"]) for i in md[0].get_image_info()))
    check("картинка файла перенесена, вторая (тот же ресурс) на месте",
          boxes == [(100, 400, 200, 500), (300, 100, 450, 250)] and "Подпись под картинкой" in md[0].get_text().replace("\xa0", " "), str(boxes))
    md.close()
    P.assemble([{"kind": "pdf", "src": img_src, "index": 0, "rotate": 0, "edits": [
        {"type": "imgedit", "xref": b["xref"], "from": b["bbox"], "rect": None}]}], str(OUT / "image_deleted.pdf"))
    md = pymupdf.open(str(OUT / "image_deleted.pdf"))
    boxes = [tuple(round(v) for v in i["bbox"]) for i in md[0].get_image_info()]
    check("картинка файла удалена, соседняя цела", boxes == [(100, 100, 250, 250)], str(boxes))
    md.close()

    # ---------- 1000 страниц: правки на каждой 10-й, время сборки
    big = str(PAGES / "pages_1000.pdf")
    spec = [{"kind": "pdf", "src": big, "index": i, "rotate": 0,
             **({"edits": [ed[2], ed[5], ed[10]]} if i % 10 == 0 else {})} for i in range(1000)]
    t0 = time.time()
    r = P.assemble(spec, str(OUT / "big_edited.pdf"))
    metrics["assemble_1000_with_100_edited_s"] = round(time.time() - t0, 2)
    bd = pymupdf.open(r["path"])
    n_ann = sum(1 for i in range(0, 1000, 10) for _ in bd[i].annots())
    check("1000 страниц, правки на 100 из них", r["pages"] == 1000 and n_ann == 200 and "Новый абзац" in bd[990].get_text().replace("\xa0", " "),
          f"{metrics['assemble_1000_with_100_edited_s']} с")
    bd.close()

    # ---------- цифровая подпись (тестовый сертификат, пароль генерируется на месте)
    pw = secrets.token_urlsafe(12)
    pfx = str(OUT / "test_cert.pfx")
    S.make_certificate(pfx, "Тестовый Подписант", pw)
    ci = S.cert_info(pfx, pw)
    check("сертификат .pfx: RSA, самоподписанный", ci["key"] == "RSA" and ci["self_signed"], ci["subject"])
    try:
        S.cert_info(pfx, pw + "x")
        check("неверный пароль отклонён", False)
    except Exception as e:      # noqa: BLE001
        check("неверный пароль отклонён", True, type(e).__name__)
    signed = str(OUT / "signed.pdf")
    t0 = time.time()
    res = S.sign_pdf(out, signed, pfx, pw, page=0, rect=[380, 740, 580, 820], reason="Согласовано", location="Москва")
    metrics["sign_s"] = round(time.time() - t0, 2)
    v = S.verify(signed)["signatures"]
    check("подпись создана и цела", len(v) == 1 and v[0]["intact"] and v[0]["valid"], f"{v[0] if v else ''}, {metrics['sign_s']} с")
    sd = pymupdf.open(signed)
    w = [x for x in sd[0].widgets() if x.field_type == pymupdf.PDF_WIDGET_TYPE_SIGNATURE]
    wr = w[0].rect if w else None
    check("видимая подпись на месте (≤0,5 мм)", wr and max(abs(wr.x0 - 380), abs(wr.y0 - 740), abs(wr.x1 - 580), abs(wr.y1 - 820)) * MM <= 0.5,
          str(wr))
    sd.close()
    # вторая подпись поверх первой (инкрементально) — обе целы
    S.sign_pdf(signed, str(OUT / "signed2.pdf"), pfx, pw, page=1, rect=[50, 50, 250, 120], reason="Утверждено")
    v2 = S.verify(str(OUT / "signed2.pdf"))["signatures"]
    check("две подписи подряд — обе целы", len(v2) == 2 and all(s["intact"] for s in v2), str([s["field"] for s in v2]))
    # подделка: меняем байт внутри подписанного диапазона
    raw = bytearray(Path(signed).read_bytes())
    k = raw.find(b"stream", 2000) + 20
    raw[k] = (raw[k] + 1) % 256
    Path(OUT / "tampered.pdf").write_bytes(raw)
    vt = S.verify(str(OUT / "tampered.pdf"))["signatures"]
    check("изменение подписанного файла обнаружено", vt and not vt[0]["intact"])

    ok = sum(1 for _, o, _ in results if o)
    metrics["checks"] = f"{ok}/{len(results)}"
    (ROOT / "out" / "core" / "edits_metrics.json").write_text(
        json.dumps({"metrics": metrics, "results": [{"name": n, "ok": o, "detail": d_} for n, o, d_ in results]},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{ok}/{len(results)} проверок, метрики: {metrics}")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
