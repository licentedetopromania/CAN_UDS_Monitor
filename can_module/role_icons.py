"""Shared SVG icon coloring for semantic CAN buttons."""

from pathlib import Path
from xml.etree import ElementTree as ET

from PySide6.QtCore import Qt, QByteArray
from PySide6.QtGui import QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer


ROLE_COLORS = {
    "primary": "#FFFFFF",
    "success": "#102033",
    "warning": "#FFFFFF",
    "danger": "#FFFFFF",
}


def set_role_svg_icon(button, name, size=64, color=None):
    """Set an SVG icon colored for the button's semantic role."""
    role = button.property("canRole")
    button.setProperty("canIconName", name)
    color = color or ROLE_COLORS.get(role)

    if not color:
        return False

    icon_path = (
        Path(__file__).resolve().parent.parent
        / "assets" / "icons" / f"{name}.svg"
    )

    if not icon_path.is_file():
        return False

    try:
        root = ET.fromstring(icon_path.read_bytes())

        for element in root.iter():
            for attribute in ("fill", "stroke"):
                value = element.get(attribute)
                if value and value.lower() not in (
                    "none", "transparent"
                ) and not value.lower().startswith("url("):
                    element.set(attribute, color)

            style = element.get("style")
            if style:
                declarations = []
                for declaration in style.split(";"):
                    if ":" not in declaration:
                        declarations.append(declaration)
                        continue

                    key, value = declaration.split(":", 1)
                    if key.strip().lower() in ("fill", "stroke"):
                        if value.strip().lower() not in (
                            "none", "transparent"
                        ) and not value.strip().lower().startswith("url("):
                            value = color
                    declarations.append(f"{key}:{value}")

                element.set("style", ";".join(declarations))

        ET.register_namespace("", "http://www.w3.org/2000/svg")
        svg_data = ET.tostring(root, encoding="utf-8")
        renderer = QSvgRenderer(QByteArray(svg_data))

        if not renderer.isValid():
            return False

        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()

        button.setIcon(QIcon(pixmap))
        return True

    except (OSError, ET.ParseError, RuntimeError):
        return False
