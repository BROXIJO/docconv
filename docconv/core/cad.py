"""Чертежи AutoCAD: DWG/DXF → страницы PDF (каждый лист — своя страница своего формата) и обратно.

Чтение DWG: ODA File Converter (бесплатный, ставится пользователем с сайта Open Design Alliance —
надёжно для всех версий DWG), если его нет — LibreDWG (GPL, входит в программу). DXF читает ezdxf.
Листы (Layout) рисуются ezdxf в PDF через PyMuPDF; если листов нет — пространство модели, вписанное в лист.

Запись: страницы PDF → DXF (каждая страница — лист: линии, заливки, текст, картинки рядом с файлом),
DXF → DWG — ODA File Converter (LibreDWG пишет DWG ненадёжно: AutoCAD такие файлы часто не открывает).
"""
from __future__ import annotations

import glob
import math
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional

import pymupdf

from ..paths import NO_WINDOW, PROJECT, resource
from .i18n import t as L

Progress = Optional[Callable[[int, int, str], None]]
CAD_EXT = {".dwg", ".dxf"}
PT_MM = 25.4 / 72


class NeedOda(RuntimeError):
    """Для этой операции нужен ODA File Converter (интерфейс предлагает его установить)."""
    kind = "need_oda"


# ====================================================================== внешние программы
def oda_exe() -> Optional[str]:
    env = os.environ.get("DOCCONV_ODA")
    cands = [env] if env else []
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", ""),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        if base:
            cands += sorted(glob.glob(os.path.join(base, "ODA", "ODAFileConverter*", "ODAFileConverter.exe")), reverse=True)
    cands.append(str(PROJECT / "out" / "tools" / "oda" / "ODAFileConverter.exe"))        # для разработки и автотестов
    return next((c for c in cands if c and os.path.isfile(c)), None)


def libredwg_dir() -> Optional[Path]:
    for c in (resource("libredwg"), PROJECT / "third_party" / "libredwg"):
        if (c / "dwg2dxf.exe").exists():
            return c
    return None


def status() -> dict:
    """Что доступно: для интерфейса (подсказки, предложение установить ODA)."""
    return {"oda": bool(oda_exe()), "libredwg": bool(libredwg_dir())}


def _run(args: list, timeout: int = 600, cwd: Optional[str] = None):
    r = subprocess.run([str(a) for a in args], stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, cwd=cwd, creationflags=NO_WINDOW)
    return r.returncode, (r.stdout or b"").decode("utf-8", "replace") + (r.stderr or b"").decode("utf-8", "replace")


def _oda_convert(src: Path, dst: Path, out_type: str, version: str = "ACAD2018") -> Path:
    """ODA File Converter работает с папками: копируем файл во временную папку с латинским именем."""
    exe = oda_exe()
    if not exe:
        raise NeedOda(L("Для DWG нужен бесплатный ODA File Converter."))
    with tempfile.TemporaryDirectory(prefix="docconv_oda_") as tmp:
        ind, outd = Path(tmp) / "in", Path(tmp) / "out"
        ind.mkdir()
        outd.mkdir()
        name = "drawing" + src.suffix.lower()
        shutil.copy2(src, ind / name)
        code, log = _run([exe, ind, outd, version, out_type, "0", "1", "*" + src.suffix.upper()], timeout=900)
        res = outd / ("drawing." + out_type.lower())
        if not res.exists():
            raise RuntimeError(L("ODA File Converter не смог преобразовать файл: {}", (log.strip() or f"код {code}")[:300]))
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(res, dst)
    return dst


def dwg_to_dxf(src: str, dst: str) -> str:
    s, d = Path(src), Path(dst)
    if oda_exe():
        return str(_oda_convert(s, d, "DXF"))
    lib = libredwg_dir()
    if not lib:
        raise NeedOda(L("Для DWG нужен бесплатный ODA File Converter."))
    with tempfile.TemporaryDirectory(prefix="docconv_dwg_") as tmp:
        a = Path(tmp) / "in.dwg"                         # LibreDWG — пути латиницей
        b = Path(tmp) / "out.dxf"
        shutil.copy2(s, a)
        code, log = _run([lib / "dwg2dxf.exe", "-y", "-o", b, a], cwd=str(lib))
        if not b.exists() or b.stat().st_size < 100:
            raise NeedOda(L("Этот DWG не читается встроенным модулем. Установите бесплатный ODA File Converter."))
        for k in range(5):                               # файл мог ещё держать антивирус — короткая повторная попытка
            try:
                shutil.copy2(b, d)
                break
            except OSError:
                if k == 4:
                    raise
                time.sleep(0.5)
    return str(d)


def dxf_to_dwg(src: str, dst: str, version: str = "ACAD2018") -> str:
    return str(_oda_convert(Path(src), Path(dst), "DWG", version))


def convert_cad(src: str, dst: str) -> dict:
    """DWG ↔ DXF по расширениям."""
    a, b = Path(src).suffix.lower(), Path(dst).suffix.lower()
    if a == ".dwg" and b == ".dxf":
        dwg_to_dxf(src, dst)
    elif a == ".dxf" and b == ".dwg":
        dxf_to_dwg(src, dst)
    else:
        shutil.copy2(src, dst)
    return {"path": dst}


# ====================================================================== DWG/DXF → PDF
def _read_dxf(path: str):
    import ezdxf
    from ezdxf import recover
    try:
        return ezdxf.readfile(path)
    except Exception:                                    # noqa: BLE001 — повреждённый файл: восстановление
        doc, _auditor = recover.readfile(path)
        return doc


