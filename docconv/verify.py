"""Проверка качества: обратный рендер DOCX/XLSX → PDF (LibreOffice) и наложение на оригинал.

Метрики:
  • текст: для каждого слова оригинала ищется то же слово в результате; смещение (мм)
    по базовой линии и левому краю; считаются слова со смещением > 0,5 мм;
  • графика: растровое сравнение «чернил» с допуском 0,5 мм (морфологическое расширение);
  • картинка-наложение: оригинал красным, результат синим, совпадение — тёмным;
    области расхождения > 0,5 мм обведены пурпурным, смещённые слова — оранжевым.
"""
from __future__ import annotations

import math
import os
import shutil
import statistics
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFilter

from .model import PageModel
from .pdf_parser import parse_pdf

from .paths import LIBREOFFICE_URL, NO_WINDOW, MissingTool, soffice_exe

TOL_MM = 0.5
NORM = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2212": "-", "\u00a0": " ", "\u00ad": "-"})


def _kill_soffice(profile: Path) -> None:
    """Завершить процессы LibreOffice, запущенные с этим профилем (только наши, не окна пользователя)."""
    if os.name != "nt":
        return
    key = profile.as_uri().replace("'", "''")
    ps = (f"Get-CimInstance Win32_Process -Filter \"Name like 'soffice%'\" | "
          f"Where-Object {{ $_.CommandLine -like '*{key}*' }} | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force }}")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], stdin=subprocess.DEVNULL, capture_output=True, timeout=30, creationflags=NO_WINDOW)
    except Exception:                                   # noqa: BLE001 — не удалось — повтор всё равно попробуем
        pass


def _soffice_running(profile: Path) -> bool:
    """Есть ли процесс LibreOffice с этим профилем (тогда его файл блокировки — настоящий)."""
    if os.name != "nt":
        return False
    key = profile.as_uri().replace("'", "''")
    ps = (f"@(Get-CimInstance Win32_Process -Filter \"Name like 'soffice%'\" | "
          f"Where-Object {{ $_.CommandLine -like '*{key}*' }}).Count")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], stdin=subprocess.DEVNULL, capture_output=True, timeout=30, creationflags=NO_WINDOW)
        return (r.stdout.decode(errors="ignore").strip() or "0") != "0"
    except Exception:                                   # noqa: BLE001 — не знаем — блокировку не трогаем
        return True


def _clear_stale_lock(profile: Path) -> None:
    """Файл блокировки профиля, оставшийся после аварийно завершённого LibreOffice: новый запуск видит его,
    ищет «уже запущенную копию» и молча ждёт (так зависало открытие Word/Excel). Удаляем, если копии нет."""
    lock = profile / ".lock"
    if lock.exists() and not _soffice_running(profile):
        try:
            lock.unlink()
        except OSError:
            pass


