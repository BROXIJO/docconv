"""Проверки ядра этапа 3: формы, распознавание полей, сокрытие с проверкой файла, OCR и поиск,
замена по документу, сравнение версий, водяной знак / колонтитулы / Bates, сжатие, пакетная обработка,
отмена длительной операции.

Запуск: .venv\\Scripts\\python.exe tests\\test_core_stage3.py  → out\\core\\stage3_metrics.json
Наборы страниц — tests\\make_page_sets.py.
"""
from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from docconv.core import batch as B  # noqa: E402
from docconv.core import compare as C  # noqa: E402
from docconv.core import edits as E  # noqa: E402
from docconv.core import forms as F  # noqa: E402
from docconv.core import pages as P  # noqa: E402
from docconv.core import search as S  # noqa: E402

PAGES = ROOT / "tests" / "pages"
OUT = ROOT / "out" / "core" / "stage3"
FIX = OUT / "fixtures"
MM = 25.4 / 72
ARIAL = r"C:\Windows\Fonts\arial.ttf"
results, metrics = [], {}


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))


def text(page, xy, s, size=11):
    page.insert_text(xy, s, fontsize=size, fontname="A", fontfile=ARIAL)


def ref(path, n=None):
    with pymupdf.open(path) as d:
        n = d.page_count if n is None else n
    return [{"kind": "pdf", "src": str(path), "index": i, "rotate": 0} for i in range(n)]


def vis_words(page):
    m = page.rotation_matrix if page.rotation else None
    return [((pymupdf.Rect(w[:4]) * m).normalize() if m else pymupdf.Rect(w[:4]), w[4]) for w in page.get_text("words")]


# ====================================================================== исходные файлы
def make_fixtures():
    if FIX.exists():
        shutil.rmtree(FIX)
    FIX.mkdir(parents=True)
    # 1) форма AcroForm
    d = pymupdf.open(); p = d.new_page()
    text(p, (50, 60), "Анкета", 16)
    labels = [("ФИО", 100), ("Город", 140), ("Дата рождения", 180)]
    for lab, y in labels:
        text(p, (50, y), lab + ":")
    for name, y, ft in (("fio", 88, "text"), ("city", 128, "combo"), ("birth", 168, "date")):
        F.add_field(p, {"ftype": ft, "rect": [160, y, 400, y + 18], "name": name, "options": ["Москва", "Казань", "Пермь"] if ft == "combo" else None},
                    lambda r: pymupdf.Rect(r))
    text(p, (75, 222), "Согласен на обработку данных")
    F.add_field(p, {"ftype": "check", "rect": [50, 210, 64, 224], "name": "agree"}, lambda r: pymupdf.Rect(r))
    F.add_field(p, {"ftype": "signature", "rect": [300, 260, 500, 320], "name": "sig"}, lambda r: pymupdf.Rect(r))
    d.save(FIX / "form.pdf"); d.close()

    # 2) «плоская» форма: подчёркивания, линии с подписью, квадратики, таблица
    d = pymupdf.open(); p = d.new_page()
    text(p, (50, 60), "Заявление", 16)
    text(p, (50, 110), "Фамилия: ______________________________")
    text(p, (50, 140), "Дата: _______________")
    text(p, (50, 180), "Адрес")
    p.draw_line((110, 182), (420, 182), width=0.8)
    for k, lab in enumerate(("Наличный расчёт", "Безналичный расчёт")):
        y = 220 + k * 24
        p.draw_rect(pymupdf.Rect(50, y - 10, 61, y + 1), width=0.8)
        text(p, (68, y), lab)
    # таблица: подпись слева, пустая клетка справа
    for row, lab in enumerate(("Телефон", "E-mail")):
        y0 = 290 + row * 22
        p.draw_rect(pymupdf.Rect(50, y0, 180, y0 + 22), width=0.6)
        p.draw_rect(pymupdf.Rect(180, y0, 420, y0 + 22), width=0.6)
        text(p, (55, y0 + 15), lab)
    text(p, (50, 400), "Подпись заявителя")
    p.draw_line((170, 402), (320, 402), width=0.8)
    p.draw_line((50, 440), (540, 440), width=1.5)          # просто линия оформления — не поле
    d.save(FIX / "flat_form.pdf"); d.close()
    flat_truth = [("text", [110, 96, 330, 113]), ("date", [80, 126, 190, 143]), ("text", [110, 166, 420, 182]),
                  ("check", [50, 210, 61, 221]), ("check", [50, 234, 61, 245]), ("text", [181, 291, 419, 311]),
                  ("text", [181, 313, 419, 333]), ("signature", [170, 386, 320, 402])]

    # 3) скан: страницы-картинки (одна повёрнута)
    src = pymupdf.open(); scan = pymupdf.open()
    scan_truth = []
    for k in range(3):
        sp = src.new_page()
        lines = [f"Протокол испытаний № {k + 1}7/2026", "Образец выдержал нагрузку 450 кН без разрушения",
                 "Ответственный: Сидоров Пётр Ильич, тел. +7 (912) 345-67-8" + str(k)]
        for i, s in enumerate(lines):
            text(sp, (60, 120 + i * 30), s, 13)
        scan_truth.append(lines)
        pix = sp.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
        if k < 2:
            np_ = scan.new_page(width=sp.rect.width, height=sp.rect.height)
            np_.insert_image(np_.rect, pixmap=pix)
        else:
            # скан, отсканированный «боком»: изображение лежит повёрнутым, /Rotate 90 выпрямляет его
            np_ = scan.new_page(width=sp.rect.height, height=sp.rect.width)
            np_.insert_image(np_.rect, pixmap=pix, rotate=90)
            np_.set_rotation(90)
    scan.save(FIX / "scan.pdf", deflate=True); scan.close(); src.close()

    # 4) документ для сокрытия: текст, печать (картинка), линия, комментарий, метаданные
    d = pymupdf.open(); p = d.new_page()
    text(p, (60, 100), "Договор № 77 с ООО «Ромашка»")
    text(p, (60, 130), "Паспорт: 45 06 123456, выдан ОВД Пресненского района")
    text(p, (60, 160), "Контакт: ivanov@example.ru, +7 (495) 123-45-67")
    p.insert_image(pymupdf.Rect(350, 200, 500, 350), filename=str(PAGES / "seal.png"))
    p.draw_line((360, 400), (480, 400), color=(0, 0, 1), width=2)
    p.add_text_annot((380, 410), "Секретный комментарий")
    d.set_metadata({"title": "Секретный договор", "author": "Иванов И. И."})
    d.save(FIX / "redact.pdf"); d.close()

    # 5) две версии для сравнения
    def version(path, change):
        d = pymupdf.open()
        for k in range(6):
            if change and k == 3:                                  # во второй версии удалена стр. 4
                continue
            p = d.new_page()
            text(p, (60, 80), f"Раздел {k + 1}. Технические требования", 14)
            body = f"Изделие должно выдерживать нагрузку {100 + k * 10} кН при температуре от минус 40 до плюс 50 градусов."
            if change and k == 1:
                body = body.replace("нагрузку 110 кН", "нагрузку 125 кН")
            text(p, (60, 120), body[:60]); text(p, (60, 140), body[60:])
            if k == 2:
                x = 420 if change else 360                          # печать сдвинута во второй версии
                p.insert_image(pymupdf.Rect(x, 300, x + 120, 420), filename=str(PAGES / "seal.png"))
            if change and k == 4:
                pn = d.new_page()                                   # во второй версии вставлена страница
                text(pn, (60, 80), "Дополнение. Требования к упаковке", 14)
        d.save(path); d.close()
    version(FIX / "v1.pdf", False)
    version(FIX / "v2.pdf", True)
    return flat_truth, scan_truth


