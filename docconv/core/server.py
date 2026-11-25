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
sys.stdout = sys.stderr                          # печать библиотек не ломает протокол
_lock = threading.Lock()


def send(obj: dict):
    with _lock:
        PROTO.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _methods():
    from ..paths import MissingTool  # noqa: F401
    from . import pages

    def export(pages_, out, format="docx", stamp_mode="header"):
        """Конвертация в DOCX/XLSX с фиксированной версткой (функция исходного конвертера)."""
        import tempfile
        from pathlib import Path
        from ..convert import analyze
        with tempfile.TemporaryDirectory(prefix="docconv_export_") as tmp:
            src = str(Path(tmp) / "doc.pdf")
            pages.assemble(pages_, src)
            an = analyze(src)
            if format == "docx":
                from ..docx_writer import DocxOptions, write_docx
                write_docx(an.layouts, an.fonts, src, Path(out), DocxOptions(stamp_mode=stamp_mode))
            else:
                from ..xlsx_writer import write_xlsx
                write_xlsx(an, Path(out))
            issues = [i.__dict__ for i in an.model.issues]
        return {"path": out, "issues": issues}

    from . import edits, sign

    return {
        "ping": lambda: {"ok": True, "pid": os.getpid()},
        "page_objects": edits.page_objects,
        "fonts_available": edits.fonts_available,
        "page_annots": edits.page_annots,
        "font_metrics": edits.font_metrics,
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

            def progress(done, total, text=""):
                send({"event": "progress", "id": rid, "done": done, "total": total, "text": text})
            try:
                fn = methods[name]
                kwargs = dict(params)
                if "progress" in inspect.signature(fn).parameters:
                    kwargs["progress"] = progress
                if name == "export" and "pages" in kwargs:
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
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        if req.get("method") == "shutdown":
            break
        jobs.put(req)


if __name__ == "__main__":
    main()
