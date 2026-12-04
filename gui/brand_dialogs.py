from pathlib import Path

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
        dialog.setText(str(text))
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

        if not pixmap.isNull():
            pixmap = pixmap.scaled(
                180, 48,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation
            )
            dialog.setIconPixmap(pixmap)
        else:
            dialog.setIcon(_QMessageBox.Icon.NoIcon)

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
