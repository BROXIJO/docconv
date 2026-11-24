"""Прототип: вывод геометрии элементов страницы PDF и сверка с эталоном.

Примеры:
  .venv\\Scripts\\python.exe tools\\inspect_pdf.py tests\\samples\\02_drawing_gost.pdf
  .venv\\Scripts\\python.exe tools\\inspect_pdf.py tests\\samples\\01_spec.pdf --truth --png --json
  .venv\\Scripts\\python.exe tools\\inspect_pdf.py --all      # все тестовые файлы, метрики + отчёт
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from docconv.geometry import merge_segments  # noqa: E402
from docconv.model import DocumentModel, PageModel  # noqa: E402
from docconv.pdf_parser import parse_pdf  # noqa: E402

SAMPLES = ROOT / "tests" / "samples"
OUT = ROOT / "out" / "parser"
DASHES = str.maketrans({"‐": "-", "‑": "-", "−": "-"})


# ---------------------------------------------------------------- вывод
def print_page(doc: DocumentModel, pm: PageModel, max_lines: int | None = None) -> None:
    print(f"\n=== {Path(doc.path).name}, стр. {pm.index + 1}: {pm.width_mm:.2f} × {pm.height_mm:.2f} мм, "
          f"поворот {pm.rotation}°, скан: {'да — ' + pm.scan_reason if pm.is_scan else 'нет'}")
    print("\nШрифты:")
    for x in pm.font_xrefs:
        f = doc.fonts[x]
        print(f"  xref {f.xref:<4} {f.base_font:<28} {f.font_type:<9} "
              f"{'встроен' if f.embedded else 'НЕ ВСТРОЕН'}{' (подмножество)' if f.subset else ''}"
              f"{'  полужирный' if f.bold else ''}{'  курсив' if f.italic else ''}")
    lines = pm.lines()
    print(f"\nТекстовые строки: {len(lines)} (символов {pm.char_count})")
    print(f"  {'x0':>7} {'y0':>7} {'x1':>7} {'y1':>7} {'базов.':>7}  {'шрифт':<24} {'кегль':>5} {'цвет':<8} текст")
    for ln in lines[:max_lines]:
        s = ln.spans[0]
        style = ("Ж" if s.bold else "") + ("К" if s.italic else "")
        print(f"  {ln.bbox[0]:7.2f} {ln.bbox[1]:7.2f} {ln.bbox[2]:7.2f} {ln.bbox[3]:7.2f} {ln.baseline:7.2f}  "
              f"{(s.font + (' ' + style if style else ''))[:24]:<24} {s.size_pt:5.1f} {s.color:<8} {ln.text}")
    if max_lines and len(lines) > max_lines:
        print(f"  … ещё {len(lines) - max_lines}")
    merged = merge_segments(pm.segments)
    cnt = {o: sum(1 for s in merged if s.orient == o) for o in "HVD"}
    print(f"\nЛинии: исходных отрезков {len(pm.segments)}, после слияния {len(merged)} "
          f"(горизонт. {cnt['H']}, вертик. {cnt['V']}, наклонных {cnt['D']}); векторных путей {len(pm.paths)}")
    print(f"  {'ориент':<6} {'x0':>7} {'y0':>7} {'x1':>7} {'y1':>7} {'длина':>7} {'толщ.':>6}  тип")
    for s in sorted(merged, key=lambda s: (s.orient, s.y0, s.x0))[:max_lines]:
        print(f"  {s.orient:<6} {s.x0:7.2f} {s.y0:7.2f} {s.x1:7.2f} {s.y1:7.2f} {s.length:7.2f} {s.width_mm:6.2f}  "
              f"{'штрихпунктир' if s.dashed else 'сплошная'}{' (заливка)' if s.from_fill else ''}")
    if max_lines and len(merged) > max_lines:
        print(f"  … ещё {len(merged) - max_lines}")
    curves = [p for p in pm.paths if any(it[0] == "c" for it in p.items)]
    if curves:
        print(f"\nКривые (окружности, дуги): {len(curves)}")
        for p in curves:
            print(f"  bbox ({p.bbox[0]:.2f}, {p.bbox[1]:.2f}) – ({p.bbox[2]:.2f}, {p.bbox[3]:.2f}), "
                  f"толщ. {p.width_mm:.2f} мм, заливка {p.fill or 'нет'}")
    print(f"\nИзображения: {len(pm.images)}")
    for im in pm.images:
        b = im.bbox
        print(f"  ({b[0]:.2f}, {b[1]:.2f}) – ({b[2]:.2f}, {b[3]:.2f}) мм, {im.width_px}×{im.height_px} px, "
              f"{im.colorspace}, прозрачность: {'да' if im.has_alpha else 'нет'}, поворот {im.angle_deg}°")


# ---------------------------------------------------------------- сверка с эталоном
def check_truth(pm: PageModel, truth: dict) -> dict:
    res: dict = {"page_size_err_mm": round(max(abs(pm.width_mm - truth["page"]["width_mm"]),
                                                abs(pm.height_mm - truth["page"]["height_mm"])), 4)}
    # --- текст: ищем последовательность символов в строках
    lines = []
    for ln in pm.lines():
        chars = [c for s in ln.spans for c in s.chars]
        base = [s.origin[1] for s in ln.spans for _ in s.chars]
        # для сравнения варианты дефиса считаем одинаковыми (в модели они сохраняются как есть)
        lines.append(("".join(c.c for c in chars).translate(DASHES), chars, base))
    dx, dy, dw, missing = [], [], [], []
    if not pm.is_scan:
        for t in truth["texts"]:
            best = None
            for text, chars, base in lines:
                start = text.find(t["text"])
                while start >= 0:
                    c0, c1 = chars[start], chars[start + len(t["text"]) - 1]
                    ex = c0.x0 - t["x_mm"]
                    ey = base[start] - t["baseline_mm"]
                    ew = (c1.x1 - c0.x0) - t["width_mm"]
                    score = abs(ex) + abs(ey)
                    if score < 5 and (best is None or score < best[0]):
                        best = (score, ex, ey, ew)
                    start = text.find(t["text"], start + 1)
            if best:
                dx.append(abs(best[1])); dy.append(abs(best[2])); dw.append(abs(best[3]))
            else:
                missing.append(t["text"])
    res["text"] = {"total": len(truth["texts"]), "matched": len(dx), "missing": missing[:10],
                   **stats("dx", dx), **stats("dy", dy), **stats("dwidth", dw)}
    # --- линии
    merged = merge_segments(pm.segments)
    pos_err, uncovered, w_err, miss_seg = [], [], [], 0
    for ts in truth["segments"]:
        if abs(ts["y0"] - ts["y1"]) < 1e-6:
            o, pos, a, b = "H", ts["y0"], min(ts["x0"], ts["x1"]), max(ts["x0"], ts["x1"])
        elif abs(ts["x0"] - ts["x1"]) < 1e-6:
            o, pos, a, b = "V", ts["x0"], min(ts["y0"], ts["y1"]), max(ts["y0"], ts["y1"])
        else:
            continue
        best = None
        for s in merged:
            if s.orient != o or s.dashed != ts["dashed"]:
                continue
            sp, sa, sb = (s.y0, s.x0, s.x1) if o == "H" else (s.x0, s.y0, s.y1)
            ov = min(b, sb) - max(a, sa)
            if abs(sp - pos) <= 1.0 and ov > 0:
                cand = (abs(sp - pos), (b - a) - ov, abs(s.width_mm - ts["width_mm"]))
                if best is None or cand < best:
                    best = cand
        if best:
            pos_err.append(best[0]); uncovered.append(best[1]); w_err.append(best[2])
        else:
            miss_seg += 1
    res["lines"] = {"total": len(truth["segments"]), "matched": len(pos_err), "missing": miss_seg,
                    **stats("pos", pos_err), **stats("uncovered", uncovered), **stats("width", w_err)}
    # --- изображения
    img_err = []
    for ti in truth["images"]:
        tb = ti["bbox_mm"]
        errs = [max(abs(a - b) for a, b in zip(im.bbox, tb)) for im in pm.images]
        if errs:
            k = min(range(len(errs)), key=errs.__getitem__)
            img_err.append((errs[k], pm.images[k].has_alpha == ti["has_alpha"]))
    res["images"] = {"total": len(truth["images"]), "found": len(pm.images),
                     "bbox_err_max_mm": round(max((e for e, _ in img_err), default=0), 4),
                     "alpha_ok": all(ok for _, ok in img_err)}
    return res


def stats(name: str, v: list[float]) -> dict:
    if not v:
        return {}
    return {f"{name}_max_mm": round(max(v), 4), f"{name}_mean_mm": round(statistics.mean(v), 4)}


# ---------------------------------------------------------------- наложение
def render_overlay(path: str, pm: PageModel, out_png: Path, dpi: int = 110) -> None:
    pix = pymupdf.open(path)[pm.index].get_pixmap(dpi=dpi)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("RGBA")
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    k = dpi / 25.4
    for s in merge_segments(pm.segments):
        d.line([(s.x0 * k, s.y0 * k), (s.x1 * k, s.y1 * k)], fill=(230, 30, 30, 200), width=2)
    for ln in pm.lines():
        b = ln.bbox
        d.rectangle([b[0] * k, b[1] * k, b[2] * k, b[3] * k], outline=(20, 90, 230, 220))
        d.line([(b[0] * k, ln.baseline * k), (b[2] * k, ln.baseline * k)], fill=(20, 170, 70, 200))
    for im in pm.images:
        b = im.bbox
        d.rectangle([b[0] * k, b[1] * k, b[2] * k, b[3] * k], outline=(240, 140, 0, 255), width=3)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    Image.alpha_composite(img, layer).convert("RGB").save(out_png)


# ---------------------------------------------------------------- main
def run(path: Path, page: int, args) -> dict | None:
    doc = parse_pdf(path, [page])
    pm = doc.pages[0]
    if not args.quiet:
        print_page(doc, pm, None if args.full else 40)
    if doc.issues:
        print("\nОтчёт о проблемах:")
        for i in doc.issues:
            print(f"  [{i.level}] {i.message}")
    if args.json:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{path.stem}.p{page + 1}.json").write_text(
            json.dumps(doc.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
    if args.png:
        render_overlay(str(path), pm, OUT / f"{path.stem}.p{page + 1}.overlay.png")
    truth_file = path.with_suffix(".truth.json")
    if args.truth and truth_file.exists():
        res = check_truth(pm, json.loads(truth_file.read_text(encoding="utf-8")))
        print("\nСверка с эталоном:", json.dumps(res, ensure_ascii=False, indent=1))
        return res
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf", nargs="?")
    ap.add_argument("--page", type=int, default=1, help="номер страницы, с 1")
    ap.add_argument("--truth", action="store_true", help="сверить с <файл>.truth.json")
    ap.add_argument("--png", action="store_true", help="картинка с наложением найденных элементов")
    ap.add_argument("--json", action="store_true", help="сохранить модель страницы в JSON")
    ap.add_argument("--full", action="store_true", help="не сокращать списки")
    ap.add_argument("--quiet", action="store_true", help="только отчёт и метрики")
    ap.add_argument("--all", action="store_true", help="прогнать все тестовые файлы")
    args = ap.parse_args()
    if args.all:
        args.truth = args.png = args.json = True
        summary = {}
        for p in sorted(SAMPLES.glob("*.pdf")):
            summary[p.name] = run(p, 0, args)
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "metrics.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nМетрики сохранены: {OUT / 'metrics.json'}")
    elif args.pdf:
        run(Path(args.pdf), args.page - 1, args)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
