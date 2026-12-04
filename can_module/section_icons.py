"""Complete SVG rendering for blue subsection headers."""

from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QSize
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget


def render_section_svg(path, size=QSize(22, 22)):
    """Render the complete SVG viewBox into the requested rectangle."""
    path = Path(path)
    renderer = QSvgRenderer(str(path))

    if not renderer.isValid():
        return QPixmap()

    pixmap = QPixmap(size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    try:
        target = QRectF(
            0.0, 0.0,
            float(size.width()),
            float(size.height()),
        )
        renderer.render(painter, target)
    finally:
        painter.end()

    return pixmap


class SvgIconLabel(QWidget):
    """Draw an SVG directly, without rasterizing it into a QPixmap."""

    def __init__(self, path, size=(24, 24), parent=None):
        super().__init__(parent)
        self.renderer = QSvgRenderer(str(Path(path)), self)
        self.setFixedSize(*size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def paintEvent(self, event):
        if self.renderer.isValid():
            painter = QPainter(self)
            self.renderer.render(painter, QRectF(self.rect()))
            painter.end()
