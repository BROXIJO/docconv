"""Проверка обновлений: версии, разбор ответа GitHub, манифест, загрузка с контрольной суммой, полоса в интерфейсе.

  .venv\\Scripts\\python.exe tests\\test_update.py
"""
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
os.environ["DOCCONV_SETTINGS"] = "editor-test"     # отдельные настройки: тест не трогает настройки пользователя

from docconv import __version__, update  # noqa: E402

results = []


def check(name, cond, info=""):
    results.append(bool(cond))
    print(("OK   " if cond else "FAIL ") + name + (f" — {info}" if info else ""))


def main():
    tmp = Path(tempfile.mkdtemp(prefix="docconv_upd_"))
    # --- версии
    check("сравнение версий", update.is_newer("1.10.0", "1.9.3") and not update.is_newer("1.0.0", "1.0.0")
          and update.is_newer("v2", "1.9") and not update.is_newer("0.9.9", "1.0.0"))
    # --- ответ GitHub
    gh = {"tag_name": "v1.2.0", "html_url": "https://github.com/x/y/releases/tag/v1.2.0", "body": "- Новое\n- Ещё",
          "assets": [{"name": "DocConv-Setup-1.2.0.exe", "browser_download_url": "https://e/s.exe", "digest": "sha256:aa"},
                     {"name": "DocConv-Update-1.2.0.exe", "browser_download_url": "https://e/u.exe", "digest": "sha256:bb"}]}
    i = update.from_github(gh)
    check("разбор релиза GitHub", i.version == "1.2.0" and i.update_url.endswith("u.exe") and i.setup_sha256 == "aa")
    check("выбор файла: есть LibreOffice → облегчённый, нет → полный",
          i.download_url(True)[0].endswith("u.exe") and i.download_url(False)[0].endswith("s.exe"))
    # --- манифест + загрузка
    payload = b"MZ test installer " * 50000
    inst = tmp / "DocConv-Update-9.9.9.exe"
    inst.write_bytes(payload)
    good = hashlib.sha256(payload).hexdigest()
    man = tmp / "latest.json"
    man.write_text(json.dumps({"version": "9.9.9", "notes": "Новая функция\nи исправления",
                               "update_url": inst.as_uri(), "update_sha256": good,
                               "setup_url": inst.as_uri(), "setup_sha256": good}), encoding="utf-8")
    info = update.check(repo="", manifest_url=man.as_uri())
    check("манифест: найдена версия новее", info is not None and info.version == "9.9.9")
    old = tmp / "old.json"
    old.write_text(json.dumps({"version": __version__}), encoding="utf-8")
    check("манифест: та же версия — обновления нет", update.check(repo="", manifest_url=old.as_uri()) is None)
    seen = []
    got = update.download(info.update_url, tmp / "dl" / "u.exe", good, progress=lambda d, t: seen.append((d, t)))
    check("загрузка с проверкой контрольной суммы", got.read_bytes() == payload and seen and seen[-1][0] == len(payload))
    try:
        update.download(info.update_url, tmp / "dl" / "bad.exe", "0" * 64)
        check("подменённый файл отклоняется", False)
    except ValueError:
        check("подменённый файл отклоняется", not (tmp / "dl" / "bad.exe").exists())

    # --- интерфейс
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from app import theme
    from app.main_window import MainWindow
    app = QApplication(sys.argv)
    theme.apply(app, "light")
    s = QSettings("docconv", "editor-test")
    s.clear()
    saved = {}
    update.UPDATE_MANIFEST_URL = man.as_uri()      # манифест имеет приоритет над GitHub — тест не ходит в сеть
    try:
        w = MainWindow()
        w.resize(1500, 950)
        w.show()
        w.check_updates(manual=True)
        t0 = time.time()
        while not w.banner.isVisible() and time.time() - t0 < 10:
            app.processEvents()
        check("полоса «Доступна новая версия» показана", w.banner.isVisible() and "9.9.9" in w.banner.title.text(),
              w.banner.title.text() + " · " + w.banner.sub.text())
        (ROOT / "out" / "ui").mkdir(parents=True, exist_ok=True)
        w.grab().save(str(ROOT / "out" / "ui" / "06_update_banner.png"))
        w._skip_update()
        check("«Пропустить версию» скрывает и запоминает", not w.banner.isVisible() and s.value("update_skip") == "9.9.9")
        w._update_checked(info, manual=False)
        check("пропущенная версия не показывается при автопроверке", not w.banner.isVisible())
        update.UPDATE_MANIFEST_URL = old.as_uri()
        w.check_updates(manual=True)
        t0 = time.time()
        while "последняя версия" not in w.msg.text() and time.time() - t0 < 10:
            app.processEvents()
        check("ручная проверка: «У вас последняя версия»", "последняя версия" in w.msg.text(), w.msg.text())
        w.close()
    finally:
        for k, v in saved.items():
            s.remove(k) if v is None else s.setValue(k, v)
    ok = sum(results)
    print(f"\nИтого: {ok}/{len(results)}")
    sys.exit(0 if ok == len(results) else 1)


if __name__ == "__main__":
    main()