def _resolve_images(doc, base: Path) -> None:
    """Пути картинок (IMAGEDEF) — абсолютные: ezdxf ищет их от текущей папки, а не от чертежа."""
    for idef in doc.objects.query("IMAGEDEF"):
        f = idef.dxf.get("filename", "")
        if f and not os.path.isabs(f):
            cand = (base / f).resolve()
            if cand.exists():
                idef.dxf.filename = str(cand)


# форматы листов, мм (ГОСТ 2.301: основные и дополнительные кратные)
FORMATS = [(210, 297), (297, 420), (420, 594), (594, 841), (841, 1189), (297, 630), (297, 841), (297, 1051),
           (420, 891), (420, 1189), (594, 1261), (594, 1682), (841, 1783), (841, 2378), (216, 279), (216, 356), (279, 432)]


def _fix_viewports(doc) -> None:
    """LibreDWG путает номера видовых экранов листа: номер 1 (служебный экран самого листа, его не рисуют)
    получает экран с содержимым — и план из пространства модели пропадает с листа. Служебный экран
    помечен флагом 32; если лист не ссылается на него сам (так пишет ODA), номера расставляются по флагу."""
    for lay in doc.layouts:
        if lay.is_modelspace or lay.dxf_layout.dxf.get("viewport_handle"):
            continue
        vps = list(lay.query("VIEWPORT"))
        main = [v for v in vps if v.dxf.get("flags", 0) & 32]
        if len(vps) < 2 or len(main) != 1:
            continue
        n = 2
        for v in vps:
            if v is main[0]:
                v.dxf.id = v.dxf.status = 1           # отрисовщик ezdxf выбирает служебный экран по status
            else:
                v.dxf.id = n
                if v.dxf.get("status", 1) > 0:
                    v.dxf.status = n
                n += 1
        try:
            lay.dxf_layout.dxf.viewport_handle = main[0].dxf.handle
        except Exception:                                # noqa: BLE001
            pass


def _fix_unicode(doc) -> None:
    """LibreDWG пишет в DXF русские буквы кодами «U+0412» — AutoCAD их понимает, ezdxf печатает как есть.
    Коды заменяются самими буквами во всех надписях: листы, блоки, атрибуты вставок, размеры, названия листов."""
    import re
    rx = re.compile(r"\\[Uu]\+([0-9A-Fa-f]{4})")

    def dec(t):
        return rx.sub(lambda m: chr(int(m.group(1), 16)), t) if t and "\\U+" in t.upper() else t

    def fix(e, attr):
        if e.dxf.hasattr(attr):
            v = e.dxf.get(attr)
            if isinstance(v, str):
                n = dec(v)
                if n != v:
                    e.dxf.set(attr, n)

    for lay in list(doc.layouts) + list(doc.blocks):
        for e in lay:
            t = e.dxftype()
            if t == "MTEXT":
                n = dec(e.text)
                if n != e.text:
                    e.text = n
            elif t in ("TEXT", "ATTDEF", "ATTRIB"):
                fix(e, "text")
                if t == "ATTDEF":
                    fix(e, "prompt")
            elif t == "DIMENSION":
                fix(e, "text")
            elif t == "INSERT":
                for a in e.attribs:
                    fix(a, "text")
            elif t == "MULTILEADER":
                try:
                    c = e.context.mtext
                    if c is not None and c.default_content:
                        c.default_content = dec(c.default_content)
                except Exception:                        # noqa: BLE001
                    pass
    for lay in doc.layouts:
        n = dec(lay.name)
        if n != lay.name:
            try:
                doc.layouts.rename(lay.name, n)
            except Exception:                            # noqa: BLE001
                pass


def _fix_mtext(doc) -> None:
    """Коды многострочного текста без нуля перед точкой (\\W.9; \\H.5x; \\T.8;) — так пишет AutoCAD,
    а ezdxf их не разбирает и печатает «9;» прямо в надписи."""
    import re
    rx = re.compile(r"\\([WHTQAwhtqa])\.(\d)")
    has_w = re.compile(r"^(\{)?(\\[fF][^;]*;)?\\W")
    widths = {st.dxf.name.lower(): float(st.dxf.get("width", 1) or 1) for st in doc.styles}
    gost = {st.dxf.name.lower() for st in doc.styles if "gost" in (st.dxf.get("font") or "").lower()}
    layouts = list(doc.layouts) + [b for b in doc.blocks]
    for lay in layouts:
        for e in lay.query("MTEXT"):
            t = e.text
            if "\\" in t:
                t = rx.sub(lambda m: "\\" + m.group(1) + "0." + m.group(2), t)
            # коэффициент ширины стиля (GOST Common — 0,9): AutoCAD применяет его и к многострочному тексту,
            # ezdxf — нет; без него слова шире, точки и пробелы между ними прячутся под соседними буквами
            w = widths.get((e.dxf.get("style") or "").lower(), 1.0)
            if abs(w - 1) > 1e-3 and not has_w.match(t):
                t = f"\\W{w:g};" + t
            # в шрифте GOST Common под кодами « » лежат рисунки ¼ ½ (ошибка таблицы шрифта) — кавычки другим шрифтом
            if ("«" in t or "»" in t) and ((e.dxf.get("style") or "").lower() in gost or "gost" in t.lower()):
                t = t.replace("«", "{\\fArial|b0|i0|c204|p34;«}").replace("»", "{\\fArial|b0|i0|c204|p34;»}")
            if t != e.text:
                e.text = t


