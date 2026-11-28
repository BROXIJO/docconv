"""Страницы как единая сущность: сборка документа из ссылок на страницы, импорт, разбиение.

Документ в редакторе — список ссылок на страницы:
  {"kind": "pdf", "src": "C:/…/a.pdf", "index": 0, "rotate": 90}
  {"kind": "blank", "width": 595, "height": 842}
  {"kind": "separator", "width": 595, "height": 842, "title": "Раздел 2"}
Перестановки, повороты, удаление, дублирование и объединение файлов меняют только этот список;
итоговый PDF собирается одной операцией — непрерывные участки одного файла копируются блоком.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Callable, Iterable, Optional

import pymupdf
from .i18n import t as L

from ..paths import user_data

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".jxr", ".jpx"}
OFFICE_EXT = {".docx", ".doc", ".xlsx", ".xls", ".odt", ".ods", ".rtf", ".pptx", ".ppt", ".odp", ".txt"}
A4 = (595.28, 841.89)
Progress = Optional[Callable[[int, int, str], None]]


# ====================================================================== сведения о файле
def info(path: str) -> dict:
    doc = pymupdf.open(path)
    first = doc[0].rect if doc.page_count else pymupdf.Rect(0, 0, *A4)
    # размеры всех страниц с учётом их собственного поворота (для раскладки миниатюр без отрисовки)
    sizes = [[round(p.rect.width, 2), round(p.rect.height, 2)] for p in doc]
    res = {
        "path": str(path), "pages": doc.page_count, "size": os.path.getsize(path),
        "encrypted": doc.needs_pass, "width": first.width, "height": first.height, "sizes": sizes,
        "toc": [[lvl, title, page - 1] for lvl, title, page in doc.get_toc(simple=True)],
        "title": (doc.metadata or {}).get("title") or Path(path).stem,
        "sigflags": doc.get_sigflags() if doc.is_pdf else -1,       # >0 — в файле есть цифровые подписи
    }
    doc.close()
    return res


# ====================================================================== импорт
def _cache_dir() -> Path:
    d = user_data() / "import_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


# версия преобразования в PDF: меняется, когда меняется отрисовка (чертежи, Office), — старый кэш не используется
CONVERT_VERSION = "2.0.3-cad7"


def _cache_key(path: Path) -> str:
    st = path.stat()
    return hashlib.sha1(f"{CONVERT_VERSION}|{path.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]


def import_file(path: str, progress: Progress = None) -> dict:
    """Любой поддерживаемый файл → PDF (для изображений и Office — через кэш)."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".pdf":
        return {**info(str(p)), "source": str(p), "converted": False}
    out = _cache_dir() / f"{p.stem[:40]}-{_cache_key(p)}.pdf"
    if not out.exists():
        if ext in IMAGE_EXT:
            img = pymupdf.open(str(p))                     # многостраничный TIFF — несколько страниц
            pdf = pymupdf.open()
            for i, page in enumerate(img):
                r = page.rect
                # размер страницы — по физическому размеру изображения (dpi), иначе вписать в A4
                one = pymupdf.open(stream=img.convert_to_pdf(from_page=i, to_page=i), filetype="pdf")
                w, h = one[0].rect.width, one[0].rect.height
                if w > 1600 or h > 1600 or w < 50:
                    k = min(A4[0] / w, A4[1] / h) if w < h else min(A4[1] / w, A4[0] / h)
                    w, h = w * k, h * k
                np = pdf.new_page(width=w, height=h)
                np.show_pdf_page(np.rect, one, 0)
            pdf.save(out, garbage=3, deflate=True)
        elif ext in (".dwg", ".dxf"):                  # чертёж AutoCAD: каждый лист — страница своего формата
            from .cad import cad_to_pdf
            if progress:
                progress(0, 1, L("Листы чертежа"))
            tmp_out = out.with_suffix(".part.pdf")
            cad_to_pdf(str(p), str(tmp_out), progress)
            os.replace(tmp_out, out)
        elif ext in OFFICE_EXT:
            from ..verify import render_to_pdf
            if progress:
                progress(0, 1, L("Преобразование {} через LibreOffice…", p.name))
            with tempfile.TemporaryDirectory() as tmp:
                shutil.copy2(render_to_pdf(p, Path(tmp)), out)
        else:
            raise ValueError(f"Неподдерживаемый формат: {p.suffix or 'без расширения'}")
    return {**info(str(out)), "source": str(p), "converted": True, "title": p.stem}