# ====================================================================== проверки
def test_forms():
    f = F.form_fields(str(FIX / "form.pdf"))
    types = {x["name"]: x["type"] for x in f["pages"][0]}
    check("формы: поля читаются с типами", types == {"fio": "text", "city": "combo", "birth": "date", "agree": "check", "sig": "signature"}, str(types))
    city = next(x for x in f["pages"][0] if x["name"] == "city")
    check("формы: варианты списка", city["options"] == ["Москва", "Казань", "Пермь"], str(city["options"]))
    fio = next(x for x in f["pages"][0] if x["name"] == "fio")
    agree = next(x for x in f["pages"][0] if x["name"] == "agree")
    edits = [{"type": "formval", "xref": fio["xref"], "name": "fio", "value": "Петров Иван Сергеевич"},
             {"type": "formval", "xref": city["xref"], "name": "city", "value": "Казань"},
             {"type": "formval", "xref": agree["xref"], "name": "agree", "value": True},
             {"type": "formval", "name": "birth", "value": "01.02.1990"},
             {"type": "field", "ftype": "text", "rect": [160, 360, 400, 378], "name": "Примечание", "value": "нет"},
             {"type": "field", "ftype": "check", "rect": [50, 400, 64, 414], "name": "Копия", "value": True}]
    out = OUT / "form_filled.pdf"
    t0 = time.time()
    P.assemble([{**ref(FIX / "form.pdf")[0], "edits": edits}], str(out))
    metrics["form_fill_ms"] = round((time.time() - t0) * 1000, 1)
    g = {x["name"]: x for x in F.form_fields(str(out))["pages"][0]}
    ok = g["fio"]["value"] == "Петров Иван Сергеевич" and g["city"]["value"] == "Казань" and g["agree"]["value"] is True \
        and g["birth"]["value"] == "01.02.1990" and g["Примечание"]["value"] == "нет" and g["Копия"]["value"] is True
    check("формы: заполнение и новые поля сохраняются", ok, f"{metrics['form_fill_ms']} мс")
    with pymupdf.open(out) as d:
        k, v = d.xref_get_key(d.pdf_catalog(), "AcroForm/Fields")
        nf = len(re.findall(r"\d+ 0 R", v)) if k == "array" else 0
    check("формы: все поля в списке /AcroForm /Fields (видны в Acrobat)", nf == 7, f"{nf} из 7")
    # внешний вид заполненного поля (видно в любой программе): текст значения на странице
    with pymupdf.open(out) as d:
        txt = d[0].get_text("text", flags=0)
        has_ap = all(d.xref_get_key(w.xref, "AP")[0] == "dict" for w in d[0].widgets())
    check("формы: у полей есть внешний вид (/AP) для Acrobat", has_ap)
    nr = next(x for x in F.form_fields(str(out))["pages"][0] if x["name"] == "Примечание")["rect"]
    err = max(abs(a - b) for a, b in zip(nr, [160, 360, 400, 378])) * MM
    metrics["field_rect_mm"] = round(err, 3)
    check("формы: рамка нового поля на месте", err < 0.05, f"{err:.3f} мм")
    # дата в формате Acrobat
    with pymupdf.open(out) as d:
        w = next(w for w in d[0].widgets() if w.field_name == "birth")
        fmt = F.date_format(d, w.xref)
        check("формы: поле даты с форматом AFDate", fmt == "dd.mm.yyyy", str(fmt))
    # цифровая подпись в готовое поле подписи формы
    import secrets
    from docconv.core import sign as SG
    pw = secrets.token_urlsafe(12)
    pfx = OUT / "test_cert.pfx"
    SG.make_certificate(str(pfx), "Тестовый Подписант", pw)
    signed = OUT / "form_signed.pdf"
    t0 = time.time()
    SG.sign_pdf(str(out), str(signed), str(pfx), pw, page=0, field="sig", reason="Проверка")
    metrics["sign_field_s"] = round(time.time() - t0, 2)
    v = SG.verify(str(signed))["signatures"]
    sf = next((x for x in F.form_fields(str(signed))["pages"][0] if x["name"] == "sig"), None)
    check("формы: цифровая подпись в готовое поле", len(v) == 1 and v[0]["field"] == "sig" and v[0]["intact"] and sf and sf["signed"]
          and len([x for x in F.form_fields(str(signed))["pages"][0] if x["type"] == "signature"]) == 1,
          f"{[(x['field'], x['intact']) for x in v]}, {metrics['sign_field_s']} с")
    # поворот страницы: новое поле на повёрнутой странице
    rot = {**ref(FIX / "form.pdf")[0], "edits": [{"type": "field", "ftype": "text", "rect": [100, 500, 300, 520], "name": "R"}]}
    rp = OUT / "form_rot.pdf"
    with pymupdf.open(FIX / "form.pdf") as d:
        d[0].set_rotation(90); d.save(OUT / "form_src_rot.pdf")
    P.assemble([{**rot, "src": str(OUT / "form_src_rot.pdf")}], str(rp))
    r = next(x for x in F.form_fields(str(rp))["pages"][0] if x["name"] == "R")["rect"]
    err = max(abs(a - b) for a, b in zip(r, [100, 500, 300, 520])) * MM
    check("формы: поле на повёрнутой странице (видимые координаты)", err < 0.05, f"{err:.3f} мм")


