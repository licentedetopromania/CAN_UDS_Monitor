"""Central SVG icon colors synchronized with CAN button text states."""

from pathlib import Path
from xml.etree import ElementTree as ET

from PySide6.QtCore import Qt, QByteArray, QObject, QEvent
from PySide6.QtGui import QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer


def _button_colors(button):
    window = button.window()
    theme = getattr(window, "theme_colors", {}) or {}

    text = theme.get("text", "#E5EDF5")
    muted = theme.get("muted", "#94A3B8")
    light = theme.get("background", "").lower() == "#eef2f7"
    role = button.property("canRole") or ""
    name = button.objectName()


    success_text = (
        "#102033"
        if theme.get("success", "").lower() == "#4ade80"
        else "#FFFFFF"
    )

    # Paletă izolată pentru iconița Manual Transmit.
    if button.property("canManualTransmitIcon"):
        if light:
            return "#FFFFFF", "#BFDBFE", "#FFFFFF", "#6B7280"
        return "#93C5FD", "#FFFFFF", "#FFFFFF", "#8492A6"

    normal_roles = {
        "primary": "#FFFFFF",
        "success": success_text,
        "warning": "#FFFFFF" if light else "#172033",
        "danger": "#FFFFFF",
    }

    normal = normal_roles.get(role, text)

    can_panel = False
    uds_card = False
    parent = button.parentWidget()

    while parent is not None and parent is not window:
        if parent.objectName() == "udsCard":
            uds_card = True

        if "QPushButton[canRole=" in parent.styleSheet():
            can_panel = True

        parent = parent.parentWidget()

    if button.property("canIconName") == "logs" and role == "warning":
        normal = normal_roles["warning"]
        return normal, text, normal, normal

    if can_panel:
        if role:
            return "#FFFFFF", "#FFFFFF", "#FFFFFF", "#FFFFFF"
        return text, text, text, muted

    if name in ("udsRequestSeedButton", "udsResetButton"):
        normal = "#FFFFFF"
        hover = "#FFFFFF"
    elif name in ("udsWriteDidButton", "udsSendKeyButton"):
        normal = success_text
        hover = text
    elif uds_card:
        hover = {
            "primary": "#FFFFFF",
            "success": success_text,
            "danger": "#FFFFFF",
        }.get(role, text)
    else:
        hover = "#FFFFFF" if role == "warning" and light else text

    pressed = (
        "#FFFFFF" if role == "warning" and light else normal
    )
    disabled = normal if role else muted

    return normal, hover, pressed, disabled


def _render(path, color, size):
    root = ET.fromstring(path.read_bytes())

    for element in root.iter():
        for attribute in ("fill", "stroke"):
            value = element.get(attribute)
            if value and value.lower() not in ("none", "transparent"):
                if not value.lower().startswith("url("):
                    element.set(attribute, color)

        style = element.get("style")
        if style:
            declarations = []
            for item in style.split(";"):
                if ":" not in item:
                    declarations.append(item)
                    continue
                key, value = item.split(":", 1)
                if key.strip().lower() in ("fill", "stroke"):
                    if value.strip().lower() not in ("none", "transparent"):
                        value = color
                declarations.append(f"{key}:{value}")
            element.set("style", ";".join(declarations))

    ET.register_namespace("", "http://www.w3.org/2000/svg")
    renderer = QSvgRenderer(
        QByteArray(ET.tostring(root, encoding="utf-8"))
    )

    if not renderer.isValid():
        return None

    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


def _current_state(button):
    if not button.isEnabled():
        return 3
    if button.isDown():
        return 2
    if button.underMouse():
        return 1
    return 0


def _apply_icon(button, name, size, state):
    path = (
        Path(__file__).resolve().parent.parent
        / "assets" / "icons" / f"{name}.svg"
    )

    if not path.is_file():
        return False

    colors = _button_colors(button)
    pixmap = _render(path, colors[state], size)

    if pixmap is None:
        return False

    button.setIcon(QIcon(pixmap))
    return True


class _SVGStateFilter(QObject):
    def eventFilter(self, button, event):
        name = button.property("canIconName")
        if not name:
            return False

        event_type = event.type()

        if event_type == QEvent.Type.Enter:
            state = 2 if button.isDown() else 1
        elif event_type == QEvent.Type.Leave:
            state = 2 if button.isDown() else 0
        elif event_type == QEvent.Type.MouseButtonPress:
            state = 2
        elif event_type == QEvent.Type.MouseButtonRelease:
            state = 1 if button.underMouse() else 0
        elif event_type == QEvent.Type.EnabledChange:
            state = _current_state(button)
        elif event_type in (
            QEvent.Type.StyleChange,
            QEvent.Type.PaletteChange,
        ):
            state = _current_state(button)
        else:
            return False

        _apply_icon(button, name, 64, state)
        return False


def set_role_svg_icon(button, name, size=64, color=None):
    """Set SVG icon and follow the actual stylesheet state mapping."""
    button.setProperty("canIconName", name)

    if getattr(button, "_svg_state_filter", None) is None:
        event_filter = _SVGStateFilter(button)
        button._svg_state_filter = event_filter
        button.installEventFilter(event_filter)

    return _apply_icon(
        button, name, size, _current_state(button)
    )
