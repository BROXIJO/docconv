"""Запуск: .venv\\Scripts\\python.exe -m app [файл.pdf|.docx|.xlsx]"""
import sys

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from . import theme
from .main_window import MainWindow


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("Конвертер-редактор документов")
    app.setStyle("Fusion")
    theme.apply(app, QSettings("docconv", "editor").value("theme", "light"))
    app.setWindowIcon(theme.icon("logo", theme.T["accent"], 64))
    w = MainWindow()
    w.show()
    if len(sys.argv) > 1:
        w.open_path(sys.argv[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