# ====================================================================== сборка
def _runs(pages: list[dict]):
    """Группирует подряд идущие страницы одного файла с одинаковым поворотом."""
    run = None
    for pg in pages:
        if pg.get("kind", "pdf") == "pdf":
            key = (pg["src"], int(pg.get("rotate", 0)) % 360)
            if run and run[0] == key and pg["index"] == run[2] + 1:
                run[2] = pg["index"]
                continue
            if run:
                yield ("pdf", run)
            run = [key, pg["index"], pg["index"]]
        else:
            if run:
                yield ("pdf", run)
                run = None
            yield (pg["kind"], pg)
    if run:
        yield ("pdf", run)


def _separator(page: pymupdf.Page, title: str):
    r = page.rect
    page.draw_rect(pymupdf.Rect(r.x0 + 40, r.height / 2 - 1, r.x1 - 40, r.height / 2 + 1),
                   color=None, fill=(0.18, 0.42, 1.0))
    if title:
        font = _font()
        page.insert_textbox(pymupdf.Rect(40, r.height / 2 - 70, r.width - 40, r.height / 2 - 10), title,
                            fontsize=26, fontname="F0" if font else "helv", fontfile=font, align=1)


def _font() -> Optional[str]:
    f = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arial.ttf"
    return str(f) if f.exists() else None


