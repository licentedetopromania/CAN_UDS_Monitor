from pathlib import Path
import html
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QPalette
from PySide6.QtWidgets import QMessageBox as _QMessageBox, QApplication


_ASSETS = Path(__file__).resolve().parents[1] / "assets"
_LOGO_LIGHT = _ASSETS / "licentedetop_logo.png"
_LOGO_DARK = _ASSETS / "licentedetop_logo_dark.png"


class QMessageBox(_QMessageBox):
    """QMessageBox cu logo adaptat automat temei."""

    @staticmethod
    def _show(parent, title, text, buttons, default_button):
        dialog = _QMessageBox(parent)
        dialog.setWindowTitle(str(title))
        dialog.setStandardButtons(buttons)

        if default_button != _QMessageBox.StandardButton.NoButton:
            dialog.setDefaultButton(default_button)

        palette = (
            parent.palette()
            if parent is not None
            else QApplication.palette()
        )
        is_dark = (
            palette.color(QPalette.ColorRole.Window).lightness() < 128
        )

        logo_path = _LOGO_DARK if is_dark else _LOGO_LIGHT
        pixmap = QPixmap(str(logo_path))

        dialog.setIcon(_QMessageBox.Icon.NoIcon)

        body = str(text)
        if re.search(r"<[a-zA-Z][^>]*>", body):
            body_html = body
        else:
            body_html = html.escape(body).replace("\n", "<br>")

        if not pixmap.isNull():
            logo_html = (
                f'<div align="center" style="margin-bottom:16px;">'
                f'<img src="{logo_path.as_uri()}" '
                f'width="180" height="48">'
                f'</div>'
            )
        else:
            logo_html = ""

        dialog.setTextFormat(Qt.TextFormat.RichText)
        dialog.setText(logo_html + body_html)

        return dialog.exec()

    @staticmethod
    def warning(parent, title, text,
                buttons=_QMessageBox.StandardButton.Ok,
                defaultButton=_QMessageBox.StandardButton.NoButton):
        return QMessageBox._show(parent, title, text, buttons, defaultButton)

    @staticmethod
    def information(parent, title, text,
                   buttons=_QMessageBox.StandardButton.Ok,
                   defaultButton=_QMessageBox.StandardButton.NoButton):
        return QMessageBox._show(parent, title, text, buttons, defaultButton)

    @staticmethod
    def critical(parent, title, text,
                 buttons=_QMessageBox.StandardButton.Ok,
                 defaultButton=_QMessageBox.StandardButton.NoButton):
        return QMessageBox._show(parent, title, text, buttons, defaultButton)

    @staticmethod
    def question(parent, title, text,
                 buttons=(_QMessageBox.StandardButton.Yes |
                          _QMessageBox.StandardButton.No),
                 defaultButton=_QMessageBox.StandardButton.NoButton):
        return QMessageBox._show(parent, title, text, buttons, defaultButton)
