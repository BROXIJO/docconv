"""Шрифты: индекс системных шрифтов, сопоставление со шрифтами PDF,
подбор замены по метрикам (ширинам символов) и расчёт ширины текста.

Правило: шрифт не подменяется молча. Если в системе нет шрифта из PDF,
выдаётся предупреждение и предлагается замена с ближайшими ширинами символов;
оставшаяся разница ширины строки компенсируется межбуквенным интервалом.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from fontTools.ttLib import TTCollection, TTFont

from .model import DocumentModel, Issue, PageModel

FONT_DIRS = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
             Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts",
             Path(r"C:\Program Files\LibreOffice\share\fonts\truetype")]
CACHE = Path(os.environ.get("LOCALAPPDATA", ".")) / "docconv" / "font_index.json"
STYLE_WORDS = ("bold", "italic", "oblique", "regular", "roman", "book", "normal", "kursiv",
               "semibold", "demibold", "medium", "black", "heavy", "light")
# Кандидаты на замену, в порядке предпочтения (проверяются, если установлены)
SUBSTITUTES = ["Arial", "Times New Roman", "Liberation Sans", "Liberation Serif", "Calibri", "Cambria",
               "Tahoma", "Verdana", "Segoe UI", "Courier New", "Liberation Mono", "GOST Common",
               "PT Sans", "PT Serif", "DejaVu Sans", "DejaVu Serif", "Georgia", "Carlito", "Caladea"]


def compress(name: str) -> str:
    return re.sub(r"[^a-z0-9а-я]", "", name.lower())


def split_pdf_name(base: str) -> tuple[str, bool, bool]:
    """'ABCDEF+TimesNewRomanPS-BoldItalicMT' → ('timesnewroman', True, True)."""
    n = re.sub(r"^[A-Z]{6}\+", "", base)
    low = n.lower()
    bold = any(k in low for k in ("bold", "black", "heavy", "semibold", "demi"))
    italic = any(k in low for k in ("italic", "oblique", "kursiv"))
    fam = re.split(r"[-,]", n)[0]
    fam = re.sub(r"(PSMT|PS|MT)$", "", fam)
    c = compress(fam)
    for w in STYLE_WORDS:          # «GOSTCommonItalic» → «gostcommon»
        if c.endswith(w) and len(c) > len(w) + 2:
            c = c[: -len(w)]
    return c, bold, italic


@dataclass
class FontFace:
    family: str          # имя семейства для Word/LibreOffice (nameID 1)
    style: str
    bold: bool
    italic: bool
    path: str
    index: int = 0       # номер шрифта в .ttc


class FontIndex:
    _inst: "FontIndex | None" = None

    def __init__(self):
        self.faces: list[FontFace] = []
        self._metrics: dict[tuple[str, int], tuple[dict, dict, int]] = {}
        self._load()

    @classmethod
    def get(cls) -> "FontIndex":
        if cls._inst is None:
            cls._inst = FontIndex()
        return cls._inst

    # ---------------------------------------------------------- индекс
    def _load(self):
        files = sorted(str(p) for d in FONT_DIRS if d.is_dir()
                       for p in d.iterdir() if p.suffix.lower() in (".ttf", ".otf", ".ttc"))
        stamp = {f: os.path.getmtime(f) for f in files}
        if CACHE.exists():
            try:
                data = json.loads(CACHE.read_text(encoding="utf-8"))
                if data.get("stamp") == stamp:
                    self.faces = [FontFace(**f) for f in data["faces"]]
                    return
            except Exception:
                pass
        for f in files:
            try:
                fonts = TTCollection(f, lazy=True).fonts if f.lower().endswith(".ttc") else [TTFont(f, lazy=True)]
            except Exception:
                continue
            for i, tt in enumerate(fonts):
                try:
                    name = tt["name"]
                    fam = name.getDebugName(1) or ""
                    sub = name.getDebugName(2) or ""
                    fs = tt["OS/2"].fsSelection if "OS/2" in tt else 0
                    bold = bool(fs & 0x20) or "bold" in sub.lower()
                    italic = bool(fs & 0x01) or "italic" in sub.lower() or "oblique" in sub.lower()
                    if fam:
                        self.faces.append(FontFace(fam, sub, bold, italic, f, i))
                except Exception:
                    pass
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps({"stamp": stamp, "faces": [f.__dict__ for f in self.faces]},
                                    ensure_ascii=False), encoding="utf-8")

    def families(self) -> set[str]:
        return {f.family for f in self.faces}

    def find(self, family_compressed: str, bold: bool, italic: bool) -> FontFace | None:
        cands = [f for f in self.faces if compress(f.family) == family_compressed]
        if not cands:
            # «GOST Common Italic» может быть отдельным семейством
            cands = [f for f in self.faces if compress(f.family).startswith(family_compressed)]
        if not cands:
            return None
        cands.sort(key=lambda f: (f.bold != bold) * 2 + (f.italic != italic) + len(f.family) * 0.001)
        return cands[0]

    def face_by_family(self, family: str, bold: bool, italic: bool) -> FontFace | None:
        return self.find(compress(family), bold, italic)

    # ---------------------------------------------------------- метрики
    def metrics(self, face: FontFace):
        key = (face.path, face.index)
        if key not in self._metrics:
            tt = TTFont(face.path, fontNumber=face.index, lazy=True)
            self._metrics[key] = (tt.getBestCmap() or {}, dict(tt["hmtx"].metrics), tt["head"].unitsPerEm)
        return self._metrics[key]

    def vmetrics(self, face: FontFace) -> dict:
        """Вертикальные метрики в долях кегля (ascent/descent из OS/2 win*, hhea)."""
        key = ("v", face.path, face.index)
        if key not in self._metrics:
            tt = TTFont(face.path, fontNumber=face.index, lazy=True)
            upm = tt["head"].unitsPerEm
            os2, hhea = tt["OS/2"], tt["hhea"]
            self._metrics[key] = {
                "win_ascent": os2.usWinAscent / upm, "win_descent": os2.usWinDescent / upm,
                "hhea_ascent": hhea.ascent / upm, "hhea_descent": -hhea.descent / upm,
                "typo_ascent": os2.sTypoAscender / upm, "typo_descent": -os2.sTypoDescender / upm,
                "line_gap": hhea.lineGap / upm,
            }
        return self._metrics[key]

    def advance_em(self, face: FontFace, ch: str) -> float | None:
        cmap, hmtx, upm = self.metrics(face)
        g = cmap.get(ord(ch))
        if g is None or g not in hmtx:
            return None
        return hmtx[g][0] / upm

    def text_width_mm(self, face: FontFace, text: str, size_pt: float) -> float:
        total = 0.0
        for ch in text:
            a = self.advance_em(face, ch)
            total += a if a is not None else 0.5
        return total * size_pt * 25.4 / 72


@dataclass
class FontChoice:
    pdf_name: str
    family: str                 # что пишем в DOCX/XLSX
    bold: bool
    italic: bool
    status: str                 # installed | substituted | fallback
    face: FontFace | None = None
    metric_error: float = 0.0   # средняя относительная ошибка ширин символов
    alternatives: list[tuple[str, float]] = field(default_factory=list)


def _pdf_advances(pages: list[PageModel], font_name: str, limit=400) -> list[tuple[str, float]]:
    """Ширины символов в долях кегля, измеренные по позициям в PDF."""
    out = []
    for pm in pages:
        for sp in pm.spans():
            if sp.font != font_name or sp.size_pt <= 0:
                continue
            for a, b in zip(sp.chars, sp.chars[1:]):
                adv = (b.x0 - a.x0) * 72 / 25.4 / sp.size_pt
                if 0 < adv < 2 and not a.c.isspace():
                    out.append((a.c, adv))
                    if len(out) >= limit:
                        return out
    return out


def metric_error(idx: FontIndex, face: FontFace, samples: list[tuple[str, float]]) -> float:
    errs = []
    for ch, adv in samples:
        a = idx.advance_em(face, ch)
        if a is None:
            errs.append(1.0)       # глифа нет — штраф
        else:
            errs.append(abs(a - adv) / max(adv, 0.05))
    return sum(errs) / len(errs) if errs else 0.0


def resolve_fonts(model: DocumentModel) -> dict[str, FontChoice]:
    """Сопоставляет все шрифты, использованные в тексте, с установленными."""
    idx = FontIndex.get()
    names = sorted({sp.font for pm in model.pages for sp in pm.spans()})
    result: dict[str, FontChoice] = {}
    for name in names:
        fam_c, bold, italic = split_pdf_name(name)
        samples = _pdf_advances(model.pages, name)
        face = idx.find(fam_c, bold, italic)
        if face:
            ch = FontChoice(name, face.family, bold, italic, "installed", face,
                            round(metric_error(idx, face, samples), 4))
            from_ocr = all(sp.conf >= 0 for pm in model.pages for sp in pm.spans() if sp.font == name)
            if ch.metric_error > 0.05 and not from_ocr:   # у OCR ширины символов синтетические
                model.issues.append(Issue("warning", "font_metrics_differ",
                    f"Шрифт «{name}» найден в системе как «{face.family}», но ширины символов отличаются "
                    f"в среднем на {ch.metric_error:.0%} (другая версия шрифта?). Ширина строк будет "
                    f"выровнена межбуквенным интервалом."))
            result[name] = ch
            continue
        # шрифта нет — подбираем по метрикам
        scored = []
        for fam in SUBSTITUTES:
            f = idx.face_by_family(fam, bold, italic)
            if f:
                scored.append((round(metric_error(idx, f, samples), 4) if samples else 0.5, fam, f))
        scored.sort(key=lambda t: t[0])
        if scored:
            err, fam, f = scored[0]
            ch = FontChoice(name, fam, bold, italic, "substituted", f, err,
                            [(s[1], s[0]) for s in scored[:4]])
        else:
            ch = FontChoice(name, "Arial", bold, italic, "fallback")
        alts = ", ".join(f"{a} ({e:.0%})" for a, e in ch.alternatives)
        model.issues.append(Issue("warning", "font_substituted",
            f"Шрифт «{name}» не установлен в системе. Предлагаемая замена: «{ch.family}» "
            f"(расхождение ширин символов {ch.metric_error:.0%}). Варианты: {alts or 'нет'}. "
            f"Ширина строк сохраняется межбуквенным интервалом; замену можно изменить вручную."))
        result[name] = ch
    return result


def extract_embedded_fonts(pdf_path: str, model: DocumentModel, out_dir: Path) -> list[Path]:
    """Сохраняет встроенные в PDF шрифты (для установки пользователем или встраивания)."""
    import pymupdf
    doc = pymupdf.open(pdf_path)
    saved = []
    for fi in model.fonts.values():
        if not fi.embedded:
            continue
        try:
            basename, ext, _t, content = doc.extract_font(fi.xref)
        except Exception:
            continue
        if content and ext not in ("n/a", ""):
            out_dir.mkdir(parents=True, exist_ok=True)
            p = out_dir / f"{fi.base_font}.{ext}"
            p.write_bytes(content)
            saved.append(p)
    return saved