def assemble(pages: list[dict], out: str, toc: Optional[list] = None, toc_page: bool = False,
             progress: Progress = None, linearize: bool = False, marks: Optional[dict] = None,
             sanitize: Optional[dict] = None, title: str = "", layers: Optional[dict] = None,
             output: bool = False) -> dict:
    """Собирает PDF из ссылок на страницы. Закладки исходных файлов переносятся на новые номера.
    marks — оформление (водяной знак, колонтитулы, номера, Bates; см. marks.py);
    sanitize — удаление скрытых данных: {"metadata", "attachments", "javascript"} (bool)."""
    t0 = time.time()
    if output:                                        # печать и экспорт: без правок «не печатать»
        from .edits import noprint
        pages = [{**p, "edits": [e for e in p["edits"] if not noprint(e)]} if p.get("edits") else p for p in pages]
    total = len(pages)
    # сохранение поверх исходного файла: сначала снимок исходника (он открыт в редакторе и в истории отмены)
    remap = {}
    out_abs = os.path.normcase(os.path.abspath(out))
    for p in pages:
        s = p.get("src")
        if s and s not in remap and os.path.normcase(os.path.abspath(s)) == out_abs and os.path.exists(s):
            snap_dir = user_data() / "snapshots"
            snap_dir.mkdir(parents=True, exist_ok=True)
            snap = snap_dir / f"{Path(s).stem[:40]}-{int(time.time() * 1000)}.pdf"
            shutil.copy2(s, snap)
            remap[s] = str(snap)
    if remap:
        pages = [{**p, "src": remap.get(p.get("src"), p.get("src"))} for p in pages]
    refs = [p for p in pages if p.get("kind", "pdf") == "pdf"]
    sources = list(dict.fromkeys(p["src"] for p in refs))
    opened: dict[str, pymupdf.Document] = {s: pymupdf.open(s) for s in sources}

    # 1) «склад»: все использованные страницы всех файлов — блоками по возрастанию номеров.
    #    Один файл — берём его целиком (лишние страницы уберёт перестановка).
    if len(sources) == 1:
        dst = pymupdf.open(sources[0])
        pos = {(sources[0], i): i for i in range(dst.page_count)}
    else:
        dst = pymupdf.open()
        pos = {}
        for s in sources:
            used = sorted({p["index"] for p in refs if p["src"] == s})
            for a, b in _contiguous(used):
                start = dst.page_count
                dst.insert_pdf(opened[s], from_page=a, to_page=b, links=True, annots=True, final=False)
                for k in range(b - a + 1):
                    pos[(s, a + k)] = start + k
            if progress:
                progress(dst.page_count, total, L("Сбор страниц из файлов"))
    # 2) одна перестановка: первые вхождения в нужном порядке (быстро даже для тысяч страниц)
    first_keys = list(dict.fromkeys((p["src"], p["index"]) for p in refs))
    dst.select([pos[k] for k in first_keys])
    # 3) дубли (полные копии — независимый поворот), пустые страницы и разделители на свои места
    newpos: dict[tuple, int] = {}                    # (файл, страница) → номер в результате (первое вхождение)
    for k, pg_ in enumerate(pages):
        kind = pg_.get("kind", "pdf")
        if kind == "pdf":
            key = (pg_["src"], pg_["index"])
            at = k if k < dst.page_count else -1          # в конец — только через -1
            if key in newpos:
                dst.fullcopy_page(newpos[key], to=at)
            else:
                newpos[key] = k
        else:
            w, h = float(pg_.get("width", A4[0])), float(pg_.get("height", A4[1]))
            np_ = dst.new_page(pno=k if k < dst.page_count else -1, width=w, height=h)
            if kind == "separator":
                _separator(np_, pg_.get("title", ""))
    # select() теряет список полей формы (/AcroForm /Fields) — поля оставались бы «сиротами»
    if any(_has_fields(d) for d in opened.values()):
        _rebuild_fields(dst, opened[sources[0]] if len(sources) == 1 else None)
    # 4) правки содержимого (текст, объекты, аннотации) — до поворота, в системе исходной страницы
    redacted = []                                     # [(номер страницы, сведения о сокрытии)]
    title = title or Path(out).stem
    inserted = bool(marks) or any(e.get("type") in ("text", "textedit", "ocr") for p in pages for e in p.get("edits") or ())
    if inserted:                                      # урезанные копии шрифтов — до вставки текста
        from .edits import collect_chars, prepare_fonts
        prepare_fonts(collect_chars(pages, marks, title))
    if any(pg_.get("edits") for pg_ in pages):
        from .edits import apply_edits
        for k, pg_ in enumerate(pages):
            if pg_.get("edits"):
                info = apply_edits(dst[k], pg_["edits"])
                if info.get("areas"):
                    redacted.append((k, info))
            if progress and k % 50 == 0:
                progress(k, total, L("Применение правок"))
    if layers:                                        # видимость и блокировка слоёв (OCG) по именам
        from .extra import apply_layers
        apply_layers(dst, layers)
    for k, pg_ in enumerate(pages):
        rot = int(pg_.get("rotate", 0)) % 360
        if rot:
            p = dst[k]
            p.set_rotation((p.rotation + rot) % 360)
    if progress:
        progress(total, total, L("Сборка страниц"))
    # закладки: явно переданные или перенесённые из исходных файлов
    if toc is None:
        toc = []
        for src, d in opened.items():
            for lvl, t_, page in d.get_toc(simple=True):
                np_ = newpos.get((src, page - 1))
                if np_ is not None:
                    toc.append([lvl, t_, np_])
        toc.sort(key=lambda e: e[2])
    toc = _fix_levels(toc)
    shift = 0
    if toc_page and toc:
        shift = _insert_toc_page(dst, toc)
        toc = [[1, L("Содержание"), 0]] + [[l, t, p + shift] for l, t, p in toc]
    if toc:
        dst.set_toc([[l, t, p + 1] for l, t, p in toc])
    marked = 0
    if marks:
        from .marks import apply_marks
        marked = apply_marks(dst, marks, title)
    if inserted:
        from .edits import clear_fonts, finalize_fonts
        clear_fonts()
        finalize_fonts(dst)
    if redacted or sanitize:
        # эскизы страниц (/Thumb) могли бы показать скрытое; остальное — по выбору пользователя
        sz = sanitize or {}
        dst.scrub(attached_files=bool(sz.get("attachments")), embedded_files=bool(sz.get("attachments")),
                  clean_pages=False, hidden_text=False, javascript=bool(sz.get("javascript")),
                  metadata=bool(sz.get("metadata")), xml_metadata=bool(sz.get("metadata")), redactions=False,
                  remove_links=False, reset_fields=False, reset_responses=False, thumbnails=True)
    n = dst.page_count
    tmp = out + ".tmp"
    dst.save(tmp, garbage=4 if redacted else 3, deflate=True, deflate_images=False)
    dst.close()
    for d in opened.values():                         # закрыть исходники до замены файла (Windows)
        d.close()
    if linearize:
        import pikepdf
        with pikepdf.open(tmp) as pk:
            pk.save(out + ".lin", linearize=True)
        os.replace(out + ".lin", tmp)
    _replace(tmp, out)
    res = {"path": out, "pages": n, "size": os.path.getsize(out), "seconds": round(time.time() - t0, 3),
           "remap": remap, "marked": marked}
    if redacted:
        # проверка уже записанного файла: под областями ничего не осталось
        from .edits import verify_redactions
        check = verify_redactions(out, [{"page": k + shift, "areas": info["areas"]} for k, info in redacted])
        res["redaction"] = {"pages": len(redacted), "areas": sum(len(i["areas"]) for _, i in redacted),
                            "chars": sum(i.get("chars", 0) for _, i in redacted), **check}
    return res


