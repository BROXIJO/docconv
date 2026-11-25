"""Сравнение двух версий документа: страницы сопоставляются по содержимому (вставленные и удалённые
страницы не сдвигают сравнение остальных), внутри пары — отличия по словам и по изображению.

Отличия по изображению — участки, где растр страниц расходится, а текст не менялся (печати,
подписи, линии, картинки). Координаты — пункты видимой страницы (верх-лево).
"""
from __future__ import annotations

import difflib
import hashlib
import re
import time
from typing import Callable, Optional

import numpy as np
import pymupdf
from .i18n import t as L

Progress = Optional[Callable[[int, int, str], None]]
VIS_DPI = 72              # растр для сравнения изображений: 1 пиксель = 1 пункт
CELL = 6                  # клетка сетки участков, пт


def _words(page: pymupdf.Page) -> list:
    m = page.rotation_matrix if page.rotation else None
    out = []
    for w in page.get_text("words", sort=True):
        t = w[4].replace("\xa0", " ").replace("­", "").strip()
        if not t:
            continue
        r = (pymupdf.Rect(w[:4]) * m).normalize() if m else pymupdf.Rect(w[:4])
        out.append((t, [round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)]))
    return out


def _gray(page: pymupdf.Page) -> np.ndarray:
    pix = page.get_pixmap(dpi=VIS_DPI, colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)