def _sheet(lay) -> tuple[float, float, list]:
    """Размер листа (мм) и рисуемая область в координатах листа. Если в листе задана бумага — по ней;
    иначе (так бывает у листов, сохранённых без настроек печати) — по рамке: границы содержимого листа,
    приведённые к ближайшему формату ГОСТ."""
    d = lay.dxf_layout.dxf
    W, H = d.get("paper_width", 0) or 0, d.get("paper_height", 0) or 0
    if W > 10 and H > 10:
        left, bottom = d.get("left_margin", 0) or 0, d.get("bottom_margin", 0) or 0
        if d.get("plot_rotation", 0) in (1, 3):
            W, H = H, W
        return W, H, [(-left, -bottom), (W - left, H - bottom)]
    from ezdxf import bbox
    ents = [e for e in lay if not (e.dxftype() == "VIEWPORT" and e.dxf.get("id", 2) == 1)]
    # сначала — рамка без видовых экранов: экран с планом бывает больше рамки, а печатают лист по рамке
    for group in ([e for e in ents if e.dxftype() != "VIEWPORT"], ents):
        ext = bbox.extents(group, fast=True)
        if not ext.has_data:
            continue
        x0, y0 = ext.extmin.x, ext.extmin.y
        w, h = ext.size.x, ext.size.y
        for a, b in FORMATS:
            for fw, fh in ((a, b), (b, a)):
                if abs(w - fw) <= max(3, fw * 0.02) and abs(h - fh) <= max(3, fh * 0.02):
                    cx, cy = x0 + w / 2, y0 + h / 2
                    return fw, fh, [(cx - fw / 2, cy - fh / 2), (cx + fw / 2, cy + fh / 2)]
    ext = bbox.extents(ents, fast=True)
    if not ext.has_data:
        return 420, 297, None
    x0, y0 = ext.extmin.x, ext.extmin.y
    w, h = ext.size.x, ext.size.y
    m = 5
    return w + 2 * m, h + 2 * m, [(x0 - m, y0 - m), (x0 + w + m, y0 + h + m)]


