"""Пути к ресурсам и внешним программам — одинаково для запуска из исходников и собранной программы."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
PROJECT = Path(__file__).resolve().parents[1]
# окна консоли у дочерних процессов (LibreOffice, Tesseract, PowerShell) не показываем
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def app_dir() -> Path:
    """Каталог программы: рядом с .exe (сборка) или корень проекта."""
    return Path(sys.executable).parent if FROZEN else PROJECT


def resource(*parts: str) -> Path:
    """Файлы, упакованные в программу (в сборке PyInstaller — каталог _internal)."""
    base = Path(getattr(sys, "_MEIPASS", PROJECT)) if FROZEN else PROJECT
    return base.joinpath(*parts)


def user_data() -> Path:
    p = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "docconv"
    p.mkdir(parents=True, exist_ok=True)
    return p


def tesseract_exe() -> Path | None:
    for c in (resource("tesseract", "tesseract.exe"),
              Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / "tesseract.exe",
              Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Tesseract-OCR" / "tesseract.exe"):
        if c.exists():
            return c
    w = shutil.which("tesseract")
    return Path(w) if w else None


def tessdata_src() -> Path:
    for c in (resource("tessdata"), PROJECT / "third_party" / "tessdata"):
        if (c / "rus.traineddata").exists():
            return c
    return resource("tessdata")


def soffice_exe() -> Path | None:
    cands = [Path(os.environ.get(v, d)) / "LibreOffice" / "program" / "soffice.com"
             for v, d in (("ProgramFiles", r"C:\Program Files"), ("ProgramFiles(x86)", r"C:\Program Files (x86)"))]
    try:
        import winreg
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(root, r"SOFTWARE\LibreOffice\UNO\InstallPath") as k:
                    cands.insert(0, Path(winreg.QueryValueEx(k, "")[0]) / "soffice.com")
            except OSError:
                pass
    except ImportError:
        pass
    for c in cands:
        if c.exists():
            return c
    w = shutil.which("soffice")
    return Path(w) if w else None


LIBREOFFICE_URL = "https://ru.libreoffice.org/download/"


class MissingTool(RuntimeError):
    """Нет внешней программы — сообщение для пользователя, а не трассировка."""