def test_detect(flat_truth):
    t0 = time.time()
    found = F.detect_fields(str(FIX / "flat_form.pdf"), 0)["fields"]
    metrics["detect_ms"] = round((time.time() - t0) * 1000, 1)
    hit, offs = 0, []
    for ft, r in flat_truth:
        best = max(found, key=lambda f: (pymupdf.Rect(f["rect"]) & pymupdf.Rect(r)).get_area() / max(1, (pymupdf.Rect(f["rect"]) | pymupdf.Rect(r)).get_area()), default=None)
        iou = (pymupdf.Rect(best["rect"]) & pymupdf.Rect(r)).get_area() / max(1, (pymupdf.Rect(best["rect"]) | pymupdf.Rect(r)).get_area()) if best else 0
        if best and iou > 0.35 and best["ftype"] == ft:
            hit += 1
    extra = len(found) - hit
    metrics["detect_found"] = len(found)
    metrics["detect_recall"] = f"{hit}/{len(flat_truth)}"
    check("распознавание полей: найдены все поля с верным типом", hit == len(flat_truth),
          f"{hit}/{len(flat_truth)}, лишних {extra}, {metrics['detect_ms']} мс; " + ", ".join(f"{f['ftype']}:{f['label']}" for f in found))
    check("распознавание полей: линия оформления не стала полем", extra == 0, f"лишних: {extra}")