def _speed_up_pdf_backend() -> None:
    """Быстрая запись контуров для отрисовщика ezdxf. Штатно каждый отрезок и каждая кривая идут в PyMuPDF
    по одной через объекты Point/Shape: на чертеже с 200 тыс. кривых — минута, а Shape.finish ещё и склеивает
    весь накопленный текст содержимого (рост квадратичный). Здесь команды PDF собираются строками и пишутся
    в страницу одним потоком; перед картинкой поток сбрасывается, чтобы порядок рисования сохранился."""
    from ezdxf.addons.drawing import pymupdf as mb
    from ezdxf.path import Command
    cls = mb.PyMuPdfRenderBackend
    if getattr(cls, "_dc_fast2", False):
        return

    def num(v: float) -> str:
        t = f"{v:.2f}".rstrip("0").rstrip(".")
        return "0" if t in ("", "-0") else t

    def ops(self) -> list:
        o = self.__dict__.get("_dc_ops")
        if o is None:
            o = self.__dict__["_dc_ops"] = []
        return o

    def xy(self, x: float, y: float) -> str:                       # целые сотые доли пункта (как у AutoCAD)
        return f"{round(x * 100)} {round((self.page_height_in_pt - y) * 100)}"    # PyMuPDF: y вниз, PDF: y вверх

    def path_ops(self, path, close: bool) -> list:
        out, start = [], path.start
        sub = start
        out.append(xy(self, start.x, start.y) + " m")
        for c in path.commands():
            e = c.end
            t = c.type
            if t == Command.MOVE_TO:
                if close:
                    out.append("h")
                out.append(xy(self, e.x, e.y) + " m")
                sub = e
            elif t == Command.LINE_TO:
                out.append(xy(self, e.x, e.y) + " l")
            elif t == Command.CURVE4_TO:
                out.append(f"{xy(self, c.ctrl1.x, c.ctrl1.y)} {xy(self, c.ctrl2.x, c.ctrl2.y)} {xy(self, e.x, e.y)} c")
            elif t == Command.CURVE3_TO:                                 # квадратичная → кубическая
                q = c.ctrl
                c1x, c1y = start.x + (q.x - start.x) * 2 / 3, start.y + (q.y - start.y) * 2 / 3
                c2x, c2y = e.x + (q.x - e.x) * 2 / 3, e.y + (q.y - e.y) * 2 / 3
                out.append(f"{xy(self, c1x, c1y)} {xy(self, c2x, c2y)} {xy(self, e.x, e.y)} c")
            start = e
        if close:
            out.append("h")
        return out

    # Обводки одного цвета и толщины, идущие подряд, — один контур и одна команда S (до 600 частей):
    # просмотрщику это в десятки раз меньше работы, чем отдельный контур на каждый отрезок.
    # Заливки не объединяются (чёт-нечет внутри одной заливки изменил бы рисунок), перед ними обводка закрывается.
    def end_stroke(self) -> None:
        body = self.__dict__.get("_dc_body")
        if body:
            ops(self).append("\n".join(body) + "\nS")
            body.clear()
            self.__dict__["_dc_parts"] = 0

    def stroke(self, body: list, properties) -> None:
        r, g, b = self.resolve_color(properties.color)
        w = self.resolve_stroke_width(properties.lineweight)
        st = (num(r), num(g), num(b), str(max(1, round(w * 100))))
        d = self.__dict__
        if d.get("_dc_cur") != st or d.get("_dc_parts", 0) >= 600:
            end_stroke(self)
            if d.get("_dc_cur") != st:
                ops(self).append(f"{st[0]} {st[1]} {st[2]} RG {st[3]} w")
                d["_dc_cur"] = st
        d.setdefault("_dc_body", []).extend(body)
        d["_dc_parts"] = d.get("_dc_parts", 0) + 1

    def fill(self, body: list, properties) -> None:
        end_stroke(self)
        r, g, b = self.resolve_color(properties.color)
        c = f"{num(r)} {num(g)} {num(b)}"
        if self.__dict__.get("_dc_fill") != c:
            ops(self).append(c + " rg")
            self.__dict__["_dc_fill"] = c
        ops(self).append("\n".join(body) + "\nf*")

    def flush(self) -> None:
        end_stroke(self)
        o = self.__dict__.get("_dc_ops")
        if not o:
            return
        self.__dict__["_dc_cur"] = self.__dict__["_dc_fill"] = None   # состояние графики после Q сброшено
        o.insert(0, "1 J 1 j 0.01 0 0 0.01 0 0 cm")
        doc = self.page.parent
        x = doc.get_new_xref()
        doc.update_object(x, "<<>>")
        doc.update_stream(x, ("q\n" + "\n".join(o) + "\nQ").encode("latin-1"))
        t, v = doc.xref_get_key(self.page.xref, "Contents")
        arr = f"[{v} {x} 0 R]" if t == "xref" else (v[:-1] + f" {x} 0 R]" if t == "array" else f"[{x} 0 R]")
        doc.xref_set_key(self.page.xref, "Contents", arr)
        o.clear()

    def draw_point(self, pos, properties):
        stroke(self, [xy(self, pos.x, pos.y) + " m", xy(self, pos.x, pos.y) + " l"], properties)

    def draw_line(self, start, end, properties):
        stroke(self, [xy(self, start.x, start.y) + " m", xy(self, end.x, end.y) + " l"], properties)

    def draw_solid_lines(self, lines, properties):
        body = []
        for a_, b_ in lines:
            body += [xy(self, a_.x, a_.y) + " m", xy(self, b_.x, b_.y) + " l"]
        if body:
            stroke(self, body, properties)

    def draw_path(self, path, properties):
        if len(path):
            stroke(self, path_ops(self, path, False), properties)

    def draw_filled_paths(self, paths, properties):
        body = []
        for pth in paths:
            body += path_ops(self, pth, True)
        if body:
            fill(self, body, properties)

    def draw_filled_polygon(self, points, properties):
        v = points.to_list()
        if len(v) < 3:
            return
        body = [xy(self, v[0][0], v[0][1]) + " m"] + [xy(self, q[0], q[1]) + " l" for q in v[1:]] + ["h"]
        fill(self, body, properties)

    orig_image, orig_finalize = cls.draw_image, cls.finalize

    def draw_image(self, image_data, properties):
        flush(self)
        orig_image(self, image_data, properties)

    def finalize(self):
        flush(self)
        orig_finalize(self)

    for name, fn in (("draw_point", draw_point), ("draw_line", draw_line), ("draw_solid_lines", draw_solid_lines),
                     ("draw_path", draw_path), ("draw_filled_paths", draw_filled_paths),
                     ("draw_filled_polygon", draw_filled_polygon), ("draw_image", draw_image), ("finalize", finalize)):
        setattr(cls, name, fn)
    cls._dc_fast2 = True


def _text_as_text() -> None:
    """Надписи чертежа — настоящим текстом PDF (шрифт чертежа встраивается), а не контурами букв:
    текст можно искать, выделять и править инструментами программы, а страница рисуется в разы быстрее
    (контуры букв — сотни тысяч кривых). Отрисовщик ezdxf передаёт строку, матрицу (поворот, сжатие,
    наклон, положение) и высоту прописных — их же использует запись. Подпись запоминается вместе с матрицей
    видового экрана; то, что вне экрана, не попадает на лист. Однолинейные шрифты (SHX) и строки, шрифт
    которых не найден, рисуются как прежде — линиями."""
    from ezdxf.addons.drawing import pipeline as pl
    from ezdxf.addons.drawing import recorder
    from ezdxf.addons.drawing.pipeline import prepare_string_for_rendering
    from ezdxf.fonts import fonts
    from ezdxf.math import Vec2
    cls = pl.RenderPipeline2d
    if getattr(cls, "_dc_text", False):
        return
    orig_text = cls.draw_text
    orig_transform = recorder.Player.transform

    def player_transform(self, m):                       # матрица «лист → страница» для записи надписей
        recorder.Player._dc_last_m = m
        return orig_transform(self, m)

    def draw_text(self, text, transform, properties, cap_height, dxftype="TEXT"):
        sink = getattr(self, "_dc_texts", None)
        if sink is None or not text.strip():
            return orig_text(self, text, transform, properties, cap_height, dxftype)
        try:
            face = properties.font or self.default_font_face
            font = self.text_engine.get_font(face)
            gc = font.glyph_cache
            if font.font_render_type != fonts.FontRenderType.OUTLINE or not hasattr(gc, "font"):
                return orig_text(self, text, transform, properties, cap_height, dxftype)
            path = str(fonts.font_manager._font_cache.get(font.name, fonts.font_manager.fallback_font_name()).file_path)
            m = transform
            portal = self.clipping_portal
            if portal.is_active:                         # надпись в видовом экране: в координаты листа и по рамке экрана
                p0 = Vec2(transform.transform((0, 0, 0)))
                if portal.clip_point(p0) is None:
                    return
                for st in portal._stages[::-1]:
                    if st.transform is not None:
                        m = m @ st.transform
            k = cap_height / gc.font_measurements.cap_height
            sink.append((prepare_string_for_rendering(text, dxftype), m, path, k * gc.font["head"].unitsPerEm,
                         -gc.font_measurements.baseline * k, self.get_backend_properties(properties).color))
        except Exception:                                # noqa: BLE001 — что-то необычное: как прежде, линиями
            return orig_text(self, text, transform, properties, cap_height, dxftype)

    cls.draw_text = draw_text
    recorder.Player.transform = player_transform
    cls._dc_text = True


