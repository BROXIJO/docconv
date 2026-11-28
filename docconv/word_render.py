"""Необязательный рендер DOCX → PDF через установленный MS Word (COM), со сторожевым таймером.

Основной инструмент проверки — LibreOffice (бесплатный). Word используется только если он
уже установлен, чтобы убедиться, что документ одинаково выглядит у получателей в Word.
"""
from __future__ import annotations

import subprocess
import tempfile
import time
from pathlib import Path

from .paths import NO_WINDOW

PS = r'''
$ErrorActionPreference = 'Stop'
$w = New-Object -ComObject Word.Application
$w.Visible = $false
$w.DisplayAlerts = 0
try {
  $d = $w.Documents.Open('%SRC%', $false, $true, $false)
  $d.ExportAsFixedFormat('%DST%', 17)
  $d.Close(0)
  Write-Output 'OK'
} finally { $w.Quit() }
'''


def _automation_pids() -> set[int]:
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_Process -Filter \"Name='WINWORD.EXE'\" | "
                        "Where-Object { $_.CommandLine -like '*/Automation*' } | ForEach-Object { $_.ProcessId }"],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, creationflags=NO_WINDOW)
    return {int(x) for x in r.stdout.split() if x.strip().isdigit()}


def word_available() -> bool:
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        "if (Test-Path 'HKLM:\\SOFTWARE\\Classes\\Word.Application') { 'yes' }"],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, creationflags=NO_WINDOW)
    return "yes" in r.stdout


def render_docx_word(src: Path, dst: Path, timeout: int = 90) -> Path:
    before = _automation_pids()
    with tempfile.TemporaryDirectory(prefix="docconv_w_") as tmp:
        s, d = Path(tmp) / "in.docx", Path(tmp) / "out.pdf"
        s.write_bytes(Path(src).read_bytes())
        script = Path(tmp) / "r.ps1"
        script.write_text(PS.replace("%SRC%", str(s)).replace("%DST%", str(d)), encoding="utf-8-sig")
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                               stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            for pid in _automation_pids() - before:   # снимаем только свой зависший экземпляр
                subprocess.run(["taskkill", "/PID", str(pid), "/F"], stdin=subprocess.DEVNULL, capture_output=True, creationflags=NO_WINDOW)
            raise RuntimeError("Word не ответил (вероятно, показал диалог: файл повреждён или первый запуск)")
        for _ in range(50):          # Word дописывает PDF асинхронно
            if d.exists() and d.stat().st_size > 0:
                break
            time.sleep(0.1)
        if not d.exists():
            raise RuntimeError(f"Word не создал PDF: {r.stdout} {r.stderr}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(d.read_bytes())
    return dst
