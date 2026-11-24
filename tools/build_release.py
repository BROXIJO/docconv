"""Сборка распространяемой версии: программа (PyInstaller) → самопроверка → установщик (Inno Setup).

  .venv\\Scripts\\python.exe tools\\build_release.py [--no-installer]

Результат: build\\dist\\DocConv (папка программы) и build\\release\\DocConv-Setup-<версия>.exe
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from docconv import __version__  # noqa: E402

PY = sys.executable
BUILD = ROOT / "build"
DIST = BUILD / "dist" / "DocConv"
TESS_SRC = Path(r"C:\Program Files\Tesseract-OCR")
ISCC = [Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe")]
# модели OCR (third_party/tessdata) — чужие данные, в архив исходников не кладём: см. third_party/README.txt
SOURCE_PARTS = ["docconv", "app", "tests", "tools", "third_party/README.txt", "docconv_app.py", "README.md", "CHANGELOG.md", "requirements.txt",
                "build/docconv.spec", "build/version_info.txt", "build/installer.iss"]
# файлы, которые не нужны программе с виджетами (программный OpenGL, QML/Quick)
PRUNE = ["opengl32sw.dll", "Qt6Quick.dll", "Qt6Qml.dll", "Qt6QmlModels.dll", "Qt6QmlMeta.dll",
         "Qt6QmlWorkerScript.dll", "Qt6Pdf.dll", "Qt6VirtualKeyboard.dll"]


def tesseract_dlls() -> list[Path]:
    """Только библиотеки, от которых реально зависит tesseract.exe (без инструментов обучения)."""
    from PyInstaller.depend import bindepend
    local = {p.name.lower(): p for p in TESS_SRC.glob("*.dll")}
    need, todo = set(), [TESS_SRC / "tesseract.exe"]
    while todo:
        for imp in bindepend.get_imports(str(todo.pop())):
            n = (imp[0] if isinstance(imp, tuple) else imp).lower()
            if n in local and n not in need:
                need.add(n)
                todo.append(local[n])
    return [local[n] for n in sorted(need)]


def step(msg):
    print(f"\n=== {msg}", flush=True)


def mb(p: Path) -> float:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) / 2**20


def main():
    step("Иконка")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    subprocess.run([PY, str(ROOT / "tools" / "make_icon.py"), str(BUILD / "app.ico")], check=True, env=env)

    step(f"Версия {__version__} (из docconv/__init__.py)")
    v = tuple(int(x) for x in (__version__.split(".") + ["0", "0", "0"])[:4])
    vi = (BUILD / "version_info.txt").read_text(encoding="utf-8")
    import re
    vi = re.sub(r"filevers=\([^)]*\), prodvers=\([^)]*\)", f"filevers={v}, prodvers={v}", vi)
    vi = re.sub(r"(StringStruct\('(?:File|Product)Version', ')[^']*'", rf"\g<1>{__version__}'", vi)
    (BUILD / "version_info.txt").write_text(vi, encoding="utf-8")

    step("PyInstaller")
    subprocess.run([PY, "-m", "PyInstaller", str(BUILD / "docconv.spec"), "--noconfirm", "--clean",
                    "--distpath", str(BUILD / "dist"), "--workpath", str(BUILD / "work"), "--log-level", "WARN"],
                   check=True)
    internal = DIST / "_internal"

    step("Tesseract OCR (программа и библиотеки, без инструментов обучения)")
    tdst = internal / "tesseract"
    tdst.mkdir(exist_ok=True)
    shutil.copy2(TESS_SRC / "tesseract.exe", tdst)
    for dll in tesseract_dlls():
        shutil.copy2(dll, tdst)

    step("Удаление лишнего")
    freed = 0
    for name in PRUNE:
        for f in internal.rglob(name):
            freed += f.stat().st_size
            f.unlink()
    # каталоги QML и нейросетевые модели раскладки PyMuPDF (наш анализ их не использует)
    for d in [*internal.rglob("qml"), internal / "pymupdf" / "layout"]:
        if d.is_dir():
            freed += sum(x.stat().st_size for x in d.rglob("*") if x.is_file())
            shutil.rmtree(d)
    print(f"освобождено {freed / 2**20:.0f} МБ; размер программы {mb(DIST):.0f} МБ")

    step("Лицензии и исходный код (условие GNU AGPL 3.0)")
    src_dir = DIST / "source"
    if src_dir.exists():
        shutil.rmtree(src_dir)
    src_dir.mkdir()
    lic = BUILD / "licenses"
    shutil.copy2(lic / "agpl-3.0.txt", DIST / "LICENSE.txt")
    for n in ("agpl-3.0.txt", "lgpl-3.0.txt", "gpl-3.0.txt"):
        shutil.copy2(lic / n, src_dir / n)
    (DIST / "THIRD_PARTY.txt").write_text(THIRD_PARTY, encoding="utf-8")
    with zipfile.ZipFile(src_dir / f"docconv-{__version__}-source.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for part in SOURCE_PARTS:
            p = ROOT / part
            files = [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file()] if p.exists() else []
            for f in files:
                if "__pycache__" in f.parts or f.suffix == ".pyc":
                    continue
                z.write(f, f.relative_to(ROOT).as_posix())
        z.write(lic / "agpl-3.0.txt", "LICENSE.txt")

    step("Самопроверка собранной программы")
    report = BUILD / "selftest_frozen.txt"
    # запуск как с рабочего стола: без консоли (DETACHED_PROCESS), чтобы ловить сбои оконного режима
    r = subprocess.run([str(DIST / "DocConv.exe"), "--selftest", str(report), str(ROOT / "tests" / "samples")],
                       timeout=900, creationflags=subprocess.DETACHED_PROCESS)
    print(report.read_text(encoding="utf-8"))
    if r.returncode != 0:
        sys.exit("Самопроверка не пройдена — установщик не собираю.")

    if "--no-installer" in sys.argv:
        return
    step("Установщик (Inno Setup)")
    iscc = next((p for p in ISCC if p.exists()), None)
    if not iscc:
        sys.exit("Не найден Inno Setup (ISCC.exe).")
    lo = next((BUILD / "downloads" / "libreoffice").glob("LibreOffice_*_x64*.msi"), None)
    if lo is None:
        sys.exit("Нет MSI LibreOffice в build\\downloads\\libreoffice "
                 "(winget download --id TheDocumentFoundation.LibreOffice -d build\\downloads\\libreoffice).")
    out = BUILD / "release"
    out.mkdir(exist_ok=True)
    iss = str(BUILD / "installer.iss")
    # полный установщик (с LibreOffice) — для новых пользователей
    subprocess.run([str(iscc), "/Q", f"/DAppVersion={__version__}", f"/DLibreOfficeMsi={lo}", f"/O{out}", iss], check=True)
    # облегчённое обновление (без LibreOffice) — для тех, у кого программа уже стоит
    subprocess.run([str(iscc), "/Q", f"/DAppVersion={__version__}", "/DLite", f"/O{out}", iss], check=True)

    step("Описание версии для проверки обновлений (latest.json)")
    setup, upd = out / f"DocConv-Setup-{__version__}.exe", out / f"DocConv-Update-{__version__}.exe"
    base = next((a.split("=", 1)[1].rstrip("/") + "/" for a in sys.argv if a.startswith("--base-url=")), "")
    notes_file = ROOT / "CHANGELOG.md"
    manifest = {
        "version": __version__,
        "notes": _notes(notes_file, __version__),
        "page": next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--page=")), ""),
        "update_url": base + upd.name, "update_sha256": sha256(upd),
        "setup_url": base + setup.name, "setup_sha256": sha256(setup),
    }
    import json
    (out / "latest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    for f in (setup, upd, out / "latest.json"):
        print(f"  {f.name:<32} {f.stat().st_size / 2**20:8.1f} МБ")
    print(f"\nГотово: {out}")


def sha256(p: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _notes(path: Path, version: str) -> str:
    """Раздел CHANGELOG.md для версии (## 1.1.0 … до следующего ##)."""
    if not path.exists():
        return ""
    out, on = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            if on:
                break
            on = line[3:].strip().startswith(version)
            continue
        if on:
            out.append(line)
    return "\n".join(out).strip()


THIRD_PARTY = """Конвертер-редактор документов использует свободные компоненты:

PyMuPDF / MuPDF        — GNU AGPL 3.0 (Artifex Software)        https://github.com/pymupdf/PyMuPDF
Qt 6 / PySide6         — GNU LGPL 3.0 (The Qt Company)          https://www.qt.io/  https://code.qt.io/
Tesseract OCR          — Apache License 2.0                      https://github.com/tesseract-ocr/tesseract
  модели rus/eng/osd   — Apache License 2.0 (tessdata_best)      https://github.com/tesseract-ocr/tessdata_best
LibreOffice            — Mozilla Public License 2.0              https://www.libreoffice.org/
fontTools              — MIT                                     https://github.com/fonttools/fonttools
openpyxl               — MIT                                     https://foss.heptapod.net/openpyxl/openpyxl
python-docx            — MIT                                     https://github.com/python-openxml/python-docx
Pillow                 — MIT-CMU (HPND)                          https://python-pillow.org/
NumPy                  — BSD-3-Clause                            https://numpy.org/
lxml                   — BSD-3-Clause                            https://lxml.de/
pytesseract            — Apache License 2.0                      https://github.com/madmaze/pytesseract
Python                 — PSF License                             https://www.python.org/
PyInstaller (загрузчик)— GPL 2.0 с исключением для загрузчика    https://pyinstaller.org/

Программа в целом распространяется под GNU AGPL 3.0 (LICENSE.txt).
Полный исходный код — в папке source (docconv-*-source.zip); тексты LGPL/GPL — там же.
Qt (LGPL) подключён динамически (отдельные DLL в папке _internal\\PySide6) и может быть заменён пользователем.
"""

if __name__ == "__main__":
    main()