_FONTS: dict = {}
TEXT_K = 10


def _font(path: str):
    f = _FONTS.get(path)
    if f is None:
        try:
            f = pymupdf.Font(fontfile=path)
        except Exception:                                # noqa: BLE001
            f = pymupdf.Font("helv")
        _FONTS[path] = f
    return f


def _write_texts(page: pymupdf.Page, texts: list, m) -> int:
    """Надписи (из _text_as_text) → текст на странице. Строки с одинаковым поворотом, сжатием и цветом
    пишутся одним блоком: позиция пересчитывается в «неповёрнутую» систему, общий поворот — одной матрицей."""
    if not texts:
        return 0
    fallback = r"C:\Windows\Fonts\arial.ttf" if os.path.exists(r"C:\Windows\Fonts\arial.ttf") else ""
    groups: dict = {}
    for text, tm, path, size, base, color in texts:
        full = tm @ m
        o = full.transform((0, base, 0))
        px = full.transform_direction((size, 0, 0))
        py = full.transform_direction((0, size, 0))
        fs = math.hypot(py.x, py.y)
        if fs < 0.3:                                     # меньше 0,3 pt — не читается и не нужен
            continue
        a, b, c, d = px.x / fs, px.y / fs, -py.x / fs, -py.y / fs
        key = (round(a, 4), round(b, 4), round(c, 4), round(d, 4), color)
        groups.setdefault(key, []).append((text, o, path, fs))
    n = 0
    for (a, b, c, d, color), items in groups.items():
        # кегль ×10 в уменьшенной в 10 раз системе (как пишет AutoCAD): просмотрщик (pdf.js/Chrome) рисует буквы
        # крупным кеглем и уменьшает — без подгонки к пикселям, из-за которой мелкий текст шёл с «дырками» внутри слов
        mat = pymupdf.Matrix(a / TEXT_K, b / TEXT_K, c / TEXT_K, d / TEXT_K, 0, 0)
        if abs(mat.a * mat.d - mat.b * mat.c) < 1e-9:
            continue
        inv = ~mat
        tw = pymupdf.TextWriter(page.rect)
        for text, o, path, fs in items:
            pos = pymupdf.Point(o.x, o.y) * inv
            font = _font(path)
            run, run_font = "", None
            for ch in text:                              # знаков нет в шрифте чертежа — Arial
                f = font if (font.has_glyph(ord(ch)) or ch == " " or not fallback) else _font(fallback)
                if f is not run_font and run:
                    pos = tw.append(pos, run, font=run_font, fontsize=fs * TEXT_K)[1]
                    run = ""
                run_font = f
                run += ch
            if run:
                tw.append(pos, run, font=run_font, fontsize=fs * TEXT_K)
            n += 1
        col = color.lstrip("#")
        rgb = tuple(int(col[i:i + 2], 16) / 255 for i in (0, 2, 4)) if len(col) >= 6 else (0, 0, 0)
        tw.write_text(page, color=rgb, morph=(pymupdf.Point(0, 0), mat))
    return n


def _fix_tounicode(doc: pymupdf.Document) -> None:
    """Пробел и дефис в шрифтах (Arial, GOST) делят глиф с неразрывным пробелом и мягким переносом;
    таблица ToUnicode, построенная MuPDF, выбирает вторые — «Л-41» при поиске и правке читалось бы как
    «Л­41». Возвращаются обычные знаки (как edits.finalize_fonts для шрифтов правок)."""
    import re
    done = set()
    for page in doc:
        for f in page.get_fonts():
            if f[2] != "Type0" or f[0] in done:
                continue
            done.add(f[0])
            k, v = doc.xref_get_key(f[0], "ToUnicode")
            if k != "xref":
                continue
            tu = int(v.split()[0])
            t = doc.xref_stream(tu).decode("latin-1")
            t2 = re.sub(r"(?im)<00a0>", "<0020>", t)
            t2 = re.sub(r"(?im)<(00ad|2010)>", "<002d>", t2)          # GOST: дефис — глиф «‐» (U+2010)
            if t2 != t:
                doc.update_stream(tu, t2.encode("latin-1"))


def _has_content(lay) -> bool:
    return any(e.dxftype() != "VIEWPORT" or e.dxf.get("id", 2) > 1 for e in lay)


