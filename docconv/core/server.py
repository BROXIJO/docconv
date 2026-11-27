"""Python-ядро для интерфейса на Electron: построчный JSON (JSON Lines) через stdin/stdout.

Запрос:  {"id": 7, "method": "assemble", "params": {...}}
Ответ:   {"id": 7, "result": {...}}  или  {"id": 7, "error": {"message": "…", "kind": "MissingTool"}}
Ход:     {"event": "progress", "id": 7, "done": 40, "total": 1000, "text": "Сборка страниц"}

Запросы выполняются по очереди в отдельном потоке; stdout занят только протоколом — любой
вывод библиотек уходит в stderr (Electron пишет его в журнал).
"""
from __future__ import annotations

import inspect
import io
import json
import os
import queue
import sys
import threading
import time
import traceback

PROTO = io.TextIOWrapper(os.fdopen(os.dup(1), "wb"), encoding="utf-8", line_buffering=True)
# собранное ядро (PyInstaller) не читает PYTHONIOENCODING — кодировку задаём сами: пути с кириллицей
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:                                # noqa: BLE001
    pass
sys.stdout = sys.stderr                          # печать библиотек не ломает протокол
_lock = threading.Lock()


def send(obj: dict):
    with _lock:
        PROTO.write(json.dumps(obj, ensure_ascii=False) + "\n")


class Cancelled(Exception):
    """Операция отменена пользователем."""


CANCEL = threading.Event()


def _methods():
    from ..paths import MissingTool  # noqa: F401
    from . import pages
    from .batch import export_file

    def export(pages_, out, format="docx", stamp_mode="header", marks=None):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory(prefix="docconv_export_", ignore_cleanup_errors=True) as tmp:
            src = str(Path(tmp) / "doc.pdf")
            pages.assemble(pages_, src, marks=marks, output=True)
            return export_file(src, out, format, stamp_mode)

    def optimize_doc(pages_, out, dpi=150, quality=75, linearize=False, toc=None, toc_page=False, marks=None, progress=None):
        """Сохранить документ сжатым (сборка со всеми правками → сжатие)."""
        tmp = out + ".asm.pdf"
        try:
            pages.assemble(pages_, tmp, toc=toc, toc_page=toc_page, marks=marks, progress=progress)
            if progress:
                progress(1, 2, "Сжатие изображений и шрифтов")
            return batch.optimize(tmp, out, dpi, quality, linearize)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    def compare_docs(a, b, a_pages=None, b_pages=None, text=True, visual=True, progress=None):
        """Сравнение: стороны — файлы или документы редактора (собираются во временные PDF)."""
        import tempfile
        from pathlib import Path
        tmp = Path(tempfile.gettempdir()) / "docconv_compare"
        tmp.mkdir(exist_ok=True)
        stamp = int(time.time() * 1000)
        if a_pages:
            a = str(tmp / f"a-{stamp}.pdf"); pages.assemble(a_pages, a)
        if b_pages:
            b = str(tmp / f"b-{stamp}.pdf"); pages.assemble(b_pages, b)
        return compare.compare(a, b, text, visual, progress)

    from . import batch, cad, compare, edits, extra, forms, i18n, search, sign, speech

    return {
        "dictation_status": speech.dictation_status,
        "dictation_start": speech.dictation_start,
        "dictation_feed": speech.dictation_feed,
        "dictation_stop": speech.dictation_stop,
        "layers": extra.layers,
        "image_data": extra.image_data,
        "raster_file": extra.raster_file,
        "cad_status": cad.status,
        "detect_scale": extra.detect_scale,
        "measure_label": extra.measure_label,
        "stamp_preview": extra.stamp_preview,
        "comments": extra.comments,
        "clean_scan": extra.clean_scan,
        "autosave_write": extra.autosave_write,
        "autosave_list": extra.autosave_list,
        "autosave_read": extra.autosave_read,
        "autosave_remove": extra.autosave_remove,
        "page_plain": extra.page_plain,
        "ping": lambda: {"ok": True, "pid": os.getpid()},
        "search": search.search,
        "ocr_pages": search.ocr_pages,
        "replace_plan": search.replace_plan,
        "form_fields": forms.form_fields,
        "detect_fields": forms.detect_fields,
        "verify_redactions": edits.verify_redactions,
        "preview_marks": pages.preview_marks,
        "export_images": pages.export_images,
        "print_pages": pages.print_pages,
        "office_check": batch.office_check,
        "compare": compare_docs,
        "compare_report": compare.compare_report,
        "optimize": optimize_doc,
        "batch": batch.batch,
        "list_inputs": batch.list_inputs,
        "page_objects": edits.page_objects,
        "fonts_available": edits.fonts_available,
        "page_annots": edits.page_annots,
        "font_metrics": edits.font_metrics,
        "glyph_advances": edits.glyph_advances,
        "set_lang": i18n.set_lang,
        "ocr_langs": search.ocr_langs,
        "sign": sign.sign_pdf,
        "cert_info": sign.cert_info,
        "verify_signatures": sign.verify,
        "make_certificate": sign.make_certificate,
        "info": pages.info,
        "import": pages.import_file,
        "assemble": pages.assemble,
        "split": pages.split,
        "toc_pages": pages.toc_pages,
        "page_texts": pages.page_texts,
        "export": export,
    }


def main():
    methods = _methods()
    jobs: "queue.Queue[dict]" = queue.Queue()

    def worker():
        while True:
            req = jobs.get()
            rid = req.get("id")
            name = req.get("method")
            params = req.get("params") or {}
            t0 = time.time()
            CANCEL.clear()

            def progress(done, total, text=""):
                if CANCEL.is_set():
                    raise Cancelled("Операция отменена.")
                send({"event": "progress", "id": rid, "done": done, "total": total, "text": text})
            try:
                fn = methods[name]
                kwargs = dict(params)
                if "progress" in inspect.signature(fn).parameters:
                    kwargs["progress"] = progress
                if "pages" in kwargs and "pages_" in inspect.signature(fn).parameters:
                    kwargs["pages_"] = kwargs.pop("pages")
                res = fn(**kwargs)
                send({"id": rid, "result": res, "ms": round((time.time() - t0) * 1000)})
            except KeyError:
                send({"id": rid, "error": {"message": f"Неизвестный метод: {name}", "kind": "BadMethod"}})
            except Exception as e:
                traceback.print_exc()
                send({"id": rid, "error": {"message": str(e), "kind": type(e).__name__}})

    threading.Thread(target=worker, daemon=True).start()
    send({"event": "ready", "pid": os.getpid()})
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        if req.get("method") == "shutdown":
            break
        if req.get("method") == "cancel":                  # вне очереди: прервать текущую длительную операцию
            CANCEL.set()
            send({"id": req.get("id"), "result": {"ok": True}})
            continue
        jobs.put(req)


if __name__ == "__main__":
    main()
