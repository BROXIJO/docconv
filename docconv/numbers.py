"""Распознавание чисел, процентов и дат в тексте ячеек и подбор формата Excel.

Числа сохраняются как числа (для формул и сортировки), формат отображения
повторяет исходный: разделитель разрядов, число знаков после запятой, проценты, даты.
Коды и номера (ИНН, артикулы, «007») остаются текстом.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

SPACES = "    "
_SP = f"[{SPACES}]"
NUM = re.compile(
    rf"^(?P<sign>[-−–+]?)(?P<int>\d{{1,3}}(?:{_SP}\d{{3}})+|\d{{1,3}}(?:\.\d{{3}}){{2,}}|\d+)"
    rf"(?:(?P<dec>[,.])(?P<frac>\d+))?$")
PERCENT = re.compile(rf"^(?P<num>.+?){_SP}?%$")
DATE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})$")


@dataclass
class Parsed:
    value: Any
    kind: str            # number | percent | date | text
    number_format: str   # код формата Excel
    source: str


def parse_cell_text(text: str) -> Parsed:
    s = text.strip()
    if not s:
        return Parsed(None, "text", "General", text)
    m = DATE.match(s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
        yy = int(y) + (2000 if len(y) == 2 and int(y) < 70 else 1900 if len(y) == 2 else 0)
        try:
            return Parsed(datetime(yy, mo, d), "date", "DD.MM.YYYY" if len(y) == 4 else "DD.MM.YY", text)
        except ValueError:
            pass
    m = PERCENT.match(s)
    if m:
        p = _number(m.group("num"))
        if p:
            v, decimals, _ = p
            return Parsed(round(v / 100, decimals + 2), "percent",
                          "0" + ("." + "0" * decimals if decimals else "") + "%", text)
    p = _number(s)
    if p:
        v, decimals, grouped = p
        fmt = ("#,##0" if grouped else "0") + ("." + "0" * decimals if decimals else "")
        return Parsed(v, "number", fmt, text)
    return Parsed(s, "text", "@" if s[0].isdigit() else "General", text)


def _number(s: str):
    s = s.strip()
    m = NUM.match(s)
    if not m:
        return None
    ip = m.group("int")
    digits = re.sub(r"\D", "", ip)
    grouped = len(digits) != len(ip)
    if len(digits) > 1 and digits[0] == "0" and not m.group("frac"):
        return None                     # «007» — код
    if not grouped and not m.group("frac") and len(digits) >= 10:
        return None                     # ИНН, ОГРН, телефоны
    dec, frac = m.group("dec"), m.group("frac")
    if dec == "." and grouped and "." in ip:
        return None
    v = float(digits + ("." + frac if frac else ""))
    if m.group("sign") in ("-", "−", "–"):
        v = -v
    decimals = len(frac) if frac else 0
    if decimals == 0:
        v = int(v)
    return v, decimals, grouped


def apply_override(p: Parsed, override: dict) -> Parsed:
    """Ручная правка: {"type": "text"} или {"number_format": "0.000"}."""
    if override.get("type") == "text":
        return Parsed(p.source.strip(), "text", "@", p.source)
    if "number_format" in override:
        return Parsed(p.value, p.kind, override["number_format"], p.source)
    return p
