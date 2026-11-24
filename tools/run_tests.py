"""Прогон всех тестовых PDF: конвертация в DOCX/XLSX, проверка наложением, отчёт.

  .venv\\Scripts\\python.exe tools\\run_tests.py [--word] [файлы.pdf ...]

Результат: out/tests/<имя>/ (DOCX, XLSX, картинки наложения, report.json) и сводка out/tests/REPORT.md.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from docconv.convert import convert  # noqa: E402

OUT = ROOT / "out" / "tests"
LEVEL = {"error": "Ошибка", "warning": "Предупреждение", "info": "Сведения"}


def rel(p: str) -> str:
    try:
        return Path(p).resolve().relative_to(OUT).as_posix()
    except ValueError:
        return p


def fmt_check(name: str, v: dict) -> list[str]:
    if not v:
        return []
    if "error" in v:
        return [f"| {name} | — | — | — | — | — | — | {v['error']} |"]
    rows = []
    for p in v["pages"]:
        rows.append(f"| {name} | {p['words_matched']}/{p['words_total']} | {p['mean_mm']:.2f} | {p['p95_mm']:.2f} | "
                    f"{p['max_mm']:.2f} | **{p['over_tol']}** | {p['ink_mismatch'] * 100:.2f} % | "
                    f"[наложение]({rel(p['overlay_png'])}) |")
    return rows


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    word = "--word" in sys.argv
    files = [Path(a) for a in args] or sorted((ROOT / "tests" / "samples").glob("*.pdf"))
    md = ["# Отчёт о проверке конвертации", "",
          f"Дата: {time.strftime('%d.%m.%Y %H:%M')}. Рендер результата: LibreOffice"
          + (" и MS Word (для сравнения)" if word else "") + ". Допуск смещения — 0,5 мм.", "",
          "Метрики: *слова* — найдено в результате / всего; смещение базовой линии и левого края слова "
          "(среднее, 95-й перцентиль, максимум, мм); **>0,5** — число слов со смещением больше допуска; "
          "*чернила* — доля линий и знаков, не совпавших с оригиналом в пределах 0,5 мм.", "",
          "Как читать XLSX: сетка столбцов и строк повторяет PDF с точностью ±0,15 мм (округление "
          "до пикселя в Excel/LibreOffice), но положение текста *внутри* ячейки Excel задаётся только "
          "выравниванием (влево/вправо/по центру), поэтому смещения слов 1–1,5 мм в XLSX ожидаемы. "
          "Для XLSX главное — сетка, объединения, границы и числа как числа.", "",
          "Для скана исходные координаты слов берутся из OCR (300 dpi), поэтому их собственная "
          "погрешность ~0,2–0,3 мм.", ""]
    summary = {}
    for f in files:
        print(f"→ {f.name}", flush=True)
        rep = convert(f, OUT / f.stem, verify_word=word)
        summary[f.name] = rep
        lay = rep["layout"][0]
        md += [f"## {f.name}", ""]
        tables = ", ".join(f"{'штамп' if t['kind'] == 'stamp' else 'таблица'} {t['rows']}×{t['cols']}"
                           for t in lay["tables"]) or "нет"
        md.append(f"- Распознано: рамка — {'да' if lay['frame'] else 'нет'}; таблицы — {tables}; "
                  f"текстовых блоков — {lay['text_blocks']}; изображения — {', '.join(lay['images']) or 'нет'}; "
                  f"векторных путей — {lay['vector_paths']}.")
        fonts = "; ".join(f"{k} → {v['family']} ({'установлен' if v['status'] == 'installed' else 'замена'}, "
                          f"расхождение ширин {v['metric_error'] * 100:.1f} %)" for k, v in rep["fonts"].items())
        md.append(f"- Шрифты: {fonts or 'нет текста в PDF'}.")
        md.append(f"- Файлы: [DOCX]({rel(rep['outputs']['docx'])}), [XLSX]({rel(rep['outputs']['xlsx'])}).")
        t = rep["timings"]
        md.append(f"- Время: анализ {t.get('analyze_s', 0)} с, DOCX {t.get('docx_s', 0)} с, "
                  f"XLSX {t.get('xlsx_s', 0)} с.")
        md += ["", "| Результат | Слова | Среднее | P95 | Макс. | >0,5 | Чернила | |",
               "|---|---|---|---|---|---|---|---|"]
        v = rep["verification"]
        md += fmt_check("DOCX · LibreOffice", v.get("docx"))
        md += fmt_check("DOCX · Word", v.get("docx_word"))
        md += fmt_check("XLSX · LibreOffice", v.get("xlsx"))
        for key in ("docx", "docx_word", "xlsx"):
            for p in (v.get(key) or {}).get("pages", []):
                if p["over_examples"]:
                    md.append(f"\n<sub>{key}: наибольшие смещения — {'; '.join(p['over_examples'][:5])}</sub>")
                if p["words_missing"]:
                    md.append(f"\n<sub>{key}: не найдены — {', '.join(p['words_missing'][:10])}</sub>")
        md += ["", "**Проблемы и замечания:**", ""]
        if rep["issues"]:
            md += [f"- {LEVEL.get(i['level'], i['level'])}: {i['message']}" for i in rep["issues"]]
        else:
            md.append("- нет")
        md.append("")
    (OUT / "REPORT.md").write_text("\n".join(md), encoding="utf-8")
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Отчёт: {OUT / 'REPORT.md'}")


if __name__ == "__main__":
    main()
