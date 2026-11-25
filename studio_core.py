"""Точка входа Python-ядра DocConv Studio для сборки PyInstaller (docconv-core.exe).
Протокол — построчный JSON через stdin/stdout (см. docconv/core/server.py)."""
import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from docconv.core.server import main
    main()
