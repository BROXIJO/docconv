"""Диктовка: офлайн-распознавание речи Vosk (Apache 2.0) с русской моделью.

Звук с микрофона приходит из интерфейса кусками PCM 16 кГц 16 бит моно (base64); распознанный текст
возвращается по мере готовности. Модель ищется в user_data/vosk/<имя модели>.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Optional

from ..paths import user_data

MODEL_NAME = "vosk-model-small-ru-0.22"
_rec = None


def model_dir() -> Path:
    """Модель из установленной программы, иначе — из папки пользователя."""
    from ..paths import resource
    packed = resource("vosk", MODEL_NAME)
    return packed if (packed / "am").exists() else user_data() / "vosk" / MODEL_NAME


def dictation_status() -> dict:
    try:
        import vosk  # noqa: F401
    except ImportError:
        return {"available": False, "reason": "Не установлен пакет vosk (pip install vosk)."}
    if not (model_dir() / "am").exists() and not (model_dir() / "conf").exists():
        return {"available": False, "reason": f"Нет русской модели: {model_dir()}"}
    return {"available": True, "model": MODEL_NAME}


def dictation_start(rate: int = 16000) -> dict:
    global _rec
    import vosk
    vosk.SetLogLevel(-1)
    model = _model()
    _rec = vosk.KaldiRecognizer(model, rate)
    _rec.SetWords(False)
    return {"ok": True}


_m = None


def _ascii_path(p: Path) -> str:
    """Движок Vosk (Kaldi) не открывает пути с кириллицей — короткое имя Windows (8.3) всегда латиницей."""
    s = str(p)
    if s.isascii():
        return s
    import ctypes
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.windll.kernel32.GetShortPathNameW(s, buf, 1024)
    if n and buf.value.isascii():
        return buf.value
    # короткие имена отключены на диске — копия модели в общую папку с латинским путём
    dst = Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "DocConv" / MODEL_NAME
    if not (dst / "am").exists():
        import shutil
        shutil.copytree(p, dst, dirs_exist_ok=True)
    return str(dst)


def _model():
    global _m
    if _m is None:
        import vosk
        _m = vosk.Model(_ascii_path(model_dir()))
    return _m


def dictation_feed(pcm: str) -> dict:
    """Кусок звука → {"text": окончательная фраза или "", "partial": промежуточный текст}."""
    if _rec is None:
        raise RuntimeError("Диктовка не запущена.")
    if _rec.AcceptWaveform(base64.b64decode(pcm)):
        return {"text": json.loads(_rec.Result()).get("text", ""), "partial": ""}
    return {"text": "", "partial": json.loads(_rec.PartialResult()).get("partial", "")}


def dictation_stop() -> dict:
    global _rec
    if _rec is None:
        return {"text": ""}
    t = json.loads(_rec.FinalResult()).get("text", "")
    _rec = None
    return {"text": t}
