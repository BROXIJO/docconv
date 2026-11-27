"""Пакетная обработка: одни и те же действия для набора файлов или папки, с отчётом.

Действия (по порядку):
  {"op": "rotate", "angle": 90, "which": "all|odd|even|portrait|landscape"}
  {"op": "ocr", "lang": "rus+eng"}                      — текстовый слой для сканов
  {"op": "redact", "query": "...", "regex": false, "presets": ["email", "phone"]}
  {"op": "marks", "marks": {...}}                        — водяной знак, колонтитулы, номера, Bates
  {"op": "optimize", "dpi": 150, "quality": 75}          — сжатие
  {"op": "convert", "format": "pdf|docx|xlsx"}           — формат результата (по умолчанию PDF)

Bates-нумерация продолжается из файла в файл. Ошибка в одном файле не останавливает остальные.
Отчёт — CSV (разделитель «;», кодировка UTF-8 с BOM — открывается в Excel) рядом с результатами.
"""
from __future__ import annotations

import csv
import datetime as dt
import os
import shutil
import tempfile
import time
import traceback
from pathlib import Path
from typing import Callable, Optional

import pymupdf
from .i18n import t as L

from .pages import IMAGE_EXT, OFFICE_EXT, assemble, import_file

Progress = Optional[Callable[[int, int, str], None]]
SUPPORTED = {".pdf"} | IMAGE_EXT | OFFICE_EXT


def list_inputs(folder: str, recursive: bool = False, exts: Optional[list] = None) -> list[str]:
    allowed = {e.lower() if e.startswith(".") else "." + e.lower() for e in exts} if exts else SUPPORTED
    p = Path(folder)
    it = p.rglob("*") if recursive else p.glob("*")
    return sorted(str(f) for f in it if f.is_file() and f.suffix.lower() in allowed and not f.name.startswith("~$"))


def optimize(path: str, out: str, dpi: int = 150, quality: int = 75, linearize: bool = False) -> dict:
    """Сжатие: изображения выше dpi пересжимаются, шрифты урезаются до использованных знаков,
    повторяющиеся объекты объединяются."""
    before = os.path.getsize(path)
    doc = pymupdf.open(path)
    try:
        if dpi:
            doc.rewrite_images(dpi_threshold=int(dpi * 1.15), dpi_target=int(dpi), quality=int(quality),
                               lossy=True, lossless=True, bitonal=False, color=True, gray=True)
        try:
            doc.subset_fonts()
        except Exception:                                      # у редких шрифтов урезка не поддерживается
            pass
        tmp = out + ".opt"
        doc.save(tmp, garbage=4, deflate=True, clean=True, use_objstms=1)
    finally:
        doc.close()
    if linearize:
        import pikepdf
        with pikepdf.open(tmp) as pk:
            pk.save(out + ".lin", linearize=True)
        os.replace(out + ".lin", tmp)
    after = os.path.getsize(tmp)
    if after >= before and os.path.abspath(path) != os.path.abspath(out):
        shutil.copy2(path, tmp)                                # не стало меньше — оставляем исходный
        after = before
    from .pages import _replace
    _replace(tmp, out)
    return {"path": out, "before": before, "after": after}


def export_file(src: str, out: str, format: str = "docx", stamp_mode: str = "header") -> dict:
    """PDF → DOCX/XLSX с фиксированной версткой (функция исходного конвертера). Записанный файл
    проверяется: если Word/Excel его не откроет — ошибка, а не «готово»."""
    if format in ("dwg", "dxf"):                     # AutoCAD: каждая страница — лист чертежа
        from .cad import pdf_to_cad
        r = pdf_to_cad(src, out)
        return {**r, "issues": [], "check": {"ok": True, "sheets": r["sheets"]}}
    from ..convert import analyze
    an = analyze(src)
    if format == "docx":
        from ..docx_writer import DocxOptions, write_docx
        write_docx(an.layouts, an.fonts, src, Path(out), DocxOptions(stamp_mode=stamp_mode))
    else:
        from ..xlsx_writer import write_xlsx
        write_xlsx(an, Path(out))
    chk = office_check(out)
    if not chk["ok"]:
        raise RuntimeError(f"Файл записан с ошибкой ({chk['error']}) — сообщите, пожалуйста, разработчику.")
    return {"path": out, "issues": [i.__dict__ for i in an.model.issues], "check": chk}