def test_redact():
    src = FIX / "redact.pdf"
    obj = E.page_objects(str(src), 0)
    # области: номер паспорта (часть строки), e-mail, печать (часть картинки), комментарий и линия
    w = {x[4]: x for x in obj["words"]}
    passport = [w["45"][0] - 0.5, w["45"][1] - 0.5, w["123456,"][2] + 0.5, w["123456,"][3] + 0.5]
    email = [w["ivanov@example.ru,"][0] - 0.5, w["ivanov@example.ru,"][1] - 0.5, w["ivanov@example.ru,"][2] + 0.5, w["ivanov@example.ru,"][3] + 0.5]
    seal_part = [340, 190, 430, 280]
    misc = [350, 390, 500, 430]
    edits = [{"type": "redact", "rects": [passport, email], "fill": "#000000"},
             {"type": "redact", "rects": [seal_part]}, {"type": "redact", "rects": [misc]}]
    out = OUT / "redacted.pdf"
    t0 = time.time()
    r = P.assemble([{**ref(src)[0], "edits": edits}], str(out), sanitize={"metadata": True, "attachments": True, "javascript": True})
    metrics["redact_save_ms"] = round((time.time() - t0) * 1000, 1)
    rd = r.get("redaction") or {}
    check("сокрытие: проверка файла после сохранения — чисто", rd.get("ok") and rd.get("checked") == 4, json.dumps(rd, ensure_ascii=False))
    with pymupdf.open(out) as d:
        alltext = d[0].get_text("text").replace("\xa0", " ")
        raw = b"".join(d.xref_stream(x) or b"" for x in range(1, d.xref_length()) if d.xref_is_stream(x))
        meta = d.metadata
        annots = list(d[0].annots())
        drawings = d[0].get_drawings()
    check("сокрытие: скрытого текста нет в тексте страницы", "123456" not in alltext and "ivanov" not in alltext
          and "ОВД Пресненского" in alltext and "Договор № 77" in alltext, alltext.replace("\n", " | ")[:160])
    check("сокрытие: скрытого текста нет и в байтах файла", b"ivanov" not in raw and "Секретный".encode("utf-16-be") not in raw and b"Secret" not in raw)
    check("сокрытие: метаданные очищены", not meta.get("title") and not meta.get("author"), str({k: v for k, v in meta.items() if v}))
    check("сокрытие: комментарий в области удалён", not annots, f"аннотаций: {len(annots)}")
    check("сокрытие: линия в области удалена", not any(dr.get("color") == (0.0, 0.0, 1.0) for dr in drawings))
    # пиксели печати под областью стёрты, вне области — целы
    with pymupdf.open(out) as d:
        info = d[0].get_image_info(xrefs=True)[0]
        blank_in = E._image_blank_under(d, info, pymupdf.Rect(seal_part))
        blank_out = E._image_blank_under(d, info, pymupdf.Rect(440, 290, 500, 350))
    check("сокрытие: пиксели изображения под областью стёрты, остальная печать цела", blank_in and not blank_out)
    # самопроверка проверки: на исходном файле те же области должны дать «утечки»
    neg = E.verify_redactions(str(src), [{"page": 0, "areas": [passport, email, seal_part, misc]}])
    kinds = sorted({l["kind"] for l in neg["leaks"]})
    check("сокрытие: проверка ловит несокрытые данные (контроль)", not neg["ok"] and {"text", "image", "annot"} <= set(kinds), str(kinds))
    # точность: чёрная область на месте
    with pymupdf.open(out) as d:
        pix = d[0].get_pixmap(dpi=144, clip=pymupdf.Rect(email), alpha=False)
        dark = sum(1 for i in range(0, len(pix.samples), 3) if pix.samples[i] < 40) / (pix.width * pix.height)
    check("сокрытие: область залита чёрным", dark > 0.97, f"{dark:.3f}")