def cad_to_pdf(src: str, out: str, progress: Progress = None) -> dict:
    """Листы чертежа → страницы PDF. Возвращает {"pages", "names"} (названия листов станут закладками)."""
    from ezdxf.addons.drawing import Frontend, RenderContext, config, layout
    from ezdxf.addons.drawing import pymupdf as mbackend
    _speed_up_pdf_backend()
    _text_as_text()
    # вставки блоков рисуются через копии объектов; xdata/appdata (у чертежей из Revit — у каждой линии)
    # для рисования не нужны, а их глубокое копирование занимало половину времени
    from ezdxf.entities import copy as ecopy
    ecopy.default_copy.settings = ecopy.CopySettings(copy_extension_dict=False, copy_xdata=False, copy_appdata=False,
                                                     copy_proxy_graphic=False, set_source_of_copy=False)
    from ezdxf.addons.drawing import recorder
    p = Path(src)
    # ход открытия: 0–10 — чтение файла, 10–100 — листы (разбор объектов и запись страницы)
    say = progress or (lambda *_a: None)
    with tempfile.TemporaryDirectory(prefix="docconv_cad_") as tmp:
        if p.suffix.lower() == ".dxf":
            dxf = str(p)
        else:
            say(1, 100, L("Чтение чертежа DWG…"))
            dxf = dwg_to_dxf(str(p), str(Path(tmp) / "drawing.dxf"))
        say(5, 100, L("Разбор чертежа…"))
        doc = _read_dxf(dxf)
    doc.filename = str(p)                                # относительные пути картинок — от папки чертежа
    _fix_unicode(doc)
    _fix_viewports(doc)
    _fix_mtext(doc)
    _resolve_images(doc, p.parent)
    cfg = config.Configuration(background_policy=config.BackgroundPolicy.WHITE,
                               color_policy=config.ColorPolicy.COLOR,
                               lineweight_policy=config.LineweightPolicy.ABSOLUTE,
                               min_lineweight=0.1,
                               image_policy=config.ImagePolicy.DISPLAY)
    sheets = [lay for lay in doc.layouts if not lay.is_modelspace and _has_content(lay)]
    sheets.sort(key=lambda lay: lay.dxf_layout.dxf.get("taborder", 0))
    targets = sheets or [doc.modelspace()]
    res = pymupdf.open()
    names = []
    memo: dict = {}

    def weight(objs, depth=0) -> int:                    # сколько объектов нарисуется: вставки — с содержимым блоков
        w = 0
        for e in objs:
            if e.dxftype() == "INSERT" and depth < 8:
                name = e.dxf.name
                if name not in memo:
                    memo[name] = 1
                    blk = doc.blocks.get(name)
                    memo[name] = max(1, weight(blk, depth + 1)) if blk is not None else 1
                w += memo[name]
            else:
                w += 1
        return w
    n_msp = weight(doc.modelspace()) if progress else 0
    span = 90 / len(targets)
    for k, lay in enumerate(targets):
        base = 10 + k * span
        title = L("Модель") if lay.is_modelspace else lay.name
        label = L("Лист «{}» ({} из {}): объекты", title, k + 1, len(targets))
        ctx = RenderContext(doc)
        ctx.set_current_layout(lay)
        backend = mbackend.PyMuPdfBackend()
        fe = Frontend(ctx, backend, config=cfg)
        texts: list = []
        fe.pipeline._dc_texts = texts
        if progress:                                     # объекты листа и экранов в нём — полоса хода движется
            vps = sum(1 for v in lay.query("VIEWPORT") if v.dxf.get("status", 0) > 1) if not lay.is_modelspace else 0
            total = max(1, weight(lay) + vps * n_msp)
            seen = [0]
            orig = fe.draw_entity

            def counted(entity, properties, _o=orig):
                seen[0] += 1
                if seen[0] % 1000 == 0:
                    progress(int(base + span * 0.7 * min(1.0, seen[0] / total)), 100, label)
                return _o(entity, properties)
            fe.draw_entity = counted
            progress(int(base), 100, label)
        fe.draw_layout(lay, finalize=True)
        say(int(base + span * 0.7), 100, L("Лист «{}» ({} из {}): запись страницы", title, k + 1, len(targets)))
        box = None
        if lay.is_modelspace:
            page = layout.Page(420, 297, layout.Units.mm, margins=layout.Margins.all(10))    # модель — на A3, вписать
            settings = layout.Settings(fit_page=True)
        else:
            w, h, box = _sheet(lay)
            page = layout.Page(w, h, layout.Units.mm)
            settings = layout.Settings(fit_page=False, scale=1)
        try:
            from ezdxf.math import BoundingBox2d
            data = backend.get_pdf_bytes(page, settings=settings, render_box=BoundingBox2d(box) if box else None)
        except Exception:                                # noqa: BLE001 — лист без размеров бумаги: вписать в A3
            data = backend.get_pdf_bytes(layout.Page(420, 297, layout.Units.mm, margins=layout.Margins.all(10)),
                                         settings=layout.Settings(fit_page=True))
        one = pymupdf.open(stream=data, filetype="pdf")
        _write_texts(one[0], texts, recorder.Player._dc_last_m)
        res.insert_pdf(one)
        one.close()
        names.append(L("Модель") if lay.is_modelspace else lay.name)
    res.set_toc([[1, n, i + 1] for i, n in enumerate(names)])
    try:
        res.subset_fonts()                               # из шрифтов чертежа — только нужные буквы
    except Exception:                                    # noqa: BLE001
        pass
    _fix_tounicode(res)
    res.save(out, garbage=3, deflate=True)
    res.close()
    return {"pages": len(names), "names": names}


# ====================================================================== PDF → DXF/DWG
def _hex(c) -> Optional[int]:
    if c is None:
        return None
    r, g, b = (max(0, min(255, int(round(v * 255)))) for v in c[:3])
    return (r << 16) | (g << 8) | b