def export_images(pages: list[dict], out: str, dpi: int = 200, base: str = "страница", progress: Progress = None) -> dict:
    """Страницы со всеми правками — PNG. Одна страница — в файл out, несколько — в папку out."""
    with tempfile.TemporaryDirectory(prefix="docconv_img_", ignore_cleanup_errors=True) as tmp:
        src = str(Path(tmp) / "p.pdf")
        assemble(pages, src, output=True)
        files = []
        with pymupdf.open(src) as d:
            single = d.page_count == 1 and out.lower().endswith(".png")
            if not single:
                Path(out).mkdir(parents=True, exist_ok=True)
            w = len(str(d.page_count))
            for i, pg in enumerate(d):
                f = out if single else str(Path(out) / f"{re.sub(r'[\\/:*?\"<>|]+', '_', base)[:60]}_{i + 1:0{w}d}.png")
                pg.get_pixmap(dpi=dpi, alpha=False).save(f)
                files.append(f)
                if progress:
                    progress(i + 1, d.page_count, L("Изображения страниц"))
    return {"files": files}


def print_pages(pages: list[dict], dpi: int = 200, marks: Optional[dict] = None, progress: Progress = None) -> dict:
    """Страницы для печати: со всеми правками и оформлением, без объектов «не печатать». Каждая — JPEG
    во временной папке (крупные листы — с меньшим разрешением, не больше ~40 Мп). Размеры — в мм."""
    tmp = Path(tempfile.mkdtemp(prefix="docconv_print_"))
    src = str(tmp / "p.pdf")
    assemble(pages, src, marks=marks, output=True)
    items = []
    with pymupdf.open(src) as d:
        for i, pg in enumerate(d):
            w_in, h_in = pg.rect.width / 72, pg.rect.height / 72
            k = min(dpi, (40e6 / max(1e-6, w_in * h_in)) ** 0.5)
            f = tmp / f"p{i + 1:05d}.jpg"
            pg.get_pixmap(dpi=int(k), alpha=False).save(str(f), jpg_quality=92)
            items.append({"path": str(f), "w": round(pg.rect.width * 25.4 / 72, 2), "h": round(pg.rect.height * 25.4 / 72, 2)})
            if progress and i % 5 == 0:
                progress(i + 1, d.page_count, L("Подготовка к печати"))
    os.remove(src)
    return {"dir": str(tmp), "pages": items}


def preview_marks(page: dict, marks: dict, number: int = 0, total: int = 1, title: str = "", width: int = 600) -> dict:
    """Предпросмотр оформления одной страницы (PNG в base64) — номер и всего страниц задаются явно."""
    import base64
    from .marks import apply_marks
    with tempfile.TemporaryDirectory(prefix="docconv_prev_") as tmp:
        p = str(Path(tmp) / "p.pdf")
        assemble([page], p)
        from .edits import clear_fonts, collect_chars, prepare_fonts
        prepare_fonts(collect_chars([page], marks, title))
        with pymupdf.open(p) as d:
            try:
                apply_marks(d, marks, title, first=number, total=total)
            finally:
                clear_fonts()
            pg = d[0]
            pix = pg.get_pixmap(matrix=pymupdf.Matrix(width / pg.rect.width, width / pg.rect.width), alpha=False)
            data = base64.b64encode(pix.tobytes("png")).decode()
    return {"png": "data:image/png;base64," + data, "w": pix.width, "h": pix.height}


