"""Конвейер: PDF → анализ геометрии → DOCX/XLSX → проверка наложением → отчёт.

  .venv\\Scripts\\python.exe -m docconv.convert файл.pdf [--out каталог] [--no-xlsx] [--no-verify]
"""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import ocr as ocr_mod
from .fonts import FontChoice, extract_embedded_fonts, resolve_fonts
from .layout import ImageL, PageLayout, analyze_page
from .model import DocumentModel, Issue
from .pdf_parser import parse_pdf


@dataclass
class Analysis:
    pdf_path: str
    model: DocumentModel
    layouts: list[PageLayout]
    fonts: dict[str, FontChoice]
    timings: dict = field(default_factory=dict)


def analyze(pdf_path: str | Path, use_ocr: bool = True) -> Analysis:
    pdf_path = str(pdf_path)
    t0 = time.time()
    model = parse_pdf(pdf_path)
    timings = {"parse_s": round(time.time() - t0, 2)}
    scan_layers: dict[int, list] = {}
    for pm in model.pages:
        if pm.is_scan:
            if use_ocr and ocr_mod.available():
                t = time.time()
                scan_layers[pm.index] = ocr_mod.ocr_page(pdf_path, pm, model)
                timings[f"ocr_p{pm.index + 1}_s"] = round(time.time() - t, 2)
            else:
                model.issues.append(Issue("error", "ocr_unavailable",
                    f"Стр. {pm.index + 1} — скан, но OCR недоступен (не найден Tesseract).", pm.index))
    fonts = resolve_fonts(model)
    layouts = []
    for pm in model.pages:
        lay = analyze_page(pm)
        for item, png in scan_layers.get(pm.index, []):
            w, h = item.bbox[2] - item.bbox[0], item.bbox[3] - item.bbox[1]
            ar = w / max(h, 0.1)
            kind = "seal" if 0.7 < ar < 1.4 else "signature" if ar > 1.6 else "logo"
            lay.images.append(ImageL(item, kind, png, locked=True))
        for msg in lay.issues:
            model.issues.append(Issue("warning", "table_disputed", f"Стр. {pm.index + 1}: {msg}", pm.index))
        _unrecognized(pm, lay, model)
        layouts.append(lay)
    timings["analyze_s"] = round(time.time() - t0, 2)
    return Analysis(pdf_path, model, layouts, fonts, timings)


def _unrecognized(pm, lay: PageLayout, model: DocumentModel):
    rotated = [ln for ln in pm.lines() if abs(ln.angle_deg) >= 0.5]
    if rotated:
        model.issues.append(Issue("warning", "unrecognized_rotated_text",
            f"Стр. {pm.index + 1}: {len(rotated)} строк повёрнутого текста не перенесены "
            f"(пример: «{rotated[0].text[:40]}», угол {rotated[0].angle_deg}°).", pm.index))
    inline = [im for im in pm.images if im.xref == 0 and not pm.is_scan]
    if inline:
        model.issues.append(Issue("warning", "unrecognized_inline_image",
            f"Стр. {pm.index + 1}: {len(inline)} встроенных (inline) изображений не перенесены.", pm.index))
    eo = [p for p in lay.body_paths if p.even_odd and p.fill]
    if eo:
        model.issues.append(Issue("info", "even_odd_fill",
            f"Стр. {pm.index + 1}: {len(eo)} заливок с правилом even-odd — в DOCX будут nonzero.", pm.index))
    if lay.frame:
        model.issues.append(Issue("info", "frame",
            f"Стр. {pm.index + 1}: рамка листа {lay.frame.box[2] - lay.frame.box[0]:.1f}×"
            f"{lay.frame.box[3] - lay.frame.box[1]:.1f} мм; штампов: {len(lay.stamps)}.", pm.index))


def convert(pdf_path: str | Path, out_dir: str | Path, docx: bool = True, xlsx: bool = True,
            verify: bool = True, docx_opts=None, verify_word: bool = False) -> dict:
    from .docx_writer import write_docx
    from .verify import verify as do_verify
    pdf_path, out_dir = Path(pdf_path), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    an = analyze(pdf_path)
    fonts_dir = out_dir / "fonts"
    extracted = extract_embedded_fonts(str(pdf_path), an.model, fonts_dir)
    report = {
        "source": str(pdf_path), "pages": an.model.page_count, "timings": an.timings,
        "fonts": {k: {"family": v.family, "status": v.status, "metric_error": v.metric_error,
                      "alternatives": v.alternatives} for k, v in an.fonts.items()},
        "extracted_fonts": [str(p) for p in extracted],
        "layout": [{"page": l.page.index + 1, "frame": bool(l.frame), "stamps": len(l.stamps),
                    "tables": [{"kind": t.kind, "rows": t.n_rows, "cols": t.n_cols, "cells": len(t.cells)}
                               for t in l.tables],
                    "text_blocks": len(l.blocks), "images": [i.kind for i in l.images],
                    "vector_paths": len(l.body_paths) + len(l.fixed_paths)} for l in an.layouts],
        "outputs": {}, "verification": {},
    }
    stem = pdf_path.stem
    if docx:
        t = time.time()
        p = write_docx(an.layouts, an.fonts, str(pdf_path), out_dir / f"{stem}.docx", docx_opts)
        report["outputs"]["docx"] = str(p)
        report["timings"]["docx_s"] = round(time.time() - t, 2)
        if verify:
            t = time.time()
            report["verification"]["docx"] = do_verify(str(pdf_path), an.model.pages, p, out_dir / "check")
            report["timings"]["verify_docx_s"] = round(time.time() - t, 2)
            if verify_word:
                try:
                    report["verification"]["docx_word"] = do_verify(str(pdf_path), an.model.pages, p,
                                                                     out_dir / "check", renderer="word")
                except Exception as e:  # Word необязателен
                    report["verification"]["docx_word"] = {"error": str(e)}
    if xlsx:
        from .xlsx_writer import write_xlsx
        t = time.time()
        p = write_xlsx(an, out_dir / f"{stem}.xlsx")
        report["outputs"]["xlsx"] = str(p)
        report["timings"]["xlsx_s"] = round(time.time() - t, 2)
        if verify:
            t = time.time()
            report["verification"]["xlsx"] = do_verify(str(pdf_path), an.model.pages, p, out_dir / "check")
            report["timings"]["verify_xlsx_s"] = round(time.time() - t, 2)
    report["issues"] = [i.__dict__ for i in an.model.issues]
    (out_dir / f"{stem}.report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf")
    ap.add_argument("--out", default="out/convert")
    ap.add_argument("--no-docx", action="store_true")
    ap.add_argument("--no-xlsx", action="store_true")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--stamp-mode", choices=["header", "body"], default="header")
    a = ap.parse_args()
    from .docx_writer import DocxOptions
    rep = convert(a.pdf, a.out, not a.no_docx, not a.no_xlsx, not a.no_verify, DocxOptions(stamp_mode=a.stamp_mode))
    print(json.dumps({k: rep[k] for k in ("outputs", "verification", "issues")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
