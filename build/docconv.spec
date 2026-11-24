# PyInstaller: сборка «Конвертер-редактор документов» в папку dist\DocConv
# Запуск:  .venv\Scripts\python.exe -m PyInstaller build\docconv.spec --noconfirm --distpath build\dist --workpath build\work
from pathlib import Path

ROOT = Path(SPECPATH).parent
samples = [(str(p), "samples") for p in (ROOT / "tests" / "samples").glob("*.pdf")]

a = Analysis(
    [str(ROOT / "docconv_app.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "third_party" / "tessdata"), "tessdata"),
        # Tesseract копируется после сборки (tools/build_release.py), иначе PyInstaller дублирует его DLL
        *samples,
    ],
    hiddenimports=["PySide6.QtSvg", "fontTools.ttLib.tables._h_m_t_x", "fontTools.ttLib.tables.O_S_2f_2",
                   "fontTools.ttLib.tables._h_h_e_a", "fontTools.ttLib.tables._h_e_a_d",
                   "fontTools.ttLib.tables._n_a_m_e", "fontTools.ttLib.tables._c_m_a_p"],
    excludes=["tkinter", "matplotlib", "IPython", "pytest",
              "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
              "PySide6.QtWebChannel", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets",
              "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtMultimedia", "PySide6.QtPdf",
              "PySide6.QtPdfWidgets", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtBluetooth",
              "PySide6.QtNetworkAuth", "PySide6.QtPositioning", "PySide6.QtLocation", "PySide6.QtSensors",
              "PySide6.QtSerialPort", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner",
              "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech",
              "PySide6.QtGraphs", "PySide6.QtHttpServer", "PySide6.QtRemoteObjects", "PySide6.QtScxml",
              "PySide6.QtStateMachine", "PySide6.QtWebSockets", "PySide6.QtXml", "PySide6.QtConcurrent",
              "PySide6.QtDBus", "PySide6.QtNfc", "PySide6.QtHelp", "PySide6.QtUiTools", "PySide6.QtAxContainer",
              "pymupdf4llm", "pymupdf_layout", "pymupdf.layout", "onnxruntime"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="DocConv",
    icon=str(ROOT / "build" / "app.ico"),
    console=False,
    version=str(ROOT / "build" / "version_info.txt"),
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="DocConv")
