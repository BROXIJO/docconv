"""Иконка программы (.ico) из SVG-логотипа."""
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

from app.icons import svg  # noqa: E402
from app.theme import LIGHT  # noqa: E402


def main(out: Path):
    QGuiApplication(sys.argv)
    r = QSvgRenderer(QByteArray(svg("logo", LIGHT["accent"], 1.75)))
    img = QImage(256, 256, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    r.render(p, QRectF(0, 0, 256, 256))
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    pil = Image.open(io.BytesIO(bytes(buf.data())))
    out.parent.mkdir(parents=True, exist_ok=True)
    pil.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    pil.save(out.with_suffix(".png"))
    print(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "app.ico")
