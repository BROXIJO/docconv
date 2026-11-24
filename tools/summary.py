"""Короткая сводка метрик из out/tests/summary.json."""
import json
from pathlib import Path

s = json.loads((Path(__file__).resolve().parents[1] / "out" / "tests" / "summary.json").read_text(encoding="utf-8"))
for f, r in s.items():
    for k, v in r["verification"].items():
        if "pages" not in v:
            print(f"{f:<20}{k:<10} {v}")
            continue
        p = v["pages"][0]
        print(f"{f:<20}{k:<10} стр {v['pages_result']} слова {p['words_matched']}/{p['words_total']} "
              f"сред {p['mean_mm']} p95 {p['p95_mm']} макс {p['max_mm']} >0,5: {p['over_tol']} "
              f"чернила {p['ink_mismatch'] * 100:.2f}%")
