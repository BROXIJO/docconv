"""Формы PDF (AcroForm): чтение полей, заполнение, создание и распознавание полей в «плоских» формах.

Правки страницы:
  formval  {name, xref, value}                         — значение существующего поля
  field    {ftype, rect, name, value, options, required, multiline, size, readonly, tooltip}
           ftype: text | check | radio | combo | list | date | signature — новое поле

Значения: текст — строка; флажок/переключатель — true/false (переключатель — значение «вкл.» кнопки);
список — выбранный вариант. Дата — текстовое поле с форматом Acrobat AFDate («дд.мм.гггг»).
"""
from __future__ import annotations

import re
from typing import Optional

import pymupdf
from .i18n import t as L

TYPES = {
    pymupdf.PDF_WIDGET_TYPE_TEXT: "text", pymupdf.PDF_WIDGET_TYPE_CHECKBOX: "check",
    pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: "radio", pymupdf.PDF_WIDGET_TYPE_COMBOBOX: "combo",
    pymupdf.PDF_WIDGET_TYPE_LISTBOX: "list", pymupdf.PDF_WIDGET_TYPE_SIGNATURE: "signature",
    pymupdf.PDF_WIDGET_TYPE_BUTTON: "button",
}
DATE_FMT = "dd.mm.yyyy"


def _vis(page: pymupdf.Page, r) -> list:
    rr = (pymupdf.Rect(r) * page.rotation_matrix).normalize() if page.rotation else pymupdf.Rect(r)
    return [round(rr.x0, 2), round(rr.y0, 2), round(rr.x1, 2), round(rr.y1, 2)]


def page_fields(page: pymupdf.Page) -> list[dict]:
    """Поля страницы для интерфейса (рамки — в видимых координатах)."""
    out = []
    for w in page.widgets() or []:
        t = TYPES.get(w.field_type, "other")
        fmt = (w.script_format or "") + (w.script_stroke or "")
        f = {"xref": w.xref, "name": w.field_name or "", "type": t, "rect": _vis(page, w.rect),
             "value": w.field_value, "label": w.field_label or "", "flags": w.field_flags,
             "readonly": bool(w.field_flags & 1), "required": bool(w.field_flags & 2),
             "size": round(w.text_fontsize or 0, 1), "maxlen": w.text_maxlen or 0}
        if t == "text":
            f["multiline"] = bool(w.field_flags & pymupdf.PDF_TX_FIELD_IS_MULTILINE)
            m = re.search(r"AFDate_(?:Format|Keystroke)Ex\(\"([^\"]+)\"", fmt)
            df = m.group(1) if m else date_format(page.parent, w.xref)
            if df:
                f["type"], f["date_fmt"] = "date", df
        if t in ("check", "radio"):
            on = w.on_state()
            f["on"] = on if isinstance(on, str) else "Yes"
            f["value"] = w.field_value not in (False, "Off", "", None)
        if t in ("combo", "list"):
            f["options"] = [o if isinstance(o, str) else o[1] for o in (w.choice_values or [])]
        if t == "signature":
            f["signed"] = page.parent.xref_get_key(_field_xref(page.parent, w.xref), "V")[0] not in ("null", "")
        out.append(f)
    return out


def form_fields(path: str) -> dict:
    """Все поля документа: {"pages": [[поля стр.1], …], "count": N}."""
    with pymupdf.open(path) as doc:
        pages = [page_fields(p) for p in doc]
    return {"pages": pages, "count": sum(len(p) for p in pages)}


# ====================================================================== применение правок
def _value_for(w: pymupdf.Widget, v):
    t = w.field_type
    if t == pymupdf.PDF_WIDGET_TYPE_CHECKBOX:
        return w.on_state() if v else "Off"
    if t == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
        return bool(v)
    return "" if v is None else str(v)


def apply_form_edits(page: pymupdf.Page, edits: list[dict], derot) -> None:
    vals = [e for e in edits if e["type"] == "formval"]
    if vals:
        by_xref = {int(e["xref"]): e for e in vals if e.get("xref")}
        by_name = {e["name"]: e for e in vals if e.get("name")}
        for w in page.widgets() or []:
            e = by_xref.get(w.xref) or (by_name.get(w.field_name) if w.field_type != pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON else None)
            if not e:
                continue
            if w.field_type == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
                w.field_value = bool(e.get("value"))
            else:
                w.field_value = _value_for(w, e.get("value"))
            w.update()
    for e in edits:
        if e["type"] == "field":
            add_field(page, e, derot)


def _unique_name(doc: pymupdf.Document, base: str) -> str:
    names = {w.field_name for p in doc for w in (p.widgets() or [])}
    base = base.strip().replace(".", "_") or L("Поле")     # точка в имени поля PDF — разделитель иерархии
    if base not in names:
        return base
    k = 2
    while f"{base}_{k}" in names:
        k += 1
    return f"{base}_{k}"