def test_ocr_search(scan_truth):
    scan = FIX / "scan.pdf"
    pages = ref(scan)
    for f in S._ocr_dir().glob(f"{S.file_key(str(scan))}-*"):
        f.unlink()
    S._text_cache.clear()
    r0 = S.search(pages, "нагрузку", ocr="cache")
    check("поиск: скан без OCR — страницы предложены к распознаванию", r0["count"] == 0 and r0["need_ocr"] == [0, 1, 2], str(r0["need_ocr"]))
    t0 = time.time()
    r = S.ocr_pages(pages)
    metrics["ocr_page_s"] = round((time.time() - t0) / 3, 2)
    check("OCR: распознаны страницы-сканы", r["pages"] == [0, 1, 2] and r["words"] > 30, f"слов {r['words']}, {metrics['ocr_page_s']} с/стр")
    hits = S.search(pages, "выдержал нагрузку", ocr="cache")
    check("поиск по OCR: фраза найдена на всех страницах", sorted(h["i"] for h in hits["hits"]) == [0, 1, 2] and all(h["ocr"] for h in hits["hits"]))
    ph = S.search(pages, "", presets=["phone"], ocr="cache")
    check("поиск по OCR: шаблон телефона", len(ph["hits"]) == 3, str([h["ctx"][1] for h in ph["hits"]]))
    # точность рамки на скане: слово «Сидоров» на стр. 1 (по исходному тексту)
    with pymupdf.open() as d:
        sp = d.new_page(); text(sp, (60, 180), scan_truth[0][2], 13)
        truth = next(rr for rr, t in vis_words(sp) if t == "Сидоров")
    h = S.search(pages[:1], "Сидоров", ocr="cache", whole=True)["hits"][0]["rects"][0]
    errx = max(abs(h[0] - truth.x0), abs(h[2] - truth.x1)) * MM
    erry = abs((h[1] + h[3]) / 2 - (truth.y0 + truth.y1) / 2) * MM
    metrics["ocr_hit_x_mm"], metrics["ocr_hit_y_mm"] = round(errx, 3), round(erry, 3)
    # по вертикали OCR даёт рамку чернил слова, а текстовый слой — рамку кегля: середины отличаются
    check("поиск по OCR: рамка слова на месте", errx < 0.5 and erry < 1.0, f"x {errx:.3f} мм, y {erry:.3f} мм")
    # повёрнутая страница: рамка в видимых координатах
    rh = S.search(pages[2:], "Сидоров", ocr="cache")["hits"]
    with pymupdf.open(scan) as d:
        vw, vh = d[2].rect.width, d[2].rect.height
    # на повёрнутом скане слово стоит там же, где на прямом (видимые координаты)
    err_rot = max(abs(a - b) for a, b in zip(rh[0]["rects"][0], h)) * MM if rh else 99
    metrics["ocr_rot_hit_mm"] = round(err_rot, 3)
    check("поиск по OCR: повёрнутый скан — рамка в видимых координатах", rh and vw < vh and err_rot < 0.6,
          f"{rh[0]['rects'] if rh else ''}, отличие от прямого скана {err_rot:.3f} мм")
    # текстовый слой OCR в итоговом файле
    out = OUT / "scan_ocr.pdf"
    edits_pages = [{**p, "edits": [{"type": "ocr", "src": p["src"], "index": p["index"], "lang": "rus+eng"}]} for p in pages]
    t0 = time.time()
    P.assemble(edits_pages, str(out))
    metrics["ocr_layer_save_ms"] = round((time.time() - t0) * 1000, 1)
    with pymupdf.open(out) as d:
        t = [pg.get_text("text").replace("\xa0", " ") for pg in d]
        found = [any("Протокол испытаний" in x for x in [tt]) for tt in t]
        ws = vis_words(d[0])
        sid = next((rr for rr, w in ws if w == "Сидоров"), None)
    errw = max(abs(sid.x0 - truth.x0), abs(sid.x1 - truth.x1)) * MM if sid else 99
    metrics["ocr_layer_x_mm"] = round(errw, 3)
    check("OCR: невидимый текстовый слой ищется в сохранённом PDF (вкл. повёрнутую стр.)", all(found), str(found))
    check("OCR: слово слоя на месте слова скана", errw < 0.5, f"{errw:.3f} мм; {metrics['ocr_layer_save_ms']} мс")
    size_in, size_out = scan.stat().st_size, out.stat().st_size
    metrics["ocr_layer_size_kb"] = round((size_out - size_in) / 1024, 1)
    check("OCR: слой почти не увеличивает файл (шрифт урезан)", size_out - size_in < 120 * 1024, f"+{metrics['ocr_layer_size_kb']} КБ")
    # дефисы и пробелы слоя читаются как обычные (не мягкий перенос / неразрывный пробел)
    with pymupdf.open(out) as d:
        raw = d[0].get_text("text")
    check("OCR: дефис в тексте слоя — обычный", "345-67" in raw and "\xad" not in raw, repr(raw[-40:]))


