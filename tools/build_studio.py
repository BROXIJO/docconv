"""Сборка DocConv Studio для передачи другим: ядро (PyInstaller) + Electron → проверка всем сценарием
интерфейса на собранной программе → установщики (Inno Setup): полный (с LibreOffice) и облегчённый.

Запуск: .venv\\Scripts\\python.exe tools\\build_studio.py [--no-test] [--no-core]
Результат: build\\release\\DocConvStudio-Setup-<версия>.exe и DocConvStudio-Lite-<версия>.exe
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from build_release import ISCC, TESS_SRC, tesseract_dlls  # noqa: E402

PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
STUDIO = ROOT / "studio"
B = ROOT / "build" / "studio"
STAGE = B / "stage" / "DocConv Studio"
OUT = ROOT / "build" / "release"
EXE = "DocConvStudio.exe"
PDFJS_PARTS = ["build", "cmaps", "standard_fonts", "wasm", "iccs", "LICENSE", "package.json"]
LOCALES = {"ru.pak", "en-US.pak"}
SOURCE_PARTS = ["docconv", "studio/main.js", "studio/preload.js", "studio/package.json", "studio/renderer", "tests", "tools",
                "studio_core.py", "build/studio_core.spec", "build/studio.iss", "README.md", "requirements.txt", "third_party/README.txt"]


def step(msg):
    print(f"\n=== {msg}", flush=True)


def mb(p: Path) -> float:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) / 2**20 if p.is_dir() else p.stat().st_size / 2**20


def version() -> str:
    return json.loads((STUDIO / "package.json").read_text("utf-8"))["version"]


def build_core():
    step("Python-ядро (PyInstaller)")
    subprocess.run([PY, "-m", "PyInstaller", str(ROOT / "build" / "studio_core.spec"), "--noconfirm", "--clean",
                    "--distpath", str(B / "core_dist"), "--workpath", str(B / "work")], check=True, cwd=ROOT)
    core = B / "core_dist" / "docconv-core"
    # Tesseract — для экспорта сканов в Word/Excel (поиск и OCR в редакторе работают на встроенном в MuPDF)
    tdst = core / "_internal" / "tesseract"
    tdst.mkdir(exist_ok=True)
    shutil.copy2(TESS_SRC / "tesseract.exe", tdst)
    for dll in tesseract_dlls():
        shutil.copy2(dll, tdst)
    print(f"ядро: {mb(core):.0f} МБ")


def set_exe_info(exe: Path, ver: str):
    """Значок и сведения о файле (иначе в диспетчере задач — «Electron»)."""
    from PyInstaller import config
    from PyInstaller.utils.win32 import icon, versioninfo
    config.CONF.setdefault("workpath", str(B / "work"))          # утилите значков нужна рабочая папка
    icon.CopyIcons(str(exe), str(ROOT / "build" / "app.ico"))
    nums = [int(x) for x in (ver.split("-")[0].split(".") + ["0", "0", "0"])[:4]]
    txt = (ROOT / "build" / "version_info.txt").read_text("utf-8")
    import re
    txt = re.sub(r"filevers=\([^)]*\)", f"filevers={tuple(nums)}", txt)
    txt = re.sub(r"prodvers=\([^)]*\)", f"prodvers={tuple(nums)}", txt)
    txt = re.sub(r"(FileVersion|ProductVersion)', '[^']*'", rf"\1', '{ver}'", txt)
    txt = re.sub(r"(FileDescription|ProductName)', '[^']*'", r"\1', 'DocConv Studio'", txt)
    txt = re.sub(r"(InternalName)', '[^']*'", r"\1', 'DocConvStudio'", txt)
    txt = re.sub(r"(OriginalFilename)', '[^']*'", rf"\1', '{EXE}'", txt)
    vf = B / "version_info.txt"
    vf.write_text(txt, "utf-8")
    versioninfo.write_version_info_to_executable(str(exe), versioninfo.load_version_info_from_text_file(str(vf)))


def stage(ver: str):
    step("Сборка программы (Electron + ядро)")
    if STAGE.exists():
        shutil.rmtree(STAGE)
    edist = STUDIO / "node_modules" / "electron" / "dist"
    shutil.copytree(edist, STAGE, ignore=shutil.ignore_patterns("default_app.asar"))
    for f in (STAGE / "locales").glob("*.pak"):
        if f.name not in LOCALES:
            f.unlink()
    (STAGE / "electron.exe").rename(STAGE / EXE)
    set_exe_info(STAGE / EXE, ver)
    res = STAGE / "resources"
    app = res / "app"
    app.mkdir(parents=True)
    for name in ("main.js", "preload.js"):
        shutil.copy2(STUDIO / name, app)
    pkg = json.loads((STUDIO / "package.json").read_text("utf-8"))
    pkg.pop("devDependencies", None); pkg.pop("scripts", None)
    pkg["productName"] = "DocConv Studio"
    (app / "package.json").write_text(json.dumps(pkg, ensure_ascii=False, indent=2), "utf-8")
    shutil.copytree(STUDIO / "renderer", app / "renderer")
    pj = app / "node_modules" / "pdfjs-dist"
    pj.mkdir(parents=True)
    for part in PDFJS_PARTS:
        src = STUDIO / "node_modules" / "pdfjs-dist" / part
        (shutil.copytree if src.is_dir() else shutil.copy2)(src, pj / part)
    shutil.copytree(B / "core_dist" / "docconv-core", res / "core")
    shutil.copy2(ROOT / "build" / "app.ico", res / "app.ico")
    # исходный код и лицензии (AGPL: программа передаётся вместе с исходным кодом)
    src = STAGE / "source"
    src.mkdir()
    with zipfile.ZipFile(src / f"docconv-studio-{ver}-source.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for part in SOURCE_PARTS:
            p = ROOT / part
            files = [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file() and "__pycache__" not in f.parts]
            for f in files:
                z.write(f, f.relative_to(ROOT).as_posix())
    for f in (ROOT / "build" / "licenses").glob("*.txt"):
        shutil.copy2(f, src)
    (src / "КОМПОНЕНТЫ.txt").write_text(NOTES.format(ver=ver), "utf-8")
    print(f"программа: {mb(STAGE):.0f} МБ")


NOTES = """DocConv Studio {ver} — редактор PDF и конвертер в DOCX/XLSX. Распространяется бесплатно под GNU AGPL 3.0;
полный исходный код — в этой папке (docconv-studio-*-source.zip).