def _has_fields(doc: pymupdf.Document) -> bool:
    k, v = doc.xref_get_key(doc.pdf_catalog(), "AcroForm/Fields")
    return k == "array" and "R" in v


def _rebuild_fields(dst: pymupdf.Document, src: Optional[pymupdf.Document]):
    """Список полей формы по виджетам страниц: корневые поля (выше по /Parent) в /AcroForm /Fields.
    Для одного исходника переносятся и общие настройки формы (/DA, /DR, /NeedAppearances)."""
    roots: list[int] = []
    seen = set()
    for page in dst:
        for w in page.widgets() or []:
            x, guard = w.xref, 0
            while guard < 32:
                k, v = dst.xref_get_key(x, "Parent")
                if k != "xref":
                    break
                x = int(v.split()[0]); guard += 1
            if x not in seen:
                seen.add(x); roots.append(x)
    if not roots:
        return
    cat = dst.pdf_catalog()
    k, v = dst.xref_get_key(cat, "AcroForm")
    if k == "xref":
        af = int(v.split()[0])
    else:
        af = dst.get_new_xref()
        dst.update_object(af, v if k == "dict" else "<<>>")
        dst.xref_set_key(cat, "AcroForm", f"{af} 0 R")
    dst.xref_set_key(af, "Fields", "[" + " ".join(f"{x} 0 R" for x in roots) + "]")
    if src is not None:
        for key in ("DA", "DR", "NeedAppearances", "SigFlags"):
            sk, sv = src.xref_get_key(src.pdf_catalog(), f"AcroForm/{key}")
            if sk not in ("null",) and dst.xref_get_key(af, key)[0] == "null":
                dst.xref_set_key(af, key, f"({sv})" if sk == "string" else sv)


def _replace(tmp: str, out: str, tries: int = 8):
    """Атомарная замена файла; файл может ненадолго держать антивирус или индексатор."""
    for k in range(tries):
        try:
            os.replace(tmp, out)
            return
        except PermissionError:
            if k == tries - 1:
                os.remove(tmp)
                raise PermissionError(f"Файл «{Path(out).name}» занят другой программой (например, открыт в "
                                      "Acrobat). Закройте его там или сохраните под другим именем.") from None
            time.sleep(0.25)


def toc_pages(toc: list, width: float = A4[0], height: float = A4[1], out: Optional[str] = None) -> dict:
    """Отдельный PDF со страницами «Содержание» — наглядный образец для редактора (без ссылок:
    настоящие ссылки на итоговые номера страниц ставит assemble(toc_page=True) при сохранении).
    toc: [[уровень, заголовок, номер страницы в документе без оглавления]]."""
    doc = pymupdf.open()
    doc.new_page(width=width, height=height)
    probe = _fix_levels(toc)
    n = _insert_toc_page(doc, probe, links=False)     # вставит страницы перед «пустой»
    doc.delete_page(doc.page_count - 1)
    out = out or str(_cache_dir() / f"toc-{int(time.time() * 1000)}.pdf")
    doc.save(out, garbage=3, deflate=True)
    return {**info(out), "toc_pages": n}


def _fix_levels(toc: list) -> list:
    out, prev = [], 0
    for lvl, title, page in toc:
        lvl = max(1, min(int(lvl), prev + 1))
        out.append([lvl, title, page])
        prev = lvl
    return out


def _save(doc: pymupdf.Document, out: str, linearize: bool = False):
    tmp = out + ".tmp"
    doc.save(tmp, garbage=3, deflate=True, deflate_images=False)
    if linearize:
        import pikepdf
        with pikepdf.open(tmp) as p:
            p.save(out + ".lin", linearize=True)
        os.replace(out + ".lin", tmp)
    _replace(tmp, out)                                # атомарная замена: при сбое старый файл цел


