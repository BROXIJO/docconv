"""Тестовый PDF со строками на разных языках (для проверки правки текста): out/core/langs/langs.pdf."""
from pathlib import Path
import pymupdf
ROOT = Path(__file__).resolve().parents[1]
F = r"C:\Windows\Fonts"
LINES = [("arial.ttf", "English: Hello, world! The quick brown fox."), ("arial.ttf", "Português: Olá, ação e coração."),
         ("arial.ttf", "Español: Año nuevo, niño y señor."), ("arial.ttf", "Italiano: Città, perché, così."),
         ("arial.ttf", "Deutsch: Größe, Straße, Übung."), ("arial.ttf", "Ελληνικά: Καλημέρα κόσμε."),
         ("msyh.ttc", "中文：你好，世界。"), ("YuGothR.ttc", "日本語：こんにちは世界。"), ("arial.ttf", "Русский: Привет, мир.")]


def main():
    out = ROOT / "out" / "core" / "langs"
    out.mkdir(parents=True, exist_ok=True)
    d = pymupdf.open(); p = d.new_page()
    for i, (f, t) in enumerate(LINES):
        p.insert_text((60, 80 + i * 40), t, fontsize=14, fontname=f"F{i}", fontfile=str(Path(F) / f))
    d.subset_fonts()
    d.save(out / "langs.pdf")
    return out / "langs.pdf"


if __name__ == "__main__":
    print(main())
