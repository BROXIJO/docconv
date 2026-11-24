"""Ядро операций со страницами: сборка, перестановка, поворот, вставка, объединение, разбиение.

Проверка результата — по тексту «Стр. N/T» на каждой странице. Замеры времени пишутся в
out/core/metrics.json.   .venv\\Scripts\\python.exe tests\\test_core_pages.py
"""
from __future__ import annotations

import json
import random
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402

from docconv.core import pages as P  # noqa: E402

D = ROOT / "tests" / "pages"
OUT = ROOT / "out" / "core"
results, metrics = [], {}


def check(name, cond, info=""):
    results.append(bool(cond))
    print(("OK   " if cond else "FAIL ") + name + (f" — {info}" if info else ""))


def labels(path) -> list[int]:
    out = []
    for t in P.page_texts(str(path), 200):
        m = re.search(r"Стр\.\s*(\d+)/", t)
        out.append(int(m.group(1)) if m else -1)
    return out


def refs(path, order=None, rotate=None):
    n = pymupdf.open(path).page_count
    order = order if order is not None else range(n)
    return [{"kind": "pdf", "src": str(path), "index": i, "rotate": (rotate or {}).get(i, 0)} for i in order]


def timed(key, fn, *a, **kw):
    t = time.time()
    r = fn(*a, **kw)
    metrics[key] = round(time.time() - t, 3)
    return r


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="docconv_core_"))
    for n in (1, 100, 1000):
        f = D / f"pages_{n}.pdf"
        inf = timed(f"info_{n}", P.info, str(f))
        check(f"[{n}] сведения о файле", inf["pages"] == n, f"{metrics[f'info_{n}']} с")
        if n == 1:
            continue
        # перестановка: случайный порядок + поворот каждой 7-й + удаление каждой 13-й + дубль первой
        rnd = random.Random(n)
        order = list(range(n))
        rnd.shuffle(order)
        order = [i for i in order if i % 13 != 5] + [order[0]]
        rot = {i: 90 for i in range(0, n, 7)}
        out = tmp / f"reorder_{n}.pdf"
        r = timed(f"reorder_save_{n}", P.assemble, refs(f, order, rot), str(out))
        got = labels(out)
        check(f"[{n}] перестановка/удаление/дубль сохранены верно", got == [i + 1 for i in order],
              f"{len(got)} стр. за {metrics[f'reorder_save_{n}']} с, {r['size'] / 2**20:.1f} МБ")
        d = pymupdf.open(out)
        rots = [d[k].rotation for k, i in enumerate(order) if i % 7 == 0]
        check(f"[{n}] повороты применены", rots and all(x == 90 for x in rots), f"{len(rots)} стр.")
        check(f"[{n}] закладки перенесены", len(d.get_toc()) > 0, f"{len(d.get_toc())} закладок")
        # обратный порядок (худший случай для «блоков»)
        out2 = tmp / f"reverse_{n}.pdf"
        timed(f"reverse_save_{n}", P.assemble, refs(f, list(reversed(range(n)))), str(out2))
        check(f"[{n}] обратный порядок", labels(out2) == list(range(n, 0, -1)), f"{metrics[f'reverse_save_{n}']} с")
    # пустые страницы, разделители, оглавление
    f = D / "pages_100.pdf"
    spec = refs(f, range(0, 10)) + [{"kind": "separator", "title": "Раздел 2: приложения"}] + \
        [{"kind": "blank", "width": 842, "height": 595}] + refs(f, range(10, 20))
    out = tmp / "sections.pdf"
    timed("sections_toc", P.assemble, spec, str(out), toc_page=True)
    d = pymupdf.open(out)
    first = d[0].get_text()
    check("разделитель, пустая альбомная страница, страница «Содержание»",
          "Содержание" in first and "приложения" in d[11].get_text() and d[12].rect.width > d[12].rect.height
          and any(l["kind"] == pymupdf.LINK_GOTO for l in d[0].get_links()), f"{d.page_count} стр.")
    # объединение разных типов
    parts = []
    for name in ("pages_1.pdf", "spec.docx", "spec.xlsx", "seal.png", "pages_100.pdf"):
        p = D / name
        if not p.exists():
            check(f"объединение: есть файл {name}", False)
            continue
        imp = timed(f"import_{name}", P.import_file, str(p))
        parts.append(imp)
        check(f"импорт {name} → страницы", imp["pages"] >= 1, f"{imp['pages']} стр. за {metrics[f'import_{name}']} с")
    merged = tmp / "merged.pdf"
    spec = [ref for imp in parts for ref in refs(imp["path"])]
    r = timed("merge_all", P.assemble, spec, str(merged))
    check("объединение PDF + DOCX + XLSX + PNG + PDF в один файл", r["pages"] == sum(i["pages"] for i in parts),
          f"{r['pages']} стр. за {metrics['merge_all']} с")
    # разбиение
    f = D / "pages_1000.pdf"
    base = refs(f)
    cases = [("range", "1-10, 25, 990-", [10, 1, 11]), ("every", 250, [250] * 4), ("bookmarks", 1, [50] * 20),
             ("text", {"pattern": "начало раздела"}, [50] * 20), ("size", 1.0, None), ("pages", None, [1] * 1000)]
    for mode, param, expect in cases:
        od = tmp / f"split_{mode}"
        try:
            r = timed(f"split_{mode}", P.split, base, mode, param, str(od), "doc")
            counts = [x["pages"] for x in r["files"]]
            ok = counts == expect if expect else (sum(counts) == 1000 and len(counts) <= 10 and
                                                  all(x["size"] <= 1.0 * 2**20 for x in r["files"]))
            # содержимое частей — подряд идущие страницы исходника
            if mode in ("every", "bookmarks", "text"):
                ok &= labels(r["files"][1]["path"])[0] == counts[0] + 1
            check(f"разбиение «{mode}»", ok, f"{len(counts)} файлов за {metrics[f'split_{mode}']} с"
                  + (f", размеры до {max(x['size'] for x in r['files']) / 2**20:.2f} МБ" if mode == "size" else ""))
        except Exception as e:
            check(f"разбиение «{mode}»", False, repr(e))
    try:
        P.parse_ranges("5-2", 10)
        check("ошибочный диапазон отклоняется", False)
    except ValueError:
        check("ошибочный диапазон отклоняется", True)

    (OUT / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = sum(results)
    print(f"\nИтого: {ok}/{len(results)}; замеры: {OUT / 'metrics.json'}")
    sys.exit(0 if ok == len(results) else 1)


if __name__ == "__main__":
    main()
