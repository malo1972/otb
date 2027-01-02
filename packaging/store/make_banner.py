# Run from the repo: uv run packaging/store/make_banner.py [output file]
"""Snap Store banner (4320 x 1440, 3:1, at most 2 MB): logo, name, tagline and
OTB's window (window.png: a screenshot cut to the window, without the desktop
around it)."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

W, H = 4320, 1440
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "banner.png")
LIME = QColor("#d1fe17")

app = QGuiApplication(sys.argv)
img = QImage(W, H, QImage.Format.Format_RGB32)
p = QPainter(img)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

# the window on the right; its upper corners are round
shot = QImage(os.path.join(HERE, "window.png"))
SCALE = 1.64
ww, wh = round(shot.width() * SCALE), round(shot.height() * SCALE)
wx, wy = W - 130 - ww, (H - wh) // 2

# dark background, a soft light behind the window
bg = QLinearGradient(0, 0, 0, H)
bg.setColorAt(0, QColor("#2b2e33"))
bg.setColorAt(1, QColor("#141518"))
p.fillRect(0, 0, W, H, bg)
glow = QRadialGradient(QPointF(wx + ww / 2, H / 2), 1600)
glow.setColorAt(0, QColor(123, 148, 157, 90))
glow.setColorAt(1, QColor(123, 148, 157, 0))
p.fillRect(0, 0, W, H, glow)

p.setPen(Qt.PenStyle.NoPen)
p.setBrush(QColor(0, 0, 0, 7))
for i in range(40, 0, -1):
    p.drawRoundedRect(QRectF(wx - i, wy - i + 20, ww + 2 * i, wh + 2 * i), 20 + i, 20 + i)
window = QRectF(wx, wy, ww, wh)
r = 12 * SCALE
outline = QPainterPath()
outline.addRoundedRect(window, r, r)
lower = QPainterPath()
lower.addRect(QRectF(wx, wy + wh / 2, ww, wh / 2))
outline = outline.united(lower)
p.save()
p.setClipPath(outline)
p.drawImage(QPointF(wx, wy), shot.scaled(ww, wh, transformMode=Qt.TransformationMode.SmoothTransformation))
p.restore()
p.setBrush(Qt.BrushStyle.NoBrush)
p.setPen(QPen(QColor(255, 255, 255, 50), 2))
p.drawPath(outline)

# logo, name, tagline on the left
LOGO = 400
lx = 150
logo = QImage(os.path.join(HERE, "snap-icon-512.png"))
p.drawImage(QRectF(lx, (H - LOGO) / 2, LOGO, LOGO), logo)
tx = lx + LOGO + 90


def text(pixels, color, y, words, weight=QFont.Weight.Normal):
    font = QFont("Noto Sans", 1)
    font.setPixelSize(pixels)
    font.setWeight(weight)
    p.setFont(font)
    p.setPen(QColor(color))
    p.drawText(QPointF(tx, y), words)
    right = tx + p.fontMetrics().horizontalAdvance(words)
    assert right < wx - 60, f"{words!r} runs into the window"


text(164, "#f2f2f2", H / 2 - 92, "Opening Tree", QFont.Weight.Bold)
text(164, "#f2f2f2", H / 2 + 90, "Builder", QFont.Weight.Bold)
p.setPen(QPen(LIME, 7))
p.drawLine(QPointF(tx, H / 2 + 156), QPointF(tx + 260, H / 2 + 156))
text(62, "#c3ccd0", H / 2 + 260, "Build and train your opening repertoire –")
text(62, "#c3ccd0", H / 2 + 348, "saved as universal polyglot book.")
p.end()

img.save(OUT)
size = os.path.getsize(OUT)
print(OUT, img.width(), img.height(), size)
assert size < 2_000_000, "the Snap Store takes at most 2 MB"