def render_to_pdf(src: Path, out_dir: Path, timeout: int = 180) -> Path:
    """DOCX/XLSX → PDF через LibreOffice (отдельный профиль, без интерфейса)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    profile = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "docconv" / "lo_profile"
    # LibreOffice надёжнее работает с ASCII-путями — конвертируем во временном каталоге
    with tempfile.TemporaryDirectory(prefix="docconv_") as tmp:
        tmp = Path(tmp)
        src_tmp = tmp / ("in" + src.suffix)
        shutil.copy2(src, src_tmp)
        soffice = soffice_exe()
        if soffice is None:
            raise MissingTool("Для этой функции нужен бесплатный LibreOffice, а он не найден на компьютере.\n"
                              f"Установите его с {LIBREOFFICE_URL} и повторите.")
        produced = tmp / "in.pdf"

        def convert(prof: Path):
            cmd = [str(soffice), f"-env:UserInstallation={prof.as_uri()}", "--headless", "--norestore",
                   "--convert-to", "pdf", "--outdir", str(tmp), str(src_tmp)]
            return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
        _clear_stale_lock(profile)
        try:
            r = convert(profile)
        except subprocess.TimeoutExpired:
            r = None
        if not produced.exists():
            # зависший LibreOffice от прошлого раза держит общий профиль, и новая конвертация ждёт его:
            # завершаем такие процессы и повторяем с чистым временным профилем
            _kill_soffice(profile)
            try:
                r = convert(tmp / "profile")
            except subprocess.TimeoutExpired:
                _kill_soffice(tmp / "profile")
                raise RuntimeError(f"LibreOffice не ответил за {timeout} с при преобразовании {src.name}.") from None
        if not produced.exists():
            raise RuntimeError(f"LibreOffice не смог сконвертировать {src.name}: "
                               f"{r.stdout.decode(errors='ignore')} {r.stderr.decode(errors='ignore')}")
        dst = out_dir / (src.stem + "." + src.suffix[1:] + ".pdf")
        shutil.copy2(produced, dst)
    return dst


# ---------------------------------------------------------------- слова
@dataclass
class Word:
    text: str
    x0: float
    base: float
    x1: float
    y0: float
    y1: float


def page_words(pm: PageModel) -> list[Word]:
    out = []
    for ln in pm.lines():
        chars = [(c, s) for s in ln.spans for c in s.chars]
        cur = []
        for c, s in chars + [(None, None)]:
            if c is None or c.c.isspace():
                if cur:
                    t = "".join(x.c for x, _ in cur).translate(NORM)
                    out.append(Word(t, cur[0][0].x0, cur[0][1].origin[1], cur[-1][0].bbox[2],
                                    min(x.bbox[1] for x, _ in cur), max(x.bbox[3] for x, _ in cur)))
                    cur = []
            else:
                cur.append((c, s))
    return out


@dataclass
class TextMatch:
    word: Word
    dx: float
    dy: float

    @property
    def dist(self):
        return math.hypot(self.dx, self.dy)


def compare_words(orig: list[Word], res: list[Word], search_mm: float = 15.0):
    by_text: dict[str, list[Word]] = {}
    for w in res:
        by_text.setdefault(w.text, []).append(w)
    matches, missing = [], []
    for w in orig:
        cands = by_text.get(w.text, [])
        best = None
        for c in cands:
            d = math.hypot(c.x0 - w.x0, c.base - w.base)
            if d <= search_mm and (best is None or d < best[0]):
                best = (d, c)
        if best:
            matches.append(TextMatch(w, best[1].x0 - w.x0, best[1].base - w.base))
        else:
            missing.append(w)
    return matches, missing


# ---------------------------------------------------------------- растр
def render_gray(pdf: str, pno: int, dpi: int, size_px: tuple[int, int] | None = None) -> np.ndarray:
    doc = pymupdf.open(pdf)
    if pno >= doc.page_count:
        return np.full((size_px[1], size_px[0]), 255, np.uint8)
    pix = doc[pno].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
    if size_px:
        W, H = size_px
        out = np.full((H, W), 255, np.uint8)
        h, w = min(H, a.shape[0]), min(W, a.shape[1])
        out[:h, :w] = a[:h, :w]
        a = out
    return a


def _dilate(mask: np.ndarray, r: int) -> np.ndarray:
    img = Image.fromarray((mask * 255).astype(np.uint8))
    return np.asarray(img.filter(ImageFilter.MaxFilter(2 * r + 1))) > 0


@dataclass
class PageCheck:
    page: int
    words_total: int = 0
    words_matched: int = 0
    words_missing: list[str] = field(default_factory=list)
    mean_mm: float = 0.0
    p95_mm: float = 0.0
    max_mm: float = 0.0
    over_tol: int = 0
    over_examples: list[str] = field(default_factory=list)
    ink_mismatch: float = 0.0          # доля «чернил» вне допуска 0,5 мм
    mismatch_regions: int = 0
    page_size_diff_mm: float = 0.0
    overlay_png: str = ""


def check_page(orig_pdf: str, orig_pm: PageModel, res_pdf: str, res_pm: PageModel | None,
               out_png: Path, dpi: int = 150, grid_mm: float = 4.0) -> PageCheck:
    pc = PageCheck(orig_pm.index)
    if res_pm is not None:
        pc.page_size_diff_mm = round(max(abs(res_pm.width_mm - orig_pm.width_mm),
                                         abs(res_pm.height_mm - orig_pm.height_mm)), 3)
    ow = page_words(orig_pm)
    rw = page_words(res_pm) if res_pm else []
    matches, missing = compare_words(ow, rw)
    pc.words_total, pc.words_matched = len(ow), len(matches)
    pc.words_missing = [w.text for w in missing][:15]
    if matches:
        d = sorted(m.dist for m in matches)
        pc.mean_mm = round(statistics.mean(d), 3)
        pc.p95_mm = round(d[min(len(d) - 1, int(0.95 * len(d)))], 3)
        pc.max_mm = round(d[-1], 3)
        over = [m for m in matches if m.dist > TOL_MM]
        pc.over_tol = len(over)
        pc.over_examples = [f"«{m.word.text}» Δx={m.dx:+.2f} Δy={m.dy:+.2f}"
                            for m in sorted(over, key=lambda m: -m.dist)[:8]]

    # растровое сравнение
    a = render_gray(orig_pdf, orig_pm.index, dpi)
    size = (a.shape[1], a.shape[0])
    b = render_gray(res_pdf, res_pm.index if res_pm else orig_pm.index, dpi, size)
    ink_a, ink_b = a < 160, b < 160
    r = max(1, round(TOL_MM / 25.4 * dpi))
    miss_a = ink_a & ~_dilate(ink_b, r)
    miss_b = ink_b & ~_dilate(ink_a, r)
    total = ink_a.sum() + ink_b.sum()
    pc.ink_mismatch = round(float((miss_a.sum() + miss_b.sum()) / total), 4) if total else 0.0

    # картинка наложения
    rgb = np.full((size[1], size[0], 3), 255, np.uint8)
    rgb[ink_a] = (240, 90, 90)
    rgb[ink_b] = (80, 110, 240)
    rgb[ink_a & ink_b] = (40, 40, 40)
    img = Image.fromarray(rgb)
    d = ImageDraw.Draw(img)
    k = dpi / 25.4
    g = max(4, int(grid_mm * k))
    mm_ = miss_a | miss_b
    regions = 0
    for y in range(0, size[1], g):
        for x in range(0, size[0], g):
            if mm_[y:y + g, x:x + g].sum() > 0.02 * g * g:
                d.rectangle([x, y, x + g, y + g], outline=(220, 0, 220), width=2)
                regions += 1
    pc.mismatch_regions = regions
    for m in matches:
        if m.dist > TOL_MM:
            w = m.word
            d.rectangle([w.x0 * k - 2, w.y0 * k - 2, w.x1 * k + 2, w.y1 * k + 2], outline=(255, 140, 0), width=2)
    for w in missing:
        d.rectangle([w.x0 * k - 2, w.y0 * k - 2, w.x1 * k + 2, w.y1 * k + 2], outline=(0, 170, 0), width=2)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)
    pc.overlay_png = str(out_png)
    return pc


def verify(orig_pdf: str, orig_pages: list[PageModel], result: Path, out_dir: Path,
           renderer: str = "libreoffice") -> dict:
    tag = "" if renderer == "libreoffice" else "." + renderer
    if renderer == "word":
        from .word_render import render_docx_word
        res_pdf = render_docx_word(result, out_dir / f"{result.stem}.{result.suffix[1:]}.word.pdf")
    else:
        res_pdf = render_to_pdf(result, out_dir)
    res_model = parse_pdf(res_pdf)
    checks = []
    for pm in orig_pages:
        rpm = res_model.pages[pm.index] if pm.index < len(res_model.pages) else None
        png = out_dir / f"{result.stem}.{result.suffix[1:]}{tag}.p{pm.index + 1}.overlay.png"
        checks.append(check_page(orig_pdf, pm, str(res_pdf), rpm, png))
    return {"result": str(result), "rendered_pdf": str(res_pdf),
            "renderer": {"libreoffice": "LibreOffice", "word": "MS Word"}[renderer],
            "pages_original": len(orig_pages), "pages_result": res_model.page_count,
            "pages": [c.__dict__ for c in checks]}
