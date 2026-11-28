"""Ядро, запущенное как в программе (команды по открытому каналу stdin), открывает документы Word и Excel.

Регрессия: LibreOffice наследовал канал команд ядра и зависал на нём — открытие и объединение файлов
Word/Excel в программе «грузилось» минутами, хотя из консоли то же преобразование шло секунды.

Запуск: .venv\\Scripts\\python.exe tests\\test_core_pipe.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("OK   " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def samples(tmp: Path) -> list[Path]:
    from docx import Document
    from openpyxl import Workbook
    stamp = int(time.time() * 1000)                       # новое имя — без кэша преобразований
    d = Document()
    d.add_heading("Проверка канала ядра", 1)
    d.add_paragraph("Текст документа Word для преобразования через LibreOffice.")
    a = tmp / f"pipe_{stamp}.docx"
    d.save(a)
    wb = Workbook()
    wb.active.append(["Параметр", "Значение"])
    wb.active.append(["Толщина", 0.5])
    b = tmp / f"pipe_{stamp}.xlsx"
    wb.save(b)
    return [a, b]


def main():
    tmp = Path(tempfile.mkdtemp(prefix="docconv_pipe_test_"))
    files = samples(tmp)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    p = subprocess.Popen([sys.executable, "-m", "docconv.core"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    lines = []
    threading.Thread(target=lambda: [lines.append(x) for x in p.stdout], daemon=True).start()
    t0 = time.time()
    while not any(b'"ready"' in x for x in lines) and time.time() - t0 < 60:
        time.sleep(0.2)
    try:
        for k, f in enumerate(files, 1):
            p.stdin.write((json.dumps({"id": k, "method": "import", "params": {"path": str(f)}}) + "\n").encode())
            p.stdin.flush()                                # канал остаётся открытым, как в программе
            t = time.time()
            res = None
            while time.time() - t < 90 and res is None:
                for x in lines:
                    if x.startswith(f'{{"id": {k}'.encode()):
                        res = json.loads(x)
                time.sleep(0.3)
            ok = bool(res and res.get("result", {}).get("pages", 0) >= 1)
            check(f"{f.suffix}: открыт ядром с открытым каналом команд", ok,
                  f"{time.time() - t:.1f} с" if res else "нет ответа за 90 с — LibreOffice завис")
    finally:
        p.kill()
    ok = sum(1 for r in results if r[1])
    print(f"\nИтого: {ok}/{len(results)}")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