def add_field(page: pymupdf.Page, e: dict, derot) -> pymupdf.Widget:
    ft = e.get("ftype", "text")
    w = pymupdf.Widget()
    w.rect = derot(e["rect"])
    w.field_name = _unique_name(page.parent, e.get("name") or L({"check": "Флажок", "date": "Дата", "signature": "Подпись",
                                                                    "combo": "Список"}.get(ft, "Поле")))
    if e.get("tooltip"):
        w.field_label = e["tooltip"]
    size = float(e.get("size") or 0)
    w.text_fontsize = size
    w.text_font = "Helv"
    w.border_color = (0.45, 0.55, 0.75)
    w.border_width = 0.8
    w.fill_color = (0.94, 0.96, 1.0)
    flags = 0
    if e.get("readonly"):
        flags |= 1
    if e.get("required"):
        flags |= 2
    value = e.get("value")
    if ft in ("text", "date"):
        w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        if e.get("multiline"):
            flags |= pymupdf.PDF_TX_FIELD_IS_MULTILINE
        if e.get("maxlen"):
            w.text_maxlen = int(e["maxlen"])
        w.field_value = "" if value is None else str(value)
    elif ft == "check":
        w.field_type = pymupdf.PDF_WIDGET_TYPE_CHECKBOX
        w.field_value = bool(value)
        w.text_font = "ZaDb"
    elif ft == "radio":
        w.field_type = pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON
        w.field_value = bool(value)
        w.text_font = "ZaDb"
    elif ft in ("combo", "list"):
        w.field_type = pymupdf.PDF_WIDGET_TYPE_COMBOBOX if ft == "combo" else pymupdf.PDF_WIDGET_TYPE_LISTBOX
        opts = [o for o in (e.get("options") or []) if str(o).strip()] or ["—"]
        w.choice_values = opts
        w.field_value = str(value) if value in opts else opts[0]
    elif ft == "signature":
        w.field_type = pymupdf.PDF_WIDGET_TYPE_SIGNATURE
        w.fill_color = (0.97, 0.98, 1.0)
    else:
        raise ValueError(f"Неизвестный тип поля: {ft}")
    w.field_flags = flags
    page.add_widget(w)
    # PyMuPDF пишет не-ASCII имя поля байтами UTF-8 без метки — по стандарту PDF нужна UTF-16BE с BOM
    # (иначе Acrobat показывает «кракозябры», а pyHanko не может найти поле подписи)
    fx = _field_xref(page.parent, w.xref)
    for key, val in (("T", w.field_name), ("TU", e.get("tooltip") or "")):
        if val and not val.isascii():
            page.parent.xref_set_key(fx, key, "<FEFF" + val.encode("utf-16-be").hex().upper() + ">")
    if ft == "date":                                # сценарии формата Acrobat — в словарь поля (/AA)
        fmt = e.get("date_fmt") or DATE_FMT
        set_date_format(page.parent, w.xref, fmt)
    return w


def _field_xref(doc: pymupdf.Document, xref: int) -> int:
    k, v = doc.xref_get_key(xref, "Parent")
    return int(v.split()[0]) if k == "xref" else xref


def set_date_format(doc: pymupdf.Document, widget_xref: int, fmt: str = DATE_FMT):
    f = _field_xref(doc, widget_xref)
    def js(s):
        return "(" + s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"
    fmt_js = js('AFDate_FormatEx("%s");' % fmt)
    key_js = js('AFDate_KeystrokeEx("%s");' % fmt)
    doc.xref_set_key(f, "AA", f"<</F<</S/JavaScript/JS{fmt_js}>>/K<</S/JavaScript/JS{key_js}>>>>")


def date_format(doc: pymupdf.Document, widget_xref: int) -> Optional[str]:
    for x in (widget_xref, _field_xref(doc, widget_xref)):
        k, v = doc.xref_get_key(x, "AA/F/JS")
        if k == "xref":
            v = doc.xref_stream(int(v.split()[0])).decode("latin-1", "replace")
        m = re.search(r"AFDate_(?:Format|Keystroke)Ex\(\"([^\"]+)\"", v or "")
        if m:
            return m.group(1)
    return None


# ====================================================================== распознавание полей в «плоской» форме
LABEL_DATE = re.compile(r"дата|date|число|г\.\s*р\.|рожд", re.I)
LABEL_SIGN = re.compile(r"подпис|signature|sign\b", re.I)
LABEL_CHECK = "☐□❏❑❒◻▢"


def _label(words: list, x: float, yc: float, h: float) -> str:
    """Подпись поля — слова слева на той же строке (до 4 последних)."""
    row = [w for w in words if abs((w[1] + w[3]) / 2 - yc) < h * 0.6 and w[2] <= x + 1 and x - w[2] < 260]
    row.sort(key=lambda w: w[0])
    txt = " ".join(w[4] for w in row[-4:]).strip(" :_.…")
    return re.sub(r"_+", "", txt).strip(" :")[:40]


