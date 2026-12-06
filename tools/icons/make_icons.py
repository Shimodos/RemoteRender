"""Draws the Remote Render icons with Qt inside 3ds Max.

Run through tools/make_icons.ps1 (3dsmaxbatch). Writes the toolbar icons
installer/panel/icons/Dark|Light/RemoteRender_<24|30|36|48>.png (the sizes and
folder names 3ds Max looks for by iconName) and docs/icon-256.png, the app tile.

The picture: a monitor on its stand with a status light in the corner.
"""
import os
import traceback

try:
    from PySide6 import QtCore, QtGui, QtSvg
except ImportError:
    from PySide2 import QtCore, QtGui, QtSvg

Qt = QtCore.Qt
ROOT = os.environ["RR_ROOT"]

# 24x24 drawing: the screen, its stand, a light where the screen's corner is.
GLYPH = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="3" y="5" width="18" height="12" rx="2.200" stroke="{frame}" stroke-width="{width}"/>'
    '<path d="M8 21h8M12 17v4" stroke="{frame}" stroke-width="{width}"/>'
    '<circle cx="18.500" cy="6.500" r="3.400" fill="{light}" stroke="none"/>'
    '</svg>'
)


def render(svg, size):
    image = QtGui.QImage(size, size, QtGui.QImage.Format_ARGB32)
    image.fill(0)
    painter = QtGui.QPainter(image)
    try:
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        QtSvg.QSvgRenderer(QtCore.QByteArray(svg.encode("utf-8"))).render(
            painter, QtCore.QRectF(0, 0, size, size))
    finally:
        painter.end()
    return image


def toolbar_icons():
    # Dark UI gets the light drawing and the other way round.
    looks = {"Dark": ("#d9dde3", "#2cc6ea"), "Light": ("#3c434d", "#0aa3c6")}
    for theme, (frame, light) in looks.items():
        folder = os.path.join(ROOT, "installer", "panel", "icons", theme)
        if not os.path.isdir(folder):
            os.makedirs(folder)
        for size in (24, 30, 36, 48):
            svg = GLYPH.format(frame=frame, light=light, width=1.9)
            render(svg, size).save(os.path.join(folder, "RemoteRender_{}.png".format(size)))


def tile(size=256):
    """Rounded accent tile with the white drawing: site, releases, shortcuts."""
    image = QtGui.QImage(size, size, QtGui.QImage.Format_ARGB32)
    image.fill(0)
    painter = QtGui.QPainter(image)
    try:
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        gradient = QtGui.QLinearGradient(0, 0, size, size)
        gradient.setColorAt(0.0, QtGui.QColor("#3ad3f5"))
        gradient.setColorAt(1.0, QtGui.QColor("#0c9cc0"))
        painter.setPen(Qt.NoPen)
        painter.setBrush(gradient)
        box = QtCore.QRectF(size * 0.03, size * 0.03, size * 0.94, size * 0.94)
        painter.drawRoundedRect(box, size * 0.21, size * 0.21)
        svg = GLYPH.format(frame="#ffffff", light="#04222b", width=1.7)
        inner = size * 0.60
        QtSvg.QSvgRenderer(QtCore.QByteArray(svg.encode("utf-8"))).render(
            painter, QtCore.QRectF((size - inner) / 2, (size - inner) / 2, inner, inner))
    finally:
        painter.end()
    docs = os.path.join(ROOT, "docs")
    if not os.path.isdir(docs):
        os.makedirs(docs)
    image.save(os.path.join(docs, "icon-256.png"))


log = os.path.join(ROOT, "tests", "out", "make_icons.log")
try:
    toolbar_icons()
    tile()
    result = "ok"
except Exception:
    result = traceback.format_exc()
if not os.path.isdir(os.path.dirname(log)):
    os.makedirs(os.path.dirname(log))
with open(log, "w") as f:
    f.write(result)