def _signature(page: pymupdf.Page, words: list) -> str:
    if words:
        return "t:" + " ".join(w for w, _ in words)[:4000]
    g = _gray(page)
    small = g[:: max(1, g.shape[0] // 16), :: max(1, g.shape[1] // 12)]
    return "i:" + hashlib.md5((small > 128).tobytes()).hexdigest()


def _similar(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if a[:2] != b[:2]:
        return 0.0
    return difflib.SequenceMatcher(None, a[2:600], b[2:600], autojunk=False).ratio()


def _align(sa: list[str], sb: list[str]) -> list[tuple]:
    """Пары страниц (ia | None, ib | None): равные — по совпадению, остальные внутри блоков —
    динамическим выравниванием по похожести текста."""
    pairs = []
    sm = difflib.SequenceMatcher(None, sa, sb, autojunk=False)
    for op, a0, a1, b0, b1 in sm.get_opcodes():
        if op == "equal":
            pairs += [(a0 + k, b0 + k) for k in range(a1 - a0)]
            continue
        A, B = list(range(a0, a1)), list(range(b0, b1))
        if not A or not B:
            pairs += [(i, None) for i in A] + [(None, j) for j in B]
            continue
        if len(A) * len(B) > 4000:                              # большой блок — по порядку
            n = min(len(A), len(B))
            pairs += [(A[k], B[k]) for k in range(n)] + [(i, None) for i in A[n:]] + [(None, j) for j in B[n:]]
            continue
        # Нидлман — Вунш: пара даёт похожесть, пропуск — штраф 0,35
        n, m = len(A), len(B)
        S = np.zeros((n + 1, m + 1))
        T = np.zeros((n + 1, m + 1), dtype=np.int8)
        gap = 0.35
        for i in range(1, n + 1):
            S[i, 0], T[i, 0] = -gap * i, 1
        for j in range(1, m + 1):
            S[0, j], T[0, j] = -gap * j, 2
        for i in range(1, n + 1):
            for j in range(1, m + 1):
                c = [S[i - 1, j - 1] + _similar(sa[A[i - 1]], sb[B[j - 1]]), S[i - 1, j] - gap, S[i, j - 1] - gap]
                k = int(np.argmax(c))
                S[i, j], T[i, j] = c[k], k
        i, j, seq = n, m, []
        while i or j:
            t = T[i, j] if i and j else (1 if i else 2)
            if t == 0:
                seq.append((A[i - 1], B[j - 1])); i -= 1; j -= 1
            elif t == 1:
                seq.append((A[i - 1], None)); i -= 1
            else:
                seq.append((None, B[j - 1])); j -= 1
        pairs += seq[::-1]
    return pairs


def _merge_rects(rects: list) -> list:
    """Рамки слов одной строки, идущие подряд, — в одну."""
    out = []
    for r in rects:
        if out:
            p = out[-1]
            if abs((p[1] + p[3]) / 2 - (r[1] + r[3]) / 2) < (p[3] - p[1]) * 0.5 and -2 < r[0] - p[2] < 12:
                p[0], p[1], p[2], p[3] = min(p[0], r[0]), min(p[1], r[1]), max(p[2], r[2]), max(p[3], r[3])
                continue
        out.append(list(r))
    return out


def _text_diff(wa: list, wb: list):
    sm = difflib.SequenceMatcher(None, [w for w, _ in wa], [w for w, _ in wb], autojunk=False)
    dels, ins, changes = [], [], []
    for op, a0, a1, b0, b1 in sm.get_opcodes():
        if op == "equal":
            continue
        ra = _merge_rects([r for _, r in wa[a0:a1]])
        rb = _merge_rects([r for _, r in wb[b0:b1]])
        dels += ra
        ins += rb
        changes.append({"kind": {"replace": "change", "delete": "delete", "insert": "insert"}[op],
                        "old": " ".join(w for w, _ in wa[a0:a1])[:300], "new": " ".join(w for w, _ in wb[b0:b1])[:300],
                        "a": ra, "b": rb})
    return dels, ins, changes


def _visual_regions(ga: np.ndarray, gb: np.ndarray, skip: list, sx: float, sy: float) -> list:
    """Участки расхождения растров (клетки CELL пт, объединённые по соседству), вне областей skip."""
    h = min(ga.shape[0], gb.shape[0])
    w = min(ga.shape[1], gb.shape[1])
    diff = np.abs(ga[:h, :w].astype(np.int16) - gb[:h, :w].astype(np.int16)) > 48
    if not diff.any():
        return []
    for r in skip:                                          # области изменённого текста уже показаны
        x0, y0 = max(0, int(r[0] * sx) - 2), max(0, int(r[1] * sy) - 2)
        x1, y1 = min(w, int(r[2] * sx) + 3), min(h, int(r[3] * sy) + 3)
        diff[y0:y1, x0:x1] = False
    ch, cw = (h + CELL - 1) // CELL, (w + CELL - 1) // CELL
    pad = np.zeros((ch * CELL, cw * CELL), dtype=bool)
    pad[:h, :w] = diff
    cells = pad.reshape(ch, CELL, cw, CELL).sum(axis=(1, 3)) >= 3
    if not cells.any():
        return []
    # связные группы клеток (8 соседей) — обход в ширину по сетке
    seen = np.zeros_like(cells)
    regions = []
    for y, x in zip(*np.nonzero(cells)):
        if seen[y, x]:
            continue
        stack, y0, y1, x0, x1 = [(y, x)], y, y, x, x
        seen[y, x] = True
        while stack:
            cy, cx = stack.pop()
            y0, y1, x0, x1 = min(y0, cy), max(y1, cy), min(x0, cx), max(x1, cx)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < ch and 0 <= nx < cw and cells[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        regions.append([round(x0 * CELL / sx, 1), round(y0 * CELL / sy, 1),
                        round((x1 + 1) * CELL / sx, 1), round((y1 + 1) * CELL / sy, 1)])
    return regions


def compare(a: str, b: str, text: bool = True, visual: bool = True, progress: Progress = None) -> dict:
    """Сравнить два PDF. Результат: пары страниц с отличиями и общий итог."""
    t0 = time.time()
    da, db = pymupdf.open(a), pymupdf.open(b)
    try:
        wa = [_words(p) for p in da]
        wb = [_words(p) for p in db]
        if progress:
            progress(0, max(1, da.page_count), L("Сопоставление страниц"))
        pairs = _align([_signature(p, w) for p, w in zip(da, wa)], [_signature(p, w) for p, w in zip(db, wb)])
        out = []
        stats = {"pages_a": da.page_count, "pages_b": db.page_count, "same": 0, "changed": 0, "added": 0, "removed": 0,
                 "text_changes": 0, "visual_changes": 0}
        for k, (ia, ib) in enumerate(pairs):
            item = {"a": ia, "b": ib, "status": "same", "del": [], "ins": [], "vis_a": [], "vis_b": [], "changes": []}
            if ia is None:
                item["status"] = "added"; stats["added"] += 1
            elif ib is None:
                item["status"] = "removed"; stats["removed"] += 1
            else:
                pa, pb = da[ia], db[ib]
                if text:
                    item["del"], item["ins"], item["changes"] = _text_diff(wa[ia], wb[ib])
                if visual:
                    ga, gb = _gray(pa), _gray(pb)
                    if abs(pa.rect.width - pb.rect.width) > 1 or abs(pa.rect.height - pb.rect.height) > 1:
                        item["changes"].append({"kind": "size", "old": f"{pa.rect.width:.0f}×{pa.rect.height:.0f}",
                                                "new": f"{pb.rect.width:.0f}×{pb.rect.height:.0f}", "a": [], "b": []})
                    else:
                        sx = ga.shape[1] / pa.rect.width
                        sy = ga.shape[0] / pa.rect.height
                        regs = _visual_regions(ga, gb, item["del"] + item["ins"], sx, sy)
                        item["vis_a"] = item["vis_b"] = regs
                        for r in regs:
                            item["changes"].append({"kind": "visual", "old": "", "new": "", "a": [r], "b": [r]})
                n_text = sum(1 for c in item["changes"] if c["kind"] in ("change", "delete", "insert"))
                n_vis = sum(1 for c in item["changes"] if c["kind"] in ("visual", "size"))
                stats["text_changes"] += n_text
                stats["visual_changes"] += n_vis
                if n_text or n_vis:
                    item["status"] = "changed"; stats["changed"] += 1
                else:
                    stats["same"] += 1
            out.append(item)
            if progress and k % 5 == 0:
                progress(k + 1, len(pairs), L("Сравнение страниц"))
        sizes_a = [[p.rect.width, p.rect.height] for p in da]
        sizes_b = [[p.rect.width, p.rect.height] for p in db]
    finally:
        da.close()
        db.close()
    return {"pairs": out, "summary": stats, "sizes_a": sizes_a, "sizes_b": sizes_b, "a": a, "b": b,
            "seconds": round(time.time() - t0, 3)}


def compare_report(result: dict, out: str, title_a: str = "", title_b: str = "",
                   only_changed: bool = True) -> dict:
    """Отчёт PDF: сводка и развороты «было | стало» с подсветкой отличий."""
    from .edits import font_file
    font = font_file("Arial")[0]
    bold = font_file("Arial", True)[0]
    da, db = pymupdf.open(result["a"]), pymupdf.open(result["b"])
    rep = pymupdf.open()
    RED, GREEN, ORANGE = (0.86, 0.15, 0.15), (0.1, 0.6, 0.25), (0.95, 0.55, 0.05)
    s = result["summary"]
    title_a, title_b = title_a or L("Версия 1"), title_b or L("Версия 2")
    W, H = 842, 595
    pg = rep.new_page(width=W, height=H)
    y = 60
    pg.insert_text((40, y), L("Сравнение документов"), fontsize=22, fontname="B", fontfile=bold)
    y += 34
    for line in (L("Было: {} ({} стр.)", title_a, s["pages_a"]), L("Стало: {} ({} стр.)", title_b, s["pages_b"]), "",
                 L("Страниц без изменений: {}", s["same"]), L("Изменено страниц: {}", s["changed"]),
                 L("Добавлено страниц: {}", s["added"]), L("Удалено страниц: {}", s["removed"]),
                 L("Изменений текста: {}", s["text_changes"]), L("Изменений изображения: {}", s["visual_changes"]), "",
                 L("Красным — удалённый или заменённый текст, зелёным — новый, оранжевым — изменения изображения.")):
        pg.insert_text((40, y), line, fontsize=12, fontname="R", fontfile=font)
        y += 20
    for item in result["pairs"]:
        if only_changed and item["status"] == "same":
            continue
        pg = rep.new_page(width=W, height=H)
        ia, ib = item["a"], item["b"]
        head = (L("Стр. {}  →  стр. {}: ", ia + 1 if ia is not None else "—", ib + 1 if ib is not None else "—")
                + {"added": L("страница добавлена"), "removed": L("страница удалена"), "same": L("без изменений")}.get(
                    item["status"], L("изменений {}", len(item["changes"]))))
        pg.insert_text((24, 26), head, fontsize=12, fontname="B", fontfile=bold)
        boxes = [pymupdf.Rect(20, 40, W / 2 - 8, H - 16), pymupdf.Rect(W / 2 + 8, 40, W - 20, H - 16)]
        for side, (doc, idx, box) in enumerate(((da, ia, boxes[0]), (db, ib, boxes[1]))):
            pg.draw_rect(box, color=(0.8, 0.82, 0.86), width=0.6)
            if idx is None:
                pg.insert_text((box.x0 + 12, box.y0 + 24), L("нет страницы"), fontsize=11, fontname="R", fontfile=font,
                               color=(0.5, 0.5, 0.5))
                continue
            src = doc[idx]
            sw, sh = src.rect.width, src.rect.height
            k = min(box.width / sw, box.height / sh)
            tgt = pymupdf.Rect(box.x0, box.y0, box.x0 + sw * k, box.y0 + sh * k)
            pg.show_pdf_page(tgt, doc, idx)
            marks = ([(r, RED) for r in item["del"]] + [(r, ORANGE) for r in item["vis_a"]]) if side == 0 else \
                ([(r, GREEN) for r in item["ins"]] + [(r, ORANGE) for r in item["vis_b"]])
            for r, col in marks:
                rr = pymupdf.Rect(tgt.x0 + r[0] * k - 1, tgt.y0 + r[1] * k - 1, tgt.x0 + r[2] * k + 1, tgt.y0 + r[3] * k + 1)
                pg.draw_rect(rr, color=col, fill=col, fill_opacity=0.18, width=0.9)
    rep.save(out, garbage=3, deflate=True)
    n = rep.page_count
    rep.close(); da.close(); db.close()
    return {"path": out, "pages": n}
