"""Проверки ядра этапа 4: слои, изображения документа, масштаб чертежа, измерения, штампы, выноски,
ветки комментариев, очистка сканов, автосохранение, текст страницы для озвучивания.

Запуск: .venv\\Scripts\\python.exe tests\\test_core_stage4.py  → out\\core\\stage4_metrics.json
"""
from __future__ import annotations

import json
import math
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from docconv.core import extra as X  # noqa: E402
from docconv.core import pages as P  # noqa: E402
from docconv.core import search as S  # noqa: E402

PAGES = ROOT / "tests" / "pages"
OUT = ROOT / "out" / "core" / "stage4"
FIX = OUT / "fixtures"
MM = 25.4 / 72
ARIAL = r"C:\Windows\Fonts\arial.ttf"
results, metrics = [], {}


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))


def text(page, xy, s, size=11, oc=0):
    page.insert_text(xy, s, fontsize=size, fontname="A", fontfile=ARIAL, oc=oc)


def make_fixtures():
    if FIX.exists():
        shutil.rmtree(FIX)
    FIX.mkdir(parents=True)
    # чертёж со слоями и штампом
    d = pymupdf.open(); p = d.new_page(width=842, height=595)
    axes = d.add_ocg("Оси", on=True)
    dims = d.add_ocg("Размеры", on=True)
    p.draw_line((100, 300), (700, 300), color=(1, 0, 0), width=1, oc=axes)
    p.draw_line((100, 200), (500, 200), color=(0, 0, 1), width=1, oc=dims)
    text(p, (280, 190), "4000", 12, oc=dims)
    p.draw_rect(pymupdf.Rect(600, 480, 830, 585), width=0.8)
    text(p, (610, 500), "Лист 1   Начато 12:30")
    text(p, (610, 530), "Масштаб 1:100")
    d.save(FIX / "drawing.pdf"); d.close()
    # скан с перекосом, пятнами и тёмной полосой сканера
    src = pymupdf.open(); sp = src.new_page()
    for i, s in enumerate(["АКТ ПРИЁМКИ РАБОТ № 7", "Работы выполнены в полном объёме", "Претензий к качеству нет"]):
        text(sp, (70, 140 + i * 34), s, 16)
    pix = sp.get_pixmap(dpi=150)
    from PIL import Image
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).rotate(-2.0, fillcolor=(255, 255, 255))
    a = np.asarray(im).copy()
    rng = np.random.default_rng(3)
    for _ in range(400):
        y, x = rng.integers(200, a.shape[0] - 50), rng.integers(50, a.shape[1] - 50)
        a[y, x] = 0                                          # пылинки ~0,17 мм
    a[:, :40] = 20                                              # чёрная полоса слева
    scan = pymupdf.open(); np_ = scan.new_page(width=sp.rect.width, height=sp.rect.height)
    import io
    buf = io.BytesIO(); Image.fromarray(a).save(buf, "PNG")
    np_.insert_image(np_.rect, stream=buf.getvalue())
    scan.save(FIX / "dirty_scan.pdf"); scan.close(); src.close()


def test_layers():
    lay = X.layers(str(FIX / "drawing.pdf"))["layers"]
    check("слои: читаются из файла", sorted(l["name"] for l in lay) == ["Оси", "Размеры"] and all(l["on"] for l in lay), str(lay))
    out = OUT / "drawing_layers.pdf"
    P.assemble([{"kind": "pdf", "src": str(FIX / "drawing.pdf"), "index": 0}], str(out), layers={"Размеры": {"on": False, "locked": True}})
    lay2 = {l["name"]: l for l in X.layers(str(out))["layers"]}
    check("слои: видимость и блокировка сохраняются", not lay2["Размеры"]["on"] and lay2["Размеры"]["locked"] and lay2["Оси"]["on"], str(lay2))
    with pymupdf.open(out) as d:
        pix = d[0].get_pixmap(dpi=72, clip=pymupdf.Rect(150, 195, 450, 205))
        s = pix.samples
        blue = sum(1 for i in range(0, len(s), 3) if s[i + 2] - s[i] > 80)          # линия сглажена — по преобладанию цвета
        pix2 = d[0].get_pixmap(dpi=72, clip=pymupdf.Rect(150, 295, 650, 305))
        s2 = pix2.samples
        red = sum(1 for i in range(0, len(s2), 3) if s2[i] - s2[i + 2] > 80)
    check("слои: скрытый слой не отрисовывается, видимый — да", blue == 0 and red > 50, f"синих {blue}, красных {red}")