def test_search_big():
    big = PAGES / "pages_1000.pdf"
    pages = ref(big)
    S._text_cache.clear()
    t0 = time.time()
    r = S.search(pages, "Раздел 7", ocr="no")
    metrics["search_1000_first_s"] = round(time.time() - t0, 2)
    t0 = time.time()
    r2 = S.search(pages, "деталь 3", ocr="no")
    metrics["search_1000_again_s"] = round(time.time() - t0, 2)
    check("поиск: 1000 страниц", r["count"] >= 1 and r2["count"] >= 900, f"{r['count']} / {r2['count']} попаданий; первый {metrics['search_1000_first_s']} с, повторный {metrics['search_1000_again_s']} с")
    rx = S.search(pages[:50], r"Стр\.\s*\d+/1000", regex=True, ocr="no")
    check("поиск: регулярное выражение", rx["count"] == 50, f"{rx['count']}")
    cs = S.search(pages[:5], "стр.", case=True, ocr="no")
    check("поиск: с учётом регистра", cs["count"] == 0, f"{cs['count']}")
    # рамка попадания совпадает с рамкой знаков
    obj = E.page_objects(str(big), 0)
    word = next(w for w in obj["words"] if w[4] == "деталь")
    h = S.search(pages[:1], "деталь", whole=True, ocr="no")["hits"][0]["rects"][0]
    err = max(abs(a - b) for a, b in zip(h, word[:4])) * MM
    metrics["search_hit_mm"] = round(err, 3)
    check("поиск: рамка попадания на месте слова", err < 0.05, f"{err:.3f} мм")
    part = S.search(pages[:1], "тал", ocr="no")["hits"][0]["rects"][0]
    check("поиск: часть слова — рамка только этих знаков", part[0] > word[0] + 1 and part[2] < word[2] - 1, f"{part} в {word[:4]}")


def test_replace():
    src = PAGES / "pages_100.pdf"
    pages = ref(src, 20)
    pages[0]["edits"] = [{"id": "x", "type": "textedit", "span": next(i for i, s in enumerate(E.page_objects(str(src), 0)["spans"]) if s["text"] == "Позиция 2: деталь 2"),
                          "rect": [0, 0, 1, 1], "origin": [0, 0], "text": "Позиция 2: деталь 2 (уточн.)", "orig": "Позиция 2: деталь 2",
                          "font": "Arial", "size": 9, "color": "#000000"}]
    t0 = time.time()
    plan = S.replace_plan(pages, "деталь", "узел", whole=True)
    metrics["replace_plan_20_ms"] = round((time.time() - t0) * 1000, 1)
    p0 = next(p for p in plan["pages"] if p["i"] == 0)
    kept = next(e for e in p0["edits"] if e["id"] == "x")
    check("замена: план по 20 страницам", len(plan["pages"]) == 20 and plan["count"] > 20, f"{plan['count']} замен, {metrics['replace_plan_20_ms']} мс")
    check("замена: уже изменённая строка правится в своём тексте", kept["text"] == "Позиция 2: узел 2 (уточн.)", kept["text"])
    for p in plan["pages"]:
        pages[p["i"]]["edits"] = p["edits"]
    # правка «x» сделана вручную с неверной рамкой — для сборки берём настоящую
    sp = E.page_objects(str(src), 0)["spans"][kept["span"]]
    p0["edits"] = [{**e, "rect": sp["bbox"], "origin": sp["origin"]} if e["id"] == "x" else e for e in p0["edits"]]
    pages[0]["edits"] = p0["edits"]
    out = OUT / "replaced.pdf"
    P.assemble(pages, str(out))
    with pymupdf.open(out) as d:
        t = " ".join(d[i].get_text("text").replace("\xa0", " ") for i in range(20))
    check("замена: в файле нет старого слова, есть новое", " деталь " not in t and "узел 2" in t and "узел 2 (уточн.)" in t)


def test_compare():
    t0 = time.time()
    r = C.compare(str(FIX / "v1.pdf"), str(FIX / "v2.pdf"))
    metrics["compare_6_ms"] = round((time.time() - t0) * 1000, 1)
    st = [(p["a"], p["b"], p["status"]) for p in r["pairs"]]
    exp = [(0, 0, "same"), (1, 1, "changed"), (2, 2, "changed"), (3, None, "removed"), (4, 3, "same"), (None, 4, "added"), (5, 5, "same")]
    check("сравнение: страницы сопоставлены (удалённая и вставленная не сдвигают остальные)", st == exp, str(st))
    p1 = r["pairs"][1]
    ch = [c for c in p1["changes"] if c["kind"] == "change"]
    check("сравнение: изменение текста найдено", len(ch) == 1 and ch[0]["old"] == "110" and ch[0]["new"] == "125", str(ch))
    with pymupdf.open(FIX / "v2.pdf") as d:
        truth = next(rr for rr, w in vis_words(d[1]) if w == "125")
    err = max(abs(a - b) for a, b in zip(ch[0]["b"][0], truth)) * MM if ch else 99
    metrics["compare_text_mm"] = round(err, 3)
    check("сравнение: рамка изменения на месте", err < 0.05, f"{err:.3f} мм")
    vis = r["pairs"][2]["vis_b"]
    cover = pymupdf.Rect(360, 300, 540, 420)
    ok = vis and all(cover.intersects(pymupdf.Rect(v)) for v in vis) and not r["pairs"][2]["ins"]
    union = pymupdf.Rect(vis[0]) if vis else None
    for v in vis[1:]:
        union |= pymupdf.Rect(v)
    err = max(abs(a - b) for a, b in zip(union, cover)) * MM if union else 99
    metrics["compare_visual_mm"] = round(err, 2)
    check("сравнение: сдвинутая печать — отличие по изображению", ok, f"{len(vis)} участков, граница ±{err:.1f} мм (сетка {C.CELL} пт)")
    check("сравнение: итог", r["summary"]["changed"] == 2 and r["summary"]["added"] == 1 and r["summary"]["removed"] == 1, str(r["summary"]))
    rep = C.compare_report(r, str(OUT / "compare_report.pdf"), "v1", "v2")
    check("сравнение: отчёт PDF", rep["pages"] == 5, f"{rep['pages']} стр.")
    # 100 страниц против самих себя с одной правкой
    a = PAGES / "pages_100.pdf"
    b = OUT / "pages_100_b.pdf"
    obj = E.page_objects(str(a), 50)
    sp = next(s for s in obj["spans"] if s["text"].startswith("Позиция 3"))
    P.assemble([*ref(a)[:50], {**ref(a)[50], "edits": [{"type": "textedit", "rect": sp["bbox"], "origin": sp["origin"], "text": "Позиция 3: деталь 300",
                                                        "orig": sp["text"], "font": "Arial", "size": sp["size"], "color": "#000000"}]}, *ref(a)[51:]], str(b))
    t0 = time.time()
    r = C.compare(str(a), str(b))
    metrics["compare_100_s"] = round(time.time() - t0, 2)
    changed = [p["a"] for p in r["pairs"] if p["status"] != "same"]
    check("сравнение: 100 страниц, одна правка", changed == [50], f"{changed}, {metrics['compare_100_s']} с")