_caps: dict[str, float] = {}


def _cap_ratio(span) -> float:
    """Высота прописных букв шрифта в долях кегля (Times ≈ 0,66, Arial ≈ 0,72)."""
    from .edits import font_file
    try:
        path = font_file(span["font"], bool(span["flags"] & 16), bool(span["flags"] & 2))[0]
    except Exception:                                    # noqa: BLE001
        return 0.7
    if path not in _caps:
        try:
            from fontTools.ttLib import TTFont
            f = TTFont(path, fontNumber=0, lazy=True)
            cap = getattr(f["OS/2"], "sCapHeight", 0) or 0.7 * f["head"].unitsPerEm
            _caps[path] = cap / f["head"].unitsPerEm
        except Exception:                                # noqa: BLE001
            _caps[path] = 0.7
    return _caps[path]


def _image_png(doc: pymupdf.Document, xref: int) -> tuple[bytes, tuple[int, int]]:
    """PNG картинки PDF с прозрачностью (SMask и маска-трафарет /Mask), как при экспорте в Word."""
    from ..docx_writer import _plain, _stencil_png, pixmap_png
    pix = pymupdf.Pixmap(doc, xref)
    if doc.xref_get_key(xref, "ImageMask")[1] == "true":
        raise ValueError("трафарет: цвет заливки не известен — область берётся с отрисованной страницы")
    smask = doc.xref_get_key(xref, "SMask")
    stencil = doc.xref_get_key(xref, "Mask")
    if smask[0] == "xref":
        mask = pymupdf.Pixmap(doc, int(smask[1].split()[0]))
        if pix.alpha:
            pix = pymupdf.Pixmap(pix, 0)
        if not _plain(pix):
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        pix = pymupdf.Pixmap(pix, mask)
    elif stencil[0] == "xref":
        return _stencil_png(doc, pix, int(stencil[1].split()[0])), (pix.width, pix.height)
    return pixmap_png(pix), (pix.width, pix.height)


