"""Тестовый чертёж AutoCAD: модель (план с размерами и текстом) и два листа — «Лист1» A3 альбомный
и «Лист2» A4 книжный, с видовыми экранами, рамкой и штампом. Сохраняется в DXF; если доступен
ODA File Converter, ещё и в DWG (папка out/core/dwg).

Запуск: .venv\\Scripts\\python.exe tests\\make_dwg.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "out" / "core" / "dwg"


def make(path: Path) -> Path:
    doc = ezdxf.new("R2018", setup=True, units=4)          # мм
    doc.styles.add("GOST", font="arial.ttf")
    msp = doc.modelspace()
    # план: помещение 6000×4000 с дверью, размер и подпись
    msp.add_lwpolyline([(0, 0), (6000, 0), (6000, 4000), (0, 4000)], close=True, dxfattribs={"lineweight": 50})
    msp.add_line((2500, 0), (3400, 0), dxfattribs={"color": 1})
    msp.add_arc((2500, 0), 900, 0, 90)
    msp.add_circle((4500, 2500), 400, dxfattribs={"color": 5})
    msp.add_text("Помещение 101", height=250, dxfattribs={"style": "GOST"}).set_placement((800, 2000))
    dim = msp.add_linear_dim(base=(0, -600), p1=(0, 0), p2=(6000, 0), dimstyle="EZDXF")
    dim.render()

    def sheet(name: str, w: float, h: float, scale: float, title: str):
        lay = doc.layouts.new(name)
        lay.page_setup(size=(w, h), margins=(0, 0, 0, 0), units="mm")
        lay.add_lwpolyline([(20, 5), (w - 5, 5), (w - 5, h - 5), (20, h - 5)], close=True, dxfattribs={"lineweight": 50})
        # штамп 185×55 в правом нижнем углу
        x0, y0 = w - 5 - 185, 5
        lay.add_lwpolyline([(x0, y0), (x0 + 185, y0), (x0 + 185, y0 + 55), (x0, y0 + 55)], close=True)
        lay.add_line((x0, y0 + 15), (x0 + 185, y0 + 15))
        lay.add_text(title, height=5, dxfattribs={"style": "GOST"}).set_placement((x0 + 92.5, y0 + 30), align=TextEntityAlignment.MIDDLE_CENTER)
        lay.add_text(f"Лист {name[-1]}", height=3.5, dxfattribs={"style": "GOST"}).set_placement((x0 + 5, y0 + 6))
        vw, vh = w - 40, h - 80
        lay.add_viewport(center=(20 + (w - 25) / 2, 65 + vh / 2), size=(vw, vh), view_center_point=(3000, 1700), view_height=vh * scale)
        return lay

    sheet("Лист1", 420, 297, 20, "План помещения М 1:20")
    sheet("Лист2", 210, 297, 40, "Схема М 1:40")
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(path)
    return path


if __name__ == "__main__":
    dxf = make(OUT / "plan.dxf")
    print(dxf)
    from docconv.core import cad
    oda = cad.oda_exe()
    if oda:
        print(cad.convert_cad(str(dxf), str(OUT / "plan.dwg")))
    else:
        print("ODA File Converter не найден — DWG не создан")