Состав и лицензии (все — бесплатные):
Electron / Chromium     — MIT / BSD и др. (LICENSE, LICENSES.chromium.html в папке программы)
pdf.js                  — Apache License 2.0                   https://github.com/mozilla/pdf.js
Python                  — PSF License
PyMuPDF / MuPDF         — GNU AGPL 3.0                         https://pymupdf.readthedocs.io
pyHanko, certvalidator  — MIT                                   https://github.com/MatthiasValvekens/pyHanko
cryptography            — Apache 2.0 / BSD
fontTools               — MIT;  uharfbuzz / HarfBuzz — Apache 2.0 / MIT
pikepdf / qpdf          — MPL 2.0 / Apache 2.0
python-docx, openpyxl   — MIT;  lxml — BSD;  Pillow — HPND;  numpy — BSD
Tesseract OCR и модели  — Apache License 2.0                   https://github.com/tesseract-ocr
Vosk и модель vosk-model-small-ru-0.22 — Apache License 2.0      https://alphacephei.com/vosk
ezdxf                   — MIT                                   https://ezdxf.mozman.at
LibreDWG (чтение DWG)   — GNU GPL 3.0                           https://www.gnu.org/software/libredwg
ODA File Converter не входит в программу: при необходимости он скачивается с opendesign.com и
  устанавливается самим пользователем на условиях Open Design Alliance.
LibreOffice (полный установщик) — MPL 2.0                       https://www.libreoffice.org
PyInstaller (загрузчик) — GPL 2.0 с исключением для загрузчика
"""


def selftest() -> bool:
    step("Проверка собранной программы всем сценарием интерфейса (этапы 1–4 и реальный документ)")
    tmp = ROOT / "out" / "studio" / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    scan = tmp / "scan_ui.pdf"
    shutil.copy(ROOT / "out" / "core" / "stage3" / "fixtures" / "scan.pdf", scan)
    os.utime(scan)                                         # новая копия — распознавание не из кэша
    report = ROOT / "out" / "studio" / "metrics_packaged.json"
    if report.exists():
        report.unlink()
    env = {**os.environ, "DOCCONV_ROOT": str(ROOT)}
    oda = ROOT / "out" / "tools" / "oda" / "ODAFileConverter.exe"     # копия ODA для автотестов (в программу не входит)
    if oda.exists():
        env["DOCCONV_ODA"] = str(oda)
    args = [str(STAGE / EXE), f"--test-scenario={report}", "--test-part=all", f"--fake-audio={ROOT / 'out' / 'core' / 'stage4' / 'dict.wav'}"]
    t0 = time.time()
    p = subprocess.Popen(args, env=env)
    try:
        p.wait(1800)
    except subprocess.TimeoutExpired:
        p.kill()
        print("время проверки истекло")
        return False
    r = json.loads(report.read_text("utf-8"))
    ok = sum(1 for c in r["checks"] if c["ok"])
    for c in r["checks"]:
        if not c["ok"]:
            print("FAIL", c["name"], c["extra"][:200])
    print(f"проверок: {ok}/{len(r['checks'])}, ошибок в консоли: {len(r.get('console_errors') or [])}, {time.time() - t0:.0f} с")
    return ok == len(r["checks"]) and not r.get("console_errors")


def installers(ver: str):
    step("Установщики (Inno Setup)")
    iscc = next((p for p in ISCC if p.exists()), None)
    if not iscc:
        sys.exit("Не найден Inno Setup (ISCC.exe).")
    OUT.mkdir(parents=True, exist_ok=True)
    iss = ROOT / "build" / "studio.iss"
    lo = next((ROOT / "build" / "downloads" / "libreoffice").glob("*.msi"), None)
    common = [str(iscc), "/Q", f"/DAppVersion={ver}", f"/DStage={STAGE}", f"/O{OUT}"]
    if lo:
        subprocess.run([*common, f"/DLibreOfficeMsi={lo}", str(iss)], check=True)
    subprocess.run([*common, "/DLite", str(iss)], check=True)
    for f in sorted(OUT.glob(f"DocConvStudio-*-{ver}.exe")):
        print(f"{f.name}: {mb(f):.0f} МБ")


def main():
    ver = version()
    if "--no-core" not in sys.argv:
        build_core()
    stage(ver)
    if "--no-test" not in sys.argv and not selftest():
        sys.exit("Проверка собранной программы не прошла — установщик не собирается.")
    installers(ver)


if __name__ == "__main__":
    main()