def detect_fields(src: str, index: int) -> dict:
    """Кандидаты в поля: подчёркивания «____», линии для подписи, пустые клетки рядом с подписью,
    квадратики-флажки. Рамки — в видимых координатах; существующие поля пропускаются."""
    with pymupdf.open(src) as doc:
        page = doc[index]
        m = page.rotation_matrix if page.rotation else None

        def V(r):
            return (pymupdf.Rect(r) * m if m else pymupdf.Rect(r)).normalize()
        existing = [V(w.rect) for w in page.widgets() or []]
        words = [[*V(w[:4]), w[4]] for w in page.get_text("words")]
        text_words = [w for w in words if not re.fullmatch(r"_+[.:,]?", w[4])]
        out: list[dict] = []

        def free(r: pymupdf.Rect) -> bool:
            return not any((r & x).get_area() > r.get_area() * 0.3 for x in existing + [pymupdf.Rect(f["rect"]) for f in out])

        def add(ft, r: pymupdf.Rect, label: str):
            if r.width < 6 or r.height < 6 or not free(r):
                return
            if ft == "text" and LABEL_SIGN.search(label):
                ft = "signature"
            elif ft == "text" and LABEL_DATE.search(label):
                ft = "date"
            out.append({"ftype": ft, "rect": [round(v, 2) for v in r], "name": label or None, "label": label})

        # 1) подчёркивания в тексте: «ФИО: ________»
        for b in page.get_text("rawdict")["blocks"]:
            for ln in b.get("lines", []):
                for s in ln["spans"]:
                    chars = s["chars"]
                    i = 0
                    while i < len(chars):
                        if chars[i]["c"] == "_":
                            j = i
                            while j + 1 < len(chars) and chars[j + 1]["c"] == "_":
                                j += 1
                            if j - i + 1 >= 4:
                                x0, x1 = chars[i]["bbox"][0], chars[j]["bbox"][2]
                                base = chars[i]["origin"][1]
                                hh = max(10.0, s["size"] * 1.25)
                                r = V((x0, base - hh + 1.5, x1, base + 1.5))
                                add("text", r, _label(text_words, r.x0, (r.y0 + r.y1) / 2, r.height))
                            i = j + 1
                        else:
                            if chars[i]["c"] in LABEL_CHECK:
                                r = V(chars[i]["bbox"])
                                sq = min(r.width, r.height)
                                c = pymupdf.Rect(r.x0, (r.y0 + r.y1) / 2 - sq / 2, r.x0 + sq, (r.y0 + r.y1) / 2 + sq / 2)
                                add("check", c, _label(text_words, c.x1 + 200, (c.y0 + c.y1) / 2, c.height) or L("Флажок"))
                            i += 1
        # 2) векторные линии и прямоугольники
        hlines, boxes = [], []
        for d in page.get_drawings():
            for it in d["items"]:
                if it[0] == "l":
                    r = V(pymupdf.Rect(it[1], it[2]))
                    if r.height < 1.2 and r.width >= 36:
                        hlines.append(r)
                elif it[0] == "re":
                    r = V(it[1])
                    if r.height < 1.6 and r.width >= 36:
                        hlines.append(r)
                    else:
                        boxes.append(r)
        for r in hlines:
            above = pymupdf.Rect(r.x0 + 1, r.y0 - 14, r.x1 - 1, r.y0 - 0.5)
            if any(pymupdf.Rect(w[:4]).intersects(above) for w in text_words):
                continue                                          # текст над линией — это уже заполненная строка
            label = _label(text_words, r.x0, r.y0 - 5, 12)
            if not label:
                continue                                          # линия без подписи — скорее элемент оформления
            hh = 16.0
            add("text", pymupdf.Rect(r.x0, r.y0 - hh, r.x1, r.y0 - 0.3), label)
        for r in boxes:
            sq = r.width
            if 5.5 <= sq <= 18 and abs(r.width - r.height) < 1.5:
                inside = [w for w in text_words if pymupdf.Rect(w[:4]).intersects(r)]
                if not inside:
                    lab = " ".join(w[4] for w in sorted([w for w in text_words if abs((w[1] + w[3]) / 2 - (r.y0 + r.y1) / 2) < sq
                                                         and 0 <= w[0] - r.x1 < 120], key=lambda w: w[0])[:4])
                    add("check", r, lab[:40] or L("Флажок"))
                continue
            if r.width >= 40 and 12 <= r.height <= 48:
                if any(pymupdf.Rect(w[:4]).intersects(r) for w in text_words):
                    continue
                # клетка таблицы: слева вплотную — клетка с подписью
                left = [w for w in text_words if abs((w[1] + w[3]) / 2 - (r.y0 + r.y1) / 2) < r.height / 2
                        and r.x0 - 200 < w[2] <= r.x0 + 1]
                if left:
                    label = " ".join(w[4] for w in sorted(left, key=lambda w: w[0])[-4:]).strip(" :")[:40]
                    add("text", pymupdf.Rect(r.x0 + 1.5, r.y0 + 1.5, r.x1 - 1.5, r.y1 - 1.5), label)
        out.sort(key=lambda f: (round(f["rect"][1] / 4), f["rect"][0]))
        return {"fields": out}