def _insert_toc_page(doc: pymupdf.Document, toc: list, links: bool = True) -> int:
    """Страницы «Содержание» в начале документа со ссылками на разделы. Возвращает их число."""
    w, h = doc[0].rect.width, doc[0].rect.height
    per_page = int((h - 140) // 20)
    n_pages = max(1, math.ceil(len(toc) / per_page))
    font = _font()
    for k in range(n_pages):
        pg = doc.new_page(pno=k, width=w, height=h)
        pg.insert_font(fontname="F0", fontfile=font) if font else None
        if k == 0:
            pg.insert_text((50, 70), L("Содержание"), fontsize=22, fontname="F0" if font else "helv")
    for i, (lvl, title, p) in enumerate(toc):
        k, row = divmod(i, per_page)
        pg = doc[k]
        y = 110 + row * 20
        x = 50 + (lvl - 1) * 16
        target = p + n_pages
        label = str(target + 1)
        fn = "F0" if font else "helv"
        pg.insert_text((x, y), title[:90], fontsize=11, fontname=fn)
        pg.insert_text((w - 50 - pymupdf.get_text_length(label, fontsize=11), y), label, fontsize=11, fontname=fn)
        if links:
            pg.insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(x, y - 12, w - 50, y + 4), "page": target})
    return n_pages


# ====================================================================== разбиение
def parse_ranges(spec: str, n: int) -> list[list[int]]:
    """«1-3, 5, 8-» → [[0,1,2],[4],[7..n-1]] (номера с 1)."""
    out = []
    for part in re.split(r"[;,]\s*", spec.strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d*)\s*[-–]\s*(\d*)", part)
        if m:
            a = int(m.group(1) or 1)
            b = int(m.group(2) or n)
        elif part.isdigit():
            a = b = int(part)
        else:
            raise ValueError(f"Непонятный диапазон: «{part}»")
        a, b = max(1, a), min(n, b)
        if a > b:
            raise ValueError(f"Пустой диапазон: «{part}»")
        out.append(list(range(a - 1, b)))
    return out


def segments(doc: pymupdf.Document, mode: str, param=None, progress: Progress = None) -> list[tuple[str, list[int]]]:
    """Части документа: [(название, [страницы])]."""
    n = doc.page_count
    if mode == "pages":
        return [(f"стр{i + 1:0{len(str(n))}d}", [i]) for i in range(n)]
    if mode == "range":
        return [(f"стр{r[0] + 1}-{r[-1] + 1}" if len(r) > 1 else f"стр{r[0] + 1}", r) for r in parse_ranges(str(param), n)]
    if mode == "every":
        k = max(1, int(param))
        return [(f"стр{a + 1}-{min(a + k, n)}", list(range(a, min(a + k, n)))) for a in range(0, n, k)]
    if mode == "bookmarks":
        level = int(param or 1)
        marks = [(t, p - 1) for l, t, p in doc.get_toc(simple=True) if l == level and p >= 1]
        if not marks:
            raise ValueError("В документе нет закладок нужного уровня.")
        starts = sorted({p for _, p in marks})
        names = {p: t for t, p in reversed(marks)}
        out = []
        if starts[0] > 0:
            out.append(("начало", list(range(0, starts[0]))))
        for i, s in enumerate(starts):
            e = starts[i + 1] if i + 1 < len(starts) else n
            out.append((names[s], list(range(s, e))))
        return out
    if mode == "text":
        pat = param["pattern"] if isinstance(param, dict) else str(param)
        regex = isinstance(param, dict) and param.get("regex")
        case = isinstance(param, dict) and param.get("case")
        # пробелы в тексте PDF бывают неразрывными (U+00A0) — любой пробел совпадает с любым
        src = pat if regex else r"\s+".join(re.escape(w) for w in pat.split())
        rx = re.compile(src, 0 if case else re.IGNORECASE)
        starts = []
        for i in range(n):
            if rx.search(doc[i].get_text("text").replace("\xa0", " ")):
                starts.append(i)
            if progress and i % 25 == 0:
                progress(i, n, "Поиск фразы")
        if not starts:
            raise ValueError(f"Фраза «{pat}» не найдена.")
        if starts[0] != 0:
            starts.insert(0, 0)
        return [(f"часть{k + 1}", list(range(s, starts[k + 1] if k + 1 < len(starts) else n)))
                for k, s in enumerate(starts)]
    if mode == "size":
        limit = float(param) * 2**20
        return _by_size(doc, limit, progress)
    raise ValueError(f"Неизвестный способ разбиения: {mode}")