def office_check(path: str) -> dict:
    """Строгая проверка записанного DOCX/XLSX: все XML части разбираются (как в Word/Excel),
    в книге нет формул (текст «=…» иначе ломает файл). Возвращает {ok, error, pages|sheets}."""
    import zipfile
    from lxml import etree
    try:
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
            if bad:
                return {"ok": False, "error": f"повреждена часть архива {bad}"}
            parts = [n for n in z.namelist() if n.endswith((".xml", ".rels"))]
            for n in parts:
                etree.fromstring(z.read(n))
            if path.lower().endswith(".docx"):
                x = z.read("word/document.xml").decode("utf-8")
                return {"ok": True, "pages": x.count("<w:sectPr"), "parts": len(parts)}
            sheets = [n for n in parts if n.startswith("xl/worksheets/sheet")]
            for n in sheets:
                if b"<f>" in z.read(n) or b"<f " in z.read(n):
                    return {"ok": False, "error": f"формула в {n}"}
            return {"ok": True, "sheets": len(sheets), "parts": len(parts)}
    except Exception as e:                                     # noqa: BLE001
        return {"ok": False, "error": str(e)}


def _rotate_for(angle: int, which: str, k: int, w: float, h: float) -> int:
    if which == "odd" and k % 2:
        return 0
    if which == "even" and not k % 2:
        return 0
    if which == "portrait" and w > h:
        return 0
    if which == "landscape" and w <= h:
        return 0
    return angle