def test_scale_measure():
    r = X.detect_scale(str(FIX / "drawing.pdf"), 0)
    check("масштаб по штампу: 1:100 (время 12:30 не принято за масштаб)", r["scale"] == 100 and r["confident"], str(r))
    lbl = X.measure_label("distance", [[100, 200], [500, 200]], 100)
    # 400 пт = 141,111 мм листа × 100 = 14 111 мм = 14,111 м
    check("измерение длины по масштабу", lbl == "14,111 м", lbl)
    sq = X.measure_label("area", [[0, 0], [72, 0], [72, 72], [0, 72]], 1)
    check("площадь и периметр", sq == "S = 6,45 см²; P = 101,6 мм", sq)
    big = X.measure_label("area", [[0, 0], [720, 0], [720, 720], [0, 720]], 100)
    # 720 пт = 254 мм листа × 100 = 25,4 м; площадь 645,16 м²
    check("площадь в м² по масштабу", big == "S = 645,160 м²; P = 101,600 м", big)


def test_annots():
    src = PAGES / "pages_100.pdf"
    for rot in (0, 90):
        page = {"kind": "pdf", "src": str(src), "index": 0, "rotate": 0}
        if rot:
            with pymupdf.open(src) as d:
                d.select([0]); d[0].set_rotation(90); d.save(OUT / "rot_src.pdf")
            page["src"] = str(OUT / "rot_src.pdf")
        edits = [
            {"id": "s", "type": "stamp", "rect": [300, 60, 460, 116], "text": "СОГЛАСОВАНО", "date": "25.11.2026", "author": "Иванов"},
            {"id": "c", "type": "callout", "rect": [330, 300, 480, 340], "point": [250, 260], "text": "Проверить размер\nØ20", "color": "#e5372b"},
            {"id": "m", "type": "measure", "kind": "distance", "points": [[60, 400], [260, 400]], "scale": 1},
            {"id": "a", "type": "measure", "kind": "area", "points": [[300, 400], [372, 400], [372, 472], [300, 472]], "scale": 1},
            {"id": "n", "type": "note", "rect": [500, 150, 520, 170], "text": "Уточнить материал", "author": "Петров",
             "replies": [{"author": "Иванов", "text": "Сталь 20", "date": "2026-11-25T10:00:00+03:00"},
                         {"author": "Петров", "text": "Принято", "date": "2026-11-25T11:00:00+03:00"}]}]
        out = OUT / f"annots_{rot}.pdf"
        t0 = time.time()
        P.assemble([{**page, "edits": edits}], str(out))
        metrics[f"annots_save_ms_{rot}"] = round((time.time() - t0) * 1000, 1)
        with pymupdf.open(out) as d:
            pg = d[0]
            m = pg.rotation_matrix
            an = [(a.type[1], (a.rect * m).normalize() if pg.rotation else a.rect, a.info) for a in pg.annots()]
        types = sorted(t for t, _, _ in an)
        st = next(r for t, r, _ in an if t == "Stamp")
        err = max(abs(a - b) for a, b in zip(st, [300, 60, 460, 116])) * MM
        check(f"штамп, выноска, измерения, заметка с ответами (поворот {rot}°)",
              types.count("Stamp") == 1 and types.count("FreeText") == 3 and types.count("Line") == 1 and types.count("Polygon") == 1 and types.count("Text") == 3,
              f"{types}; штамп ±{err:.3f} мм")
        check(f"штамп на месте (поворот {rot}°)", err < 0.05, f"{err:.3f} мм")
        labels = [i.get("content") for t, _, i in an if t == "FreeText"]
        check(f"подписи измерений (поворот {rot}°)", "70,6 мм" in labels and "S = 6,45 см²; P = 101,6 мм" in labels, str(labels))
        cm = X.comments(str(out))["comments"]
        check(f"ветка комментариев (/IRT) (поворот {rot}°)", len(cm) == 1 and cm[0]["author"] == "Петров" and [r["text"] for r in cm[0]["replies"]] == ["Сталь 20", "Принято"], str(cm))
    pv = X.stamp_preview("ОТКЛОНЕНО")
    check("предпросмотр штампа", pv["png"].startswith("data:image/png"))