def test_marks():
    src = PAGES / "pages_100.pdf"
    pages = ref(src, 10)
    pages[3]["rotate"] = 90
    marks = {"footer": {"center": "Стр. {n} из {N}", "right": "{bates}"}, "header": {"left": "{file}"},
             "watermark": {"text": "ЧЕРНОВИК", "opacity": 0.2, "angle": 45}, "margin": 10, "size": 9,
             "bates": {"prefix": "ДЕЛО-", "digits": 6, "start": 101}}
    out = OUT / "marked.pdf"
    t0 = time.time()
    r = P.assemble(pages, str(out), marks=marks, title="Договор")
    metrics["marks_10_ms"] = round((time.time() - t0) * 1000, 1)
    bad, offs = [], []
    with pymupdf.open(out) as d:
        for k, pg in enumerate(d):
            ws = vis_words(pg)
            t = " ".join(w for _, w in ws)
            if f"Стр. {k + 1} из 10" not in t or f"ДЕЛО-{101 + k:06d}" not in t or "ЧЕРНОВИК" not in t or "Договор" not in t:
                bad.append(k)
            bates = next(rr for rr, w in ws if w.startswith("ДЕЛО-"))
            W, H = pg.rect.width, pg.rect.height
            offs.append(max(abs(bates.x1 - (W - 10 / MM)), abs(bates.y1 - (H - 10 / MM)) - 2.5))
    metrics["marks_pos_mm"] = round(max(offs) * MM, 2)
    check("оформление: номера, Bates, водяной знак, колонтитул на всех страницах (в т.ч. повёрнутой)", not bad and r["marked"] == 10, f"плохие: {bad}, {metrics['marks_10_ms']} мс")
    check("оформление: Bates у правого нижнего поля (10 мм)", max(offs) * MM < 1.0, f"отклонение ≤ {metrics['marks_pos_mm']} мм")
    pv = P.preview_marks(pages[0], marks, number=4, total=10, title="Договор")
    check("оформление: предпросмотр страницы", pv["png"].startswith("data:image/png;base64,") and pv["w"] == 600)


