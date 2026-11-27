# PyInstaller: Python-ядро DocConv Studio → build\studio\core\docconv-core (консольное, окно не показывается —
# Electron запускает его скрытым). Собирается из tools\build_studio.py.
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).parent
VOSK_MODEL = Path(__import__("os").environ.get("LOCALAPPDATA", "")) / "docconv" / "vosk" / "vosk-model-small-ru-0.22"

datas = [(str(ROOT / "third_party" / "tessdata"), "tessdata")]
# LibreDWG (GPL) — чтение DWG без ODA File Converter
datas.append((str(ROOT / "third_party" / "libredwg"), "libredwg"))
if VOSK_MODEL.exists():
    datas.append((str(VOSK_MODEL), "vosk/vosk-model-small-ru-0.22"))
binaries, hidden = [], []
for pkg in ("vosk", "uharfbuzz", "ezdxf"):             # ezdxf — чертежи DXF/DWG (импортируется по требованию)
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hidden += h
hidden += collect_submodules("pyhanko") + collect_submodules("pyhanko_certvalidator") + collect_submodules("fontTools.subset") \
    + ["fontTools.ttLib.tables." + m for m in ("_h_m_t_x", "O_S_2f_2", "_h_h_e_a", "_h_e_a_d", "_n_a_m_e", "_c_m_a_p", "_g_l_y_f", "_l_o_c_a", "_p_o_s_t", "_m_a_x_p", "_c_v_t", "_f_p_g_m", "_p_r_e_p", "_g_a_s_p")]

a = Analysis(
    [str(ROOT / "studio_core.py")],
    pathex=[str(ROOT)],
    datas=datas, binaries=binaries, hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "PySide6", "shiboken6", "app",
              "pymupdf4llm", "pymupdf_layout", "pymupdf.layout", "onnxruntime"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="docconv-core", icon=str(ROOT / "build" / "app.ico"),
          console=True, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="docconv-core")
