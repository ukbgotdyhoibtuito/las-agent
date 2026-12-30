"""에이전트 아이콘: Local AI Studio 와 같은 파랑 + 흰 ✳, 그 둘레를 도는 궤도와 점(스스로 일하는 모습).

`python app_icon.py` 로 assets/app.ico 를 다시 만든다.
"""
import math
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap

BLUE, WHITE = "#2f5bea", "#ffffff"
SIZES = (16, 24, 32, 48, 64, 128, 256)

def draw(size=256):
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 128, size / 128)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(BLUE))
    p.drawRoundedRect(4, 4, 120, 120, 28, 28)
    thin = 128 / size  # 화면 1px
    star = QPen(QColor(WHITE), max(7.0, 1.6 * thin))
    star.setCapStyle(Qt.PenCapStyle.FlatCap)
    p.setPen(star)
    for i in range(4):
        a = math.radians(i * 45)
        d = QPointF(23 * math.cos(a), 23 * math.sin(a))
        p.drawLine(QPointF(64, 64) - d, QPointF(64, 64) + d)
    ring = QPen(QColor(WHITE), max(6.0, 1.2 * thin))
    ring.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(ring)
    p.drawArc(QRectF(23, 23, 82, 82), 72 * 16, 306 * 16)  # 오른쪽 위를 비운다
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(WHITE))
    a = math.radians(45)
    p.drawEllipse(QPointF(64 + 41 * math.cos(a), 64 - 41 * math.sin(a)), 9, 9)
    p.end()
    return image

def make_icon():
    icon = QIcon()
    for size in SIZES:
        icon.addPixmap(QPixmap.fromImage(draw(size)))
    return icon

if __name__ == "__main__":
    import io
    from PIL import Image
    from PySide6.QtCore import QBuffer
    def pil(size):
        buffer = QBuffer(); buffer.open(QBuffer.OpenModeFlag.ReadWrite); draw(size).save(buffer, "PNG")
        return Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGBA")
    images = [pil(s) for s in SIZES]
    images[-1].save("assets/app.ico", sizes=[(s, s) for s in SIZES], append_images=images[:-1])
    images[-1].save("assets/app.png")
