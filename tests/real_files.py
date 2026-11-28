"""Полная проверка на реальных файлах пользователя (папка «Загрузки»): открытие, отрисовка страниц,
правки, сохранение PDF, экспорт в Word / Excel / DWG / DXF и повторное открытие результата.
Тем же путём, что и программа (методы ядра). Файлы не меняются — работа в копиях out/user/real.

Запуск: .venv\\Scripts\\python.exe tests\\real_files.py [файлы…]
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
import traceback
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from docconv.core import pages as P  # noqa: E402
from docconv.core.batch import export_file, office_check  # noqa: E402

DL = Path(os.environ.get("USERPROFILE", "")) / "Downloads"
FILES = ["Расчет антик. защиты.xls", "08_Л-41-25-23-ИОС4.5_ТЧ_Прил Д_ ХОВС_А3 .xls", "Л-41_25-19-ИОС4.18_стр75.docx",
         "1.dwg", "11.dwg", "SP-50.13330.2024-Svod-Pravil.-Teplovaya-zashhita-zdanij (1).pdf", "Л-41_25-19-ИОС4.18.pdf"]
OUT = ROOT / "out" / "user" / "real"
MAX_EXPORT_PAGES = 30                       # большие документы: экспорт первых страниц (быстрее), открытие — целиком
rows = []


def step(file, name, fn):
    t0 = time.time()
    try:
        r = fn()
        rows.append({"file": file, "step": name, "ok": True, "s": round(time.time() - t0, 1), "info": r})
        print(f"  OK   {name:<34} {round(time.time() - t0, 1):>6} с  {str(r)[:150]}")
        return r
    except Exception as e:                                   # noqa: BLE001
        tb = traceback.format_exc().strip().splitlines()
        rows.append({"file": file, "step": name, "ok": False, "s": round(time.time() - t0, 1), "error": f"{type(e).__name__}: {e}", "tb": tb[-6:]})
        print(f"  FAIL {name:<34} {round(time.time() - t0, 1):>6} с  {type(e).__name__}: {str(e)[:300]}")
        return None


def blank_share(pdf: str, i: int) -> float:
    """Доля почти белых точек страницы (1.0 — пустая страница)."""
    with pymupdf.open(pdf) as d:
        pix = d[i].get_pixmap(dpi=30, colorspace=pymupdf.csGRAY)
        s = pix.samples
        return round(sum(1 for v in s if v > 245) / len(s), 3)


def run(name: str):
    src = DL / name
    print(f"\n=== {name}  ({src.stat().st_size // 1024} КБ)")
    work = OUT / Path(name).stem.strip()
    work.mkdir(parents=True, exist_ok=True)
    local = work / name.strip()
    shutil.copy2(src, local)
    imp = step(name, "открытие (import)", lambda: (lambda r: {"pages": r["pages"], "converted": r["converted"],
              "sizes_mm": sorted({(round(w * 25.4 / 72), round(h * 25.4 / 72)) for w, h in r["sizes"]}), "toc": len(r["toc"])})(P.import_file(str(local))))
    if not imp:
        return
    r = P.import_file(str(local))
    pdf = r["path"]
    n = r["pages"]
    step(name, "страницы не пустые", lambda: (lambda b: (b if max(b) < 0.999 else (_ for _ in ()).throw(RuntimeError(f"пустые страницы: {b}"))))(
        [blank_share(pdf, i) for i in range(min(n, 8))]))
    k = min(n, MAX_EXPORT_PAGES)
    refs = [{"kind": "pdf", "src": pdf, "index": i, "w": r["sizes"][i][0], "h": r["sizes"][i][1]} for i in range(k)]
    # правки на первой странице: текст, прямоугольник, замазка, заметка, штамп
    w0, h0 = r["sizes"][0]
    refs[0] = {**refs[0], "edits": [
        {"id": "t1", "type": "text", "rect": [40, 40, 300, 60], "text": "Проверка правки — DocConv", "font": "Arial", "size": 12, "color": "#c00000"},
        {"id": "r1", "type": "rect", "rect": [40, 70, 160, 120], "stroke": "#0000ff", "width": 1.5, "fill": None},
        {"id": "w1", "type": "whiteout", "rect": [w0 - 120, 40, w0 - 40, 60], "fill": "#ffffff"},
        {"id": "n1", "type": "note", "rect": [w0 - 60, 80, w0 - 40, 100], "text": "заметка", "color": "#ffd400"},
        {"id": "s1", "type": "stamp", "rect": [w0 - 200, h0 - 120, w0 - 40, h0 - 64], "text": "КОПИЯ", "color": "#7b3fe4", "date": "28.11.2026"}]}
    saved = str(work / "saved.pdf")
    step(name, f"сохранение PDF с правками ({k} стр.)", lambda: (lambda res: {"pages": pymupdf.open(saved).page_count,
         "text_ok": "Проверка правки" in pymupdf.open(saved)[0].get_text()})(P.assemble(refs, saved)))
    for fmt in ("docx", "xlsx", "dwg", "dxf"):
        out = str(work / f"export.{fmt}")

        def ex(fmt=fmt, out=out):
            asm = str(work / f"asm_{fmt}.pdf")
            P.assemble(refs, asm, output=True)
            res = export_file(asm, out, fmt)
            info = {"size_kb": os.path.getsize(out) // 1024, "check": res.get("check")}
            if fmt in ("docx", "xlsx"):
                info["warnings"] = len([i for i in res.get("issues", []) if i.get("level") != "info"])
            else:
                back = P.import_file(out)
                info["reopen_pages"] = back["pages"]
            return info
        step(name, f"экспорт {fmt.upper()} ({k} стр.)", ex)
    step(name, "картинки страниц (PNG)", lambda: len(P.export_images(refs[:2], str(work / "img"), dpi=100)["files"]))
    step(name, "печать (подготовка)", lambda: len(P.print_pages(refs[:3], dpi=100)["pages"]))


def main():
    names = sys.argv[1:] or FILES
    OUT.mkdir(parents=True, exist_ok=True)
    for nm in names:
        run(nm)
    bad = [r for r in rows if not r["ok"]]
    print(f"\nИтого: {len(rows) - len(bad)}/{len(rows)} шагов без ошибок")
    for b in bad:
        print(f"  FAIL {b['file']}: {b['step']}: {b['error'][:300]}")
        for line in b["tb"]:
            print("       " + line[:200])
    (OUT / "report.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1, default=str), "utf-8")


if __name__ == "__main__":
    main()
