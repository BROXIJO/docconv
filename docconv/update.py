"""Проверка обновлений.

Источник задаётся одной строкой (заполняется при публикации):
  • UPDATE_REPO = "владелец/репозиторий" — последняя версия берётся из GitHub Releases
    (тег вида v1.1.0, к релизу приложены DocConv-Update-1.1.0.exe и DocConv-Setup-1.1.0.exe);
  • UPDATE_MANIFEST_URL — адрес JSON-файла (любой хостинг, в т. ч. file:// для проверки):
      {"version": "1.1.0", "notes": "что нового", "page": "https://…",
       "update_url": "https://…/DocConv-Update-1.1.0.exe", "update_sha256": "…",
       "setup_url": "https://…/DocConv-Setup-1.1.0.exe", "setup_sha256": "…"}
Если оба пусты, проверка отключена. Отправляется только обычный HTTP-запрос, без данных о пользователе.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from . import __version__

UPDATE_REPO = "BROXIJO/docconv"   # GitHub Releases: github.com/BROXIJO/docconv/releases
UPDATE_MANIFEST_URL = ""     # либо прямой адрес manifest JSON
TIMEOUT = 6
USER_AGENT = f"DocConv/{__version__} (update check)"


@dataclass
class UpdateInfo:
    version: str
    notes: str = ""
    page: str = ""
    update_url: str = ""          # облегчённый установщик (без LibreOffice)
    update_sha256: str = ""
    setup_url: str = ""           # полный установщик
    setup_sha256: str = ""

    def download_url(self, has_libreoffice: bool) -> tuple[str, str]:
        if has_libreoffice and self.update_url:
            return self.update_url, self.update_sha256
        return (self.setup_url or self.update_url), (self.setup_sha256 if self.setup_url else self.update_sha256)


def parse_version(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(x) for x in (nums + ["0", "0", "0"])[:3])


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


def configured() -> bool:
    return bool(UPDATE_REPO or UPDATE_MANIFEST_URL)


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def from_github(data: dict) -> UpdateInfo:
    """Ответ GitHub API /releases/latest → UpdateInfo."""
    info = UpdateInfo(version=data.get("tag_name", "").lstrip("vV"), notes=(data.get("body") or "").strip(),
                      page=data.get("html_url", ""))
    for a in data.get("assets", []):
        name, url = a.get("name", ""), a.get("browser_download_url", "")
        digest = (a.get("digest") or "").removeprefix("sha256:")
        if name.lower().startswith("docconv-update") and name.endswith(".exe"):
            info.update_url, info.update_sha256 = url, digest
        elif name.lower().startswith("docconv-setup") and name.endswith(".exe"):
            info.setup_url, info.setup_sha256 = url, digest
    return info


def from_manifest(data: dict) -> UpdateInfo:
    return UpdateInfo(**{k: str(data.get(k, "")) for k in UpdateInfo.__dataclass_fields__})


def check(repo: str | None = None, manifest_url: str | None = None) -> Optional[UpdateInfo]:
    """Возвращает сведения о новой версии или None (нет новее / не настроено). Ошибки сети — исключение."""
    repo = UPDATE_REPO if repo is None else repo
    manifest_url = UPDATE_MANIFEST_URL if manifest_url is None else manifest_url
    if manifest_url:
        info = from_manifest(_get_json(manifest_url))
    elif repo:
        info = from_github(_get_json(f"https://api.github.com/repos/{repo}/releases/latest"))
    else:
        return None
    return info if info.version and is_newer(info.version) else None


def download(url: str, dst: Path, sha256: str = "", progress: Optional[Callable[[int, int], None]] = None) -> Path:
    """Скачивает установщик; при известной контрольной сумме проверяет её."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    h = hashlib.sha256()
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if sha256 and h.hexdigest().lower() != sha256.lower():
        tmp.unlink(missing_ok=True)
        raise ValueError("Контрольная сумма скачанного файла не совпала — файл повреждён или подменён. "
                         "Установка отменена.")
    tmp.replace(dst)
    return dst
