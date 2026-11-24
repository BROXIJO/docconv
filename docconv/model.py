"""Модель документа: геометрия всех элементов страницы в миллиметрах.

Система координат: начало — левый верхний угол страницы (с учётом /Rotate),
ось X вправо, ось Y вниз. Все длины — в мм, кегль — в пунктах.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

PT_TO_MM = 25.4 / 72.0
MM_TO_PT = 72.0 / 25.4

Box = tuple[float, float, float, float]  # x0, y0, x1, y1 (мм)


@dataclass
class FontInfo:
    xref: int
    name: str            # имя в ресурсах страницы (/F1)
    base_font: str       # BaseFont без префикса подмножества
    font_type: str       # TrueType, Type1, Type0, Type3 ...
    embedded: bool
    subset: bool
    encoding: str
    ext: str             # ttf, cff, pfa, n/a ...
    bold: bool
    italic: bool
    pages: list[int] = field(default_factory=list)
    undecodable_chars: int = 0


@dataclass
class Char:
    c: str
    x0: float           # позиция пера (origin) — для подбора метрик
    x1: float
    bbox: Box


@dataclass
class TextSpan:
    text: str
    bbox: Box
    origin: tuple[float, float]  # начало базовой линии
    font: str                    # имя шрифта без префикса подмножества
    font_xref: int               # 0, если не удалось сопоставить
    size_pt: float
    bold: bool
    italic: bool
    color: str                   # #rrggbb
    alpha: float
    ascender: float
    descender: float
    chars: list[Char] = field(default_factory=list)
    conf: float = -1.0           # уверенность OCR, 0–100 (−1 — текст из PDF)


@dataclass
class TextLine:
    bbox: Box
    baseline: float
    angle_deg: float
    wmode: int
    spans: list[TextSpan] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "".join(s.text for s in self.spans)


@dataclass
class TextBlock:
    bbox: Box
    lines: list[TextLine] = field(default_factory=list)


@dataclass
class Segment:
    """Отрезок линии (из штриха пути или тонкого залитого прямоугольника)."""
    x0: float
    y0: float
    x1: float
    y1: float
    width_mm: float
    color: Optional[str]
    orient: str          # 'H', 'V' или 'D' (наклонный)
    dashed: bool = False
    from_fill: bool = False
    path_index: int = -1

    @property
    def length(self) -> float:
        return ((self.x1 - self.x0) ** 2 + (self.y1 - self.y0) ** 2) ** 0.5


@dataclass
class VectorPath:
    """Исходный векторный путь — для точного воспроизведения графики."""
    index: int
    bbox: Box
    items: list[list]            # ['l', x0,y0,x1,y1] | ['c', 8 чисел] | ['re', x0,y0,x1,y1] | ['qu', 8 чисел]
    stroke: Optional[str]
    fill: Optional[str]
    width_mm: float
    dashes: Optional[str]
    closed: bool
    even_odd: bool
    stroke_opacity: float
    fill_opacity: float
    seqno: int


@dataclass
class ImageItem:
    bbox: Box
    xref: int                    # 0 — встроенное (inline) изображение
    width_px: int
    height_px: int
    colorspace: str
    bpc: int
    has_alpha: bool
    angle_deg: float
    dpi: tuple[float, float]
    seqno: int = -1


@dataclass
class PageModel:
    index: int
    width_mm: float
    height_mm: float
    rotation: int
    blocks: list[TextBlock] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    paths: list[VectorPath] = field(default_factory=list)
    images: list[ImageItem] = field(default_factory=list)
    font_xrefs: list[int] = field(default_factory=list)
    char_count: int = 0
    invisible_char_count: int = 0
    is_scan: bool = False
    scan_reason: str = ""
    ocr_done: bool = False

    def lines(self) -> list[TextLine]:
        return [ln for b in self.blocks for ln in b.lines]

    def spans(self) -> list[TextSpan]:
        return [s for ln in self.lines() for s in ln.spans]


@dataclass
class Issue:
    level: str           # info | warning | error
    code: str            # font_not_embedded, undecodable_text, scan_page ...
    message: str
    page: Optional[int] = None


@dataclass
class DocumentModel:
    path: str
    page_count: int
    pages: list[PageModel] = field(default_factory=list)
    fonts: dict[int, FontInfo] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["fonts"] = {str(k): v for k, v in d["fonts"].items()}
        return d