def _range_size(doc: pymupdf.Document, a: int, b: int) -> int:
    part = pymupdf.open()
    part.insert_pdf(doc, from_page=a, to_page=b)
    size = len(part.tobytes(garbage=3, deflate=True))
    part.close()
    return size


def _by_size(doc: pymupdf.Document, limit: float, progress: Progress) -> list[tuple[str, list[int]]]:
    """Части не больше limit байт — по фактическому размеру фрагмента (общие шрифты и изображения
    внутри части учитываются один раз). Конец каждой части — экспоненциальный + двоичный поиск."""
    n = doc.page_count
    parts, s = [], 0
    while s < n:
        if _range_size(doc, s, s) > limit:                # одна страница сама больше лимита — отдельной частью
            parts.append([s])
            s += 1
            continue
        lo, step = s, 1                                   # lo — заведомо помещается
        while lo + step < n and _range_size(doc, s, lo + step) <= limit:
            lo += step
            step *= 2
        hi = min(n - 1, lo + step)                        # hi — заведомо не помещается (или конец)
        if hi > lo and _range_size(doc, s, hi) <= limit:
            lo = hi
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if _range_size(doc, s, mid) <= limit:
                lo = mid
            else:
                hi = mid
        parts.append(list(range(s, lo + 1)))
        s = lo + 1
        if progress:
            progress(s, n, "Подбор частей по размеру")
    return [(f"часть{k + 1}", p) for k, p in enumerate(parts)]


def split(pages: list[dict], mode: str, param, out_dir: str, base: str, progress: Progress = None) -> dict:
    """Разбивает документ (список страниц редактора) на файлы."""
    t0 = time.time()
    out_dir_p = Path(out_dir)
    out_dir_p.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="docconv_split_") as tmp:
        whole = str(Path(tmp) / "whole.pdf")
        assemble(pages, whole)
        doc = pymupdf.open(whole)
        try:                                      # закрыть файл и при ошибке, иначе Windows не даст удалить папку
            segs = segments(doc, mode, param, progress)
            files = []
            width = len(str(len(segs)))
            for k, (name, idx) in enumerate(segs):
                part = pymupdf.open()
                for a, b in _contiguous(idx):
                    part.insert_pdf(doc, from_page=a, to_page=b)
                safe = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()[:60] or f"часть{k + 1}"
                path = out_dir_p / f"{base}_{k + 1:0{max(2, width)}d}_{safe}.pdf"
                _save(part, str(path))
                files.append({"path": str(path), "pages": part.page_count, "size": path.stat().st_size, "name": name})
                part.close()
                if progress:
                    progress(k + 1, len(segs), "Запись частей")
        finally:
            doc.close()
    if mode == "size":                               # контроль: ни одна часть не больше лимита
        over = [f for f in files if f["size"] > float(param) * 2**20 and f["pages"] > 1]
        if over:
            raise RuntimeError(f"Части больше лимита: {[Path(f['path']).name for f in over]}")
    return {"files": files, "seconds": round(time.time() - t0, 3)}


def _contiguous(idx: Iterable[int]):
    run = None
    for i in idx:
        if run and i == run[1] + 1:
            run[1] = i
        else:
            if run:
                yield tuple(run)
            run = [i, i]
    if run:
        yield tuple(run)


# ====================================================================== проверка результата
def page_texts(path: str, limit: int = 60) -> list[str]:
    """Первые символы текста каждой страницы — для проверки порядка в тестах."""
    doc = pymupdf.open(path)
    return [doc[i].get_text("text")[:limit].strip() for i in range(doc.page_count)]