def pdf_to_cad(src: str, out: str, progress: Progress = None) -> dict:
    """Каждая страница PDF — лист (Layout) DXF/DWG в мм: линии и кривые — полилинии, заливки — штриховки,
    текст — однострочный текст шрифтом Arial, картинки — растровые изображения в папке рядом с файлом."""
    import ezdxf
    from ezdxf import colors as ezcolors
    outp = Path(out)
    fmt = outp.suffix.lower()
    doc = ezdxf.new("R2018", setup=False, units=4)
    doc.styles.add("ARIAL", font="arial.ttf")
    styles: dict[str, str] = {}

    def style_for(span) -> str:
        from .edits import font_file
        try:
            path = font_file(span["font"], bool(span["flags"] & 16), bool(span["flags"] & 2))[0]
        except Exception:                                # noqa: BLE001
            return "ARIAL"
        name = Path(path).stem.upper()
        if name not in styles:
            styles[name] = name
            if name not in doc.styles:
                doc.styles.add(name, font=Path(path).name)
        return name
    src_doc = pymupdf.open(src)
    img_dir = outp.with_name(outp.stem + "_images")
    n_img = 0
    first = None
    for i, page in enumerate(src_doc):
        if progress and i % 2 == 0:
            progress(i, src_doc.page_count, L("Листы чертежа"))
        W, H = page.rect.width * PT_MM, page.rect.height * PT_MM
        name = f"{L('Лист')} {i + 1}"
        lay = doc.layouts.new(name)
        lay.page_setup(size=(W, H), margins=(0, 0, 0, 0), units="mm")
        first = first or name
        m = page.rotation_matrix if page.rotation else pymupdf.Matrix(1, 1)

        def P(x, y, m=(m.a, m.b, m.c, m.d, m.e, m.f), H=H):    # арифметикой: на сотнях тысяч точек — секунды
            qx, qy = m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]
            return (qx * PT_MM, H - qy * PT_MM)                   # PDF: y вниз, DXF: y вверх

        for d in page.get_drawings():
            stroke, fill = _hex(d.get("color")), _hex(d.get("fill"))
            width = max(0.0, float(d.get("width") or 0) * PT_MM)
            polys, cur = [], []
            for it in d["items"]:
                op = it[0]
                if op == "l":
                    a, b = P(*it[1]), P(*it[2])
                    if cur and math.dist(cur[-1], a) < 1e-6:
                        cur.append(b)
                    else:
                        if len(cur) > 1:
                            polys.append(cur)
                        cur = [a, b]
                elif op == "c":
                    a, c1, c2, b = (P(*pt) for pt in it[1:5])
                    seg = [a] + [(((1 - s) ** 3) * a[0] + 3 * ((1 - s) ** 2) * s * c1[0] + 3 * (1 - s) * s * s * c2[0] + s ** 3 * b[0],
                                  ((1 - s) ** 3) * a[1] + 3 * ((1 - s) ** 2) * s * c1[1] + 3 * (1 - s) * s * s * c2[1] + s ** 3 * b[1])
                                 for s in (k / 8 for k in range(1, 9))]
                    if cur and math.dist(cur[-1], seg[0]) < 1e-6:
                        cur += seg[1:]
                    else:
                        if len(cur) > 1:
                            polys.append(cur)
                        cur = seg
                elif op == "re":
                    r = it[1]
                    if len(cur) > 1:
                        polys.append(cur)
                    cur = []
                    polys.append([P(r.x0, r.y0), P(r.x1, r.y0), P(r.x1, r.y1), P(r.x0, r.y1), P(r.x0, r.y0)])
                elif op == "qu":
                    q = it[1]
                    if len(cur) > 1:
                        polys.append(cur)
                    cur = []
                    polys.append([P(*q.ul), P(*q.ur), P(*q.lr), P(*q.ll), P(*q.ul)])
            if len(cur) > 1:
                polys.append(cur)
            if d.get("closePath"):
                polys = [pl + [pl[0]] if math.dist(pl[0], pl[-1]) > 1e-6 else pl for pl in polys]
            if fill is not None and polys:
                h = lay.add_hatch(dxfattribs={"layer": "FILL"})
                h.set_solid_fill(rgb=ezcolors.int2rgb(fill))
                for pl in polys:
                    if len(pl) > 2:
                        h.paths.add_polyline_path(pl, is_closed=True)
                if d.get("fill_opacity") is not None and d["fill_opacity"] < 1:
                    h.transparency = 1 - float(d["fill_opacity"])
            if stroke is not None and d["type"] in ("s", "fs"):
                for pl in polys:
                    e = lay.add_lwpolyline(pl, dxfattribs={"layer": "LINES", "const_width": 0})
                    e.rgb = ezcolors.int2rgb(stroke)
                    e.dxf.lineweight = max(0, min(211, int(round(width * 100))))
        for b in page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)["blocks"]:
            if b.get("type") != 0:
                continue
            for line in b["lines"]:
                dx, dy = line["dir"]
                ang = -math.degrees(math.atan2(dy, dx))
                for sp in line["spans"]:
                    txt = sp["text"].replace(chr(0xA0), " ").replace(chr(0xAD), "-")
                    if not txt.strip():
                        continue
                    o = P(*sp["origin"])
                    hgt = sp["size"] * PT_MM * _cap_ratio(sp)       # высота текста в САПР — высота прописных
                    e = lay.add_text(txt, height=max(0.5, hgt), rotation=ang + (-page.rotation), dxfattribs={"style": style_for(sp), "layer": "TEXT"})
                    e.dxf.insert = o
                    # ширина строки как в PDF (выключка по ширине, другой шрифт на месте отсутствующего)
                    try:
                        from .edits import font_file, text_width
                        nat = text_width(txt, font_file(sp["font"], bool(sp["flags"] & 16), bool(sp["flags"] & 2))[0], sp["size"])
                        bw = math.hypot(sp["bbox"][2] - sp["bbox"][0], 0) if abs(dy) < 0.01 else math.hypot(*(sp["bbox"][k + 2] - sp["bbox"][k] for k in (0, 1)))
                        if nat > 1 and abs(dy) < 0.01:
                            f = bw / nat
                            if 0.6 < f < 1.6 and abs(f - 1) > 0.01:
                                e.dxf.width = round(f, 3)
                    except Exception:                    # noqa: BLE001 — ширина по умолчанию
                        pass
                    col = sp.get("color", 0)
                    if col:
                        e.rgb = ezcolors.int2rgb(col)
        for info in page.get_image_info(xrefs=True):
            bb = pymupdf.Rect(info["bbox"])
            if bb.is_empty or info.get("xref", 0) <= 0:
                continue
            try:
                png, size = _image_png(src_doc, info["xref"])
                img_dir.mkdir(parents=True, exist_ok=True)
                n_img += 1
                f = img_dir / f"img{n_img:04d}.png"
                f.write_bytes(png)
                pix = type("P", (), {"width": size[0], "height": size[1]})
            except Exception:                            # noqa: BLE001 — нечитаемая картинка: отрисовать область
                try:
                    pix = page.get_pixmap(clip=bb, dpi=200)
                    img_dir.mkdir(parents=True, exist_ok=True)
                    n_img += 1
                    f = img_dir / f"img{n_img:04d}.png"
                    pix.save(str(f))
                except Exception:                        # noqa: BLE001
                    continue
            r = (bb * m).normalize() if page.rotation else bb
            x0, y1 = r.x0 * PT_MM, H - r.y0 * PT_MM
            y0 = H - r.y1 * PT_MM
            idef = doc.add_image_def(filename=os.path.relpath(f, outp.parent), size_in_pixel=(pix.width, pix.height))
            im = lay.add_image(idef, insert=(x0, y0), size_in_units=(r.width * PT_MM, r.height * PT_MM), rotation=0)
            im.dxf.flags = im.dxf.flags | im.USE_TRANSPARENCY | im.SHOW_IMAGE   # прозрачный фон PNG — и в AutoCAD
    src_doc.close()
    # пустой «Лист1» по умолчанию убираем, первым открывается первый лист документа
    for name in ("Layout1", "Лист1"):
        if name in doc.layouts and len(doc.layouts) > 2 and name != first:
            try:
                doc.layouts.delete(name)
            except Exception:                            # noqa: BLE001
                pass
    if first:
        doc.layouts.set_active_layout(first)
    if fmt == ".dwg":
        with tempfile.TemporaryDirectory(prefix="docconv_dxf_") as tmp:
            dxf = Path(tmp) / "drawing.dxf"
            doc.saveas(dxf)
            dxf_to_dwg(str(dxf), str(outp))
    else:
        doc.saveas(outp)
    return {"path": str(outp), "sheets": len(doc.layouts) - 1, "images": n_img,
            "images_dir": str(img_dir) if n_img else None}