def process_file(src: str, actions: list[dict], out_path: str, state: dict) -> dict:
    """Один файл: импорт → правки и оформление одной сборкой → сжатие → формат результата."""
    from .search import compile_query, ocr_words, needs_ocr, page_text, match_rects
    t0 = time.time()
    notes = []
    imp = import_file(src)
    pdf = imp["path"]
    with pymupdf.open(pdf) as doc:
        n = doc.page_count
        if n == 0:
            raise ValueError("Файл повреждён или не содержит страниц.")
        pages = [{"kind": "pdf", "src": pdf, "index": i, "rotate": 0, "edits": []} for i in range(n)]
        sizes = [(p.rect.width, p.rect.height) for p in doc]
        marks = None
        for a in actions:
            op = a.get("op")
            if op == "rotate":
                for k, pg in enumerate(pages):
                    pg["rotate"] = (pg["rotate"] + _rotate_for(int(a.get("angle", 90)), a.get("which", "all"), k, *sizes[k])) % 360
            elif op == "ocr":
                lang = a.get("lang") or "rus+eng"
                cnt = 0
                for k, pg in enumerate(pages):
                    if needs_ocr(doc[k]):
                        ocr_words(pdf, k, lang, doc[k])
                        pg["edits"].append({"type": "ocr", "src": pdf, "index": k, "lang": lang})
                        cnt += 1
                notes.append(L("распознано страниц: {}", cnt))
            elif op == "redact":
                rx = compile_query(a.get("query", ""), bool(a.get("regex")), bool(a.get("case")), bool(a.get("whole")),
                                   a.get("presets"))
                cnt = 0
                for k, pg in enumerate(pages):
                    pt = page_text(doc, pdf, k, "cache")
                    rects = [r for m in rx.finditer(pt.text) if m.end() > m.start() for r in match_rects(pt, m.start(), m.end())]
                    if rects:
                        pg["edits"].append({"type": "redact", "rects": [[r[0] - 0.5, r[1] - 0.5, r[2] + 0.5, r[3] + 0.5] for r in rects],
                                            "fill": "#000000"})
                        cnt += len(rects)
                notes.append(L("скрыто фрагментов: {}", cnt))
            elif op == "marks":
                marks = dict(a.get("marks") or {})
                if marks.get("bates"):
                    marks["bates"] = {**marks["bates"], "start": int(marks["bates"].get("start", 1)) + state.get("bates", 0)}
    fmt = next((a.get("format") for a in actions if a.get("op") == "convert"), "pdf") or "pdf"
    opt = next((a for a in actions if a.get("op") == "optimize"), None)
    work = out_path if fmt == "pdf" else str(Path(tempfile.gettempdir()) / f"docconv_batch_{os.getpid()}_{int(time.time() * 1000)}.pdf")
    has_redact = any(e["type"] == "redact" for p in pages for e in p["edits"])
    res = assemble(pages, work, marks=marks, title=Path(src).stem,
                   sanitize={"metadata": True, "attachments": True, "javascript": True} if has_redact else None)
    if marks and marks.get("bates"):
        state["bates"] = state.get("bates", 0) + res["pages"]
    if res.get("redaction") and not res["redaction"]["ok"]:
        notes.append(L("ВНИМАНИЕ: проверка сокрытия нашла остатки: {}", len(res["redaction"]["leaks"])))
    if opt:
        o = optimize(work, work, int(opt.get("dpi", 150)), int(opt.get("quality", 75)))
        notes.append(L("сжатие: {} → {} КБ", o["before"] // 1024, o["after"] // 1024))
    if fmt != "pdf":
        try:
            export_file(work, out_path, fmt)
        finally:
            os.remove(work)
    return {"pages": res["pages"], "notes": notes, "seconds": round(time.time() - t0, 2)}


def batch(actions: list[dict], out_dir: str, inputs: Optional[list] = None, folder: str = "", recursive: bool = False,
          suffix: str = "", overwrite: bool = False, progress: Progress = None) -> dict:
    t0 = time.time()
    files = list(inputs or []) or list_inputs(folder, recursive)
    if not files:
        raise ValueError("Нет файлов для обработки.")
    outd = Path(out_dir)
    outd.mkdir(parents=True, exist_ok=True)
    fmt = next((a.get("format") for a in actions if a.get("op") == "convert"), "pdf") or "pdf"
    state: dict = {}
    items = []
    base = Path(folder) if folder else None
    for k, src in enumerate(files):
        if progress:
            progress(k, len(files), L("Обработка: {}", Path(src).name))
        rel = Path(src).relative_to(base).parent if base and recursive else Path()
        dst = outd / rel / f"{Path(src).stem}{suffix}.{fmt}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists() and not overwrite:
            j = 2
            while (dst.parent / f"{Path(src).stem}{suffix} ({j}).{fmt}").exists():
                j += 1
            dst = dst.parent / f"{Path(src).stem}{suffix} ({j}).{fmt}"
        item = {"src": src, "out": str(dst), "ok": False, "error": "", "pages": 0, "notes": [],
                "size_in": os.path.getsize(src), "size_out": 0, "seconds": 0}
        t1 = time.time()
        try:
            if os.path.abspath(src) == os.path.abspath(dst):
                raise ValueError("Результат совпадает с исходным файлом — выберите другую папку или суффикс.")
            r = process_file(src, actions, str(dst), state)
            item.update(ok=True, pages=r["pages"], notes=r["notes"], size_out=os.path.getsize(dst))
        except Exception as e:                                     # noqa: BLE001
            traceback.print_exc()
            item["error"] = str(e) or type(e).__name__
        item["seconds"] = round(time.time() - t1, 2)
        items.append(item)
    if progress:
        progress(len(files), len(files), L("Отчёт"))
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    report = outd / f"{L('отчёт_обработки')}_{stamp}.csv"
    with open(report, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow([L(x) for x in ("Файл", "Результат", "Статус", "Страниц", "Размер до, КБ", "Размер после, КБ", "Время, с", "Примечания")])
        for it in items:
            w.writerow([it["src"], it["out"] if it["ok"] else "", L("готово") if it["ok"] else L("ошибка: {}", it["error"]),
                        it["pages"], round(it["size_in"] / 1024), round(it["size_out"] / 1024), str(it["seconds"]).replace(".", ","),
                        "; ".join(it["notes"])])
    ok = sum(1 for i in items if i["ok"])
    return {"items": items, "ok": ok, "failed": len(items) - ok, "report": str(report), "seconds": round(time.time() - t0, 2)}