def test_optimize_batch():
    # сжатие: PDF с крупной фотографией
    d = pymupdf.open(); p = d.new_page()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 2400, 3200), False)
    import random
    random.seed(1)
    pix.set_rect(pix.irect, (200, 210, 220))
    for _ in range(400):
        x, y = random.randrange(0, 2300), random.randrange(0, 3100)
        pix.set_rect(pymupdf.IRect(x, y, x + 100, y + 100), (random.randrange(256), random.randrange(256), random.randrange(256)))
    p.insert_image(p.rect, pixmap=pix)
    big = FIX / "photo.pdf"
    d.save(big); d.close()
    t0 = time.time()
    o = B.optimize(str(big), str(OUT / "photo_small.pdf"), dpi=150, quality=70)
    metrics["optimize_ratio"] = round(o["after"] / o["before"], 3)
    check("сжатие: файл с фотографией уменьшен", o["after"] < o["before"] * 0.6, f"{o['before'] // 1024} → {o['after'] // 1024} КБ за {time.time() - t0:.2f} с")

    # пакетная обработка: папка с PDF, сканом, картинкой и битым файлом
    inp = OUT / "batch_in"
    if inp.exists():
        shutil.rmtree(inp)
    inp.mkdir()
    shutil.copy(PAGES / "pages_100.pdf", inp / "a_сто.pdf")
    shutil.copy(FIX / "scan.pdf", inp / "b_скан.pdf")
    shutil.copy(PAGES / "seal.png", inp / "c_печать.png")
    (inp / "d_битый.pdf").write_bytes(b"%PDF-1.7\n1 0 obj garbage")
    outd = OUT / "batch_out"
    if outd.exists():
        shutil.rmtree(outd)
    actions = [{"op": "rotate", "angle": 90, "which": "landscape"}, {"op": "ocr"},
               {"op": "redact", "presets": ["phone"]},
               {"op": "marks", "marks": {"footer": {"right": "{bates}"}, "bates": {"prefix": "А", "digits": 5, "start": 1}, "margin": 8}},
               {"op": "optimize", "dpi": 150, "quality": 75}]
    t0 = time.time()
    r = B.batch(actions, str(outd), folder=str(inp), suffix="_обр")
    metrics["batch_4_files_s"] = round(time.time() - t0, 2)
    st = {Path(i["src"]).name: (i["ok"], i["error"][:60]) for i in r["items"]}
    check("пакет: 3 файла готовы, битый — ошибка в отчёте, обработка не прервалась",
          r["ok"] == 3 and r["failed"] == 1 and not st["d_битый.pdf"][0], f"{st}; {metrics['batch_4_files_s']} с")
    rows = list(csv.reader(open(r["report"], encoding="utf-8-sig"), delimiter=";"))
    check("пакет: отчёт CSV для Excel", len(rows) == 5 and rows[0][0] == "Файл", Path(r["report"]).name)
    # Bates продолжается из файла в файл: 100 + 3 + 1 страниц
    last = []
    for name, n in (("a_сто_обр.pdf", 100), ("b_скан_обр.pdf", 3), ("c_печать_обр.pdf", 1)):
        with pymupdf.open(outd / name) as d:
            last.append(re.findall(r"А\d{5}", d[-1].get_text("text"))[-1:])
    check("пакет: Bates сквозной по файлам", last == [["А00100"], ["А00103"], ["А00104"]], str(last))
    with pymupdf.open(outd / "b_скан_обр.pdf") as d:
        t = d[0].get_text("text").replace("\xa0", " ")
        has_phone = re.search(r"345-67", t)
        ocr_ok = "Протокол" in t
    check("пакет: скан распознан, телефон скрыт", ocr_ok and not has_phone, t[:80].replace("\n", " | "))


def test_cancel():
    """Отмена длительной операции через протокол ядра."""
    py = ROOT / ".venv" / "Scripts" / "python.exe"
    proc = subprocess.Popen([str(py), "-m", "docconv.core"], cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
    try:
        proc.stdout.readline()                                      # ready
        pages = ref(PAGES / "pages_1000.pdf")
        proc.stdin.write(json.dumps({"id": 1, "method": "search", "params": {"pages": pages, "query": "нет такого слова", "ocr": "run"}}) + "\n")
        proc.stdin.flush()
        time.sleep(0.4)
        t0 = time.time()
        proc.stdin.write(json.dumps({"id": 2, "method": "cancel"}) + "\n"); proc.stdin.flush()
        got = {}
        while 1 not in got:
            line = proc.stdout.readline()
            msg = json.loads(line)
            if "id" in msg and "event" not in msg:
                got[msg["id"]] = msg
        dt_ = time.time() - t0
        metrics["cancel_ms"] = round(dt_ * 1000)
        e = got[1].get("error") or {}
        check("отмена: длительный поиск прерван", e.get("kind") == "Cancelled" and got.get(2, {}).get("result", {}).get("ok", True),
              f"{e.get('kind')} за {metrics['cancel_ms']} мс")
    finally:
        proc.stdin.write('{"method":"shutdown"}\n'); proc.stdin.flush()
        proc.wait(10)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    flat_truth, scan_truth = make_fixtures()
    for fn, args in ((test_forms, ()), (test_detect, (flat_truth,)), (test_redact, ()), (test_ocr_search, (scan_truth,)),
                     (test_search_big, ()), (test_replace, ()), (test_compare, ()), (test_marks, ()),
                     (test_optimize_batch, ()), (test_cancel, ())):
        try:
            fn(*args)
        except Exception as e:                                  # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(f"{fn.__name__}: исключение", False, f"{type(e).__name__}: {e}")
    ok = sum(1 for r in results if r[1])
    print(f"\nИтого: {ok}/{len(results)}")
    (ROOT / "out" / "core").mkdir(parents=True, exist_ok=True)
    (ROOT / "out" / "core" / "stage3_metrics.json").write_text(json.dumps(
        {"checks": [{"name": n, "ok": o, "detail": d} for n, o, d in results], "metrics": metrics}, ensure_ascii=False, indent=1), "utf-8")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