def test_images():
    red = ROOT / "out" / "core" / "stage3" / "fixtures" / "redact.pdf"
    with pymupdf.open(red) as d:
        info = d[0].get_image_info(xrefs=True)[0]
    im = X.image_data(str(red), 0, info["xref"])
    check("изображение документа для правки (PNG)", im["data"].startswith("data:image/png") and im["w"] > 50)
    # повёрнутая (заменённая) картинка на прежнем месте
    import base64
    from PIL import Image
    import io
    raw = base64.b64decode(im["data"].split(",", 1)[1])
    rot = Image.open(io.BytesIO(raw)).rotate(90, expand=True)
    buf = io.BytesIO(); rot.save(buf, "PNG")
    data = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    bb = [round(v, 2) for v in info["bbox"]]
    out = OUT / "img_rot.pdf"
    P.assemble([{"kind": "pdf", "src": str(red), "index": 0, "edits": [{"type": "imgedit", "xref": info["xref"], "from": bb, "rect": bb, "data": data}]}], str(out))
    with pymupdf.open(out) as d:
        imgs = d[0].get_image_info(xrefs=True)
        x = imgs[0]["xref"]
        w, h = imgs[0]["width"], imgs[0]["height"]
    check("правка изображения документа: поворот на месте", len(imgs) == 1 and (w, h) == (rot.width, rot.height), f"{w}×{h}")


def test_clean():
    pages = [{"kind": "pdf", "src": str(FIX / "dirty_scan.pdf"), "index": 0}]
    out = OUT / "clean.pdf"
    t0 = time.time()
    r = X.clean_scan(pages, str(out))
    metrics["clean_page_s"] = round(time.time() - t0, 2)
    p = r["pages"][0]
    check("очистка скана: перекос найден и исправлен", abs(abs(p["skew"]) - 2.0) < 0.4, f"{p['skew']}°, {metrics['clean_page_s']} с")
    check("очистка скана: пятна удалены", p["specks"] > 300, f"{p['specks']} точек")
    with pymupdf.open(out) as d:
        pix = d[0].get_pixmap(dpi=72)
        a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)
        left_dark = (a[:, :8].mean() < 128)
    check("очистка скана: тёмная полоса и поля обрезаны", p["crop"] and not left_dark and r["sizes"][0][0] < 595, f"{r['sizes'][0]}")
    S._text_cache.clear()
    hits = S.search([{"kind": "pdf", "src": str(out), "index": 0}], "Претензий к качеству", ocr="run")
    check("очистка скана: распознаётся после очистки", hits["count"] == 1, f"{hits['count']}")


def test_misc():
    k = f"test-{int(time.time())}"
    X.autosave_write(k, {"title": "Док", "pages": [{"kind": "pdf", "src": str(PAGES / "pages_1.pdf"), "index": 0, "edits": [{"type": "rect"}]}]})
    lst = [i for i in X.autosave_list()["items"] if i["key"] == k]
    rd = X.autosave_read(k)
    X.autosave_remove(k)
    check("автосохранение: запись, список, чтение, удаление", lst and lst[0]["pages"] == 1 and not lst[0]["missing"] and rd["title"] == "Док"
          and not [i for i in X.autosave_list()["items"] if i["key"] == k])
    # диктовка: русская фраза голосом Windows (Irina) → Vosk
    from docconv.core import speech as SP
    st = SP.dictation_status()
    if st["available"]:
        import base64, subprocess, wave
        wav = OUT / "dict.wav"
        ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              "$s.SelectVoice('Microsoft Irina Desktop'); $f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, "
              "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono); "
              f"$s.SetOutputToWaveFile('{wav}', $f); $s.Speak('Прошу согласовать договор поставки до пятницы.'); $s.Dispose()")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, capture_output=True)
        t0 = time.time()
        SP.dictation_start(16000)
        w, parts = wave.open(str(wav)), []
        while (b := w.readframes(4800)):
            r = SP.dictation_feed(base64.b64encode(b).decode())
            parts.append(r["text"])
        parts.append(SP.dictation_stop()["text"])
        txt = " ".join(p for p in parts if p)
        metrics["dictation_s"] = round(time.time() - t0, 2)
        check("диктовка: русская речь распознаётся офлайн", txt == "прошу согласовать договор поставки до пятницы", f"«{txt}», {metrics['dictation_s']} с")
    else:
        check("диктовка: движок не установлен — сообщение о причине", bool(st.get("reason")), st.get("reason", ""))
    t = X.page_plain(str(PAGES / "pages_100.pdf"), 0)["text"]
    check("текст страницы для озвучивания", "Позиция 1: деталь 1" in t, t[:60].replace("\n", " | "))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    make_fixtures()
    for fn in (test_layers, test_scale_measure, test_annots, test_images, test_clean, test_misc):
        try:
            fn()
        except Exception as e:                                 # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(f"{fn.__name__}: исключение", False, f"{type(e).__name__}: {e}")
    ok = sum(1 for r in results if r[1])
    print(f"\nИтого: {ok}/{len(results)}")
    (ROOT / "out" / "core" / "stage4_metrics.json").write_text(json.dumps(
        {"checks": [{"name": n, "ok": o, "detail": d} for n, o, d in results], "metrics": metrics}, ensure_ascii=False, indent=1), "utf-8")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
