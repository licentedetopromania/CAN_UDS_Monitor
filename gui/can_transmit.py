from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QPixmap, QPainter, QIcon
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QGridLayout,
    QHBoxLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QComboBox,
    QPushButton,
    QCheckBox,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QMessageBox,
)


class CANTransmit(QWidget):
    """Interfață pentru transmiterea cadrelor CAN."""

    frame_transmitted = Signal(object)
    error_reported = Signal(str)

    MAX_HISTORY_ROWS = 500

    def __init__(self, can_manager=None, parent=None):
        super().__init__(parent)

        self.can_manager = can_manager

        self.setup_ui()
        self.connect_signals()

    def load_svg_icon(self, name):
        icon_path = (
            Path(__file__).resolve().parent.parent
            / "assets" / "icons" / f"{name}.svg"
        )

        renderer = QSvgRenderer(str(icon_path))

        if not renderer.isValid():
            print(f"SVG invalid sau lipsă: {icon_path}")
            return QIcon()

        pixmap = QPixmap(48, 48)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()

        return QIcon(pixmap)

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(14, 12, 14, 12)
        main_layout.setSpacing(14)

        # HEADER
        header_layout = QHBoxLayout()

        title_layout = QVBoxLayout()
        title_layout.setSpacing(3)

        title = QLabel("CAN Transmit")
        title.setStyleSheet(
            "font-size: 23px; font-weight: 700; padding: 2px 0;"
        )

        subtitle = QLabel(
            "Configure and transmit CAN frames to the connected bus"
        )
        subtitle.setStyleSheet("font-size: 11px;")

        title_layout.addWidget(title)
        title_layout.addWidget(subtitle)

        header_layout.addLayout(title_layout)
        header_layout.addStretch()

        header_icon = QLabel()
        header_icon.setPixmap(
            self.load_svg_icon("transmit").pixmap(30, 30)
        )
        header_icon.setFixedSize(42, 42)
        header_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)

        header_layout.addWidget(header_icon)
        main_layout.addLayout(header_layout)

        # FRAME CONFIGURATION
        transmit_group = QGroupBox("  FRAME CONFIGURATION  ")
        transmit_layout = QGridLayout(transmit_group)
        transmit_layout.setContentsMargins(16, 22, 16, 16)
        transmit_layout.setHorizontalSpacing(16)
        transmit_layout.setVerticalSpacing(8)

        labels = (
            ("CAN IDENTIFIER", 0),
            ("FRAME FORMAT", 1),
            ("CAN DATA (HEX)", 2),
        )

        for text, column in labels:
            label = QLabel(text)
            label.setStyleSheet(
                "font-size: 10px; font-weight: 700; "
                "letter-spacing: 1px;"
            )
            transmit_layout.addWidget(label, 0, column)

        self.can_id_input = QLineEdit()
        self.can_id_input.setMinimumWidth(0)
        self.can_id_input.setMinimumHeight(42)
        self.can_id_input.setTextMargins(12, 0, 12, 0)
        self.can_id_input.setPlaceholderText("Example: 7E0")

        self.frame_type = QComboBox()
        self.frame_type.addItem("Standard 11-bit", False)
        self.frame_type.addItem("Extended 29-bit", True)
        self.frame_type.setMinimumWidth(0)
        self.frame_type.setMinimumHeight(42)

        self.data_input = QLineEdit()
        self.data_input.setMinimumWidth(0)
        self.data_input.setMinimumHeight(42)
        self.data_input.setTextMargins(12, 0, 12, 0)
        self.data_input.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px;"
        )
        self.data_input.setPlaceholderText("Example: 02 10 01")

        self.can_fd_checkbox = QCheckBox("CAN-FD (up to 64 bytes)")
        self.can_fd_checkbox.setToolTip(
            "Enable only when the connected CAN adapter and bus support CAN-FD."
        )

        transmit_layout.addWidget(self.can_id_input, 1, 0)
        transmit_layout.addWidget(self.frame_type, 1, 1)
        transmit_layout.addWidget(self.data_input, 1, 2)

        for column in range(3):
            transmit_layout.setColumnStretch(column, 1)

        self.transmit_button = QPushButton("Transmit CAN Frame")
        self.transmit_button.setIcon(
            self.load_svg_icon("transmit")
        )
        self.transmit_button.setIconSize(QSize(19, 19))
        self.transmit_button.setMinimumHeight(44)
        self.transmit_button.setMinimumWidth(200)

        transmit_layout.addWidget(
            self.can_fd_checkbox, 2, 0, 1, 3
        )
        transmit_layout.addWidget(
            self.transmit_button, 3, 0, 1, 3
        )

        main_layout.addWidget(transmit_group)

        # TRANSMISSION STATUS
        self.status_label = QLabel("READY  |  Waiting for transmission")
        self.status_label.setObjectName("transmitStatus")
        self.status_label.setMinimumHeight(38)
        self.status_label.setAlignment(
            Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignLeft
        )
        self.status_label.setStyleSheet(
            "padding: 8px 12px; font-weight: 600; "
            "border-radius: 6px;"
        )

        main_layout.addWidget(self.status_label)

        # TRANSMISSION HISTORY
        history_group = QGroupBox("  TRANSMISSION HISTORY  ")
        history_layout = QVBoxLayout(history_group)
        history_layout.setContentsMargins(12, 18, 12, 12)
        history_layout.setSpacing(10)

        history_toolbar = QHBoxLayout()

        history_description = QLabel(
            "Recently transmitted CAN frames"
        )
        history_description.setStyleSheet("font-size: 11px;")

        history_toolbar.addWidget(history_description)
        history_toolbar.addStretch()

        self.clear_history_button = QPushButton("Clear History")
        self.clear_history_button.setIcon(
            self.load_svg_icon("logs")
        )
        self.clear_history_button.setIconSize(QSize(16, 16))
        self.clear_history_button.setMinimumHeight(34)

        history_toolbar.addWidget(self.clear_history_button)
        history_layout.addLayout(history_toolbar)

        self.history_table = QTableWidget(0, 5)
        self.history_table.setHorizontalHeaderLabels([
            "TIMESTAMP",
            "CAN ID",
            "FRAME TYPE",
            "DLC",
            "DATA BYTES",
        ])

        self.history_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )

        self.history_table.verticalHeader().setVisible(False)
        self.history_table.verticalHeader().setDefaultSectionSize(34)

        self.history_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.history_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.history_table.setAlternatingRowColors(True)
        self.history_table.setShowGrid(False)
        self.history_table.setMinimumHeight(220)

        history_layout.addWidget(self.history_table, 1)
        main_layout.addWidget(history_group, 1)

    def connect_signals(self):
        self.transmit_button.clicked.connect(
            self.transmit_frame
        )

        self.clear_history_button.clicked.connect(
            self.clear_history
        )

    def set_can_manager(self, can_manager):
        """Setează managerul CAN utilizat pentru transmisie."""
        self.can_manager = can_manager

    def transmit_frame(self):
        """Validează și transmite un cadru CAN."""

        if self.can_manager is None:
            self.show_error("CAN Manager nu este configurat.")
            return

        if not self.can_manager.connected:
            self.show_error("Magistrala CAN nu este conectată.")
            return

        # Validate CAN ID
        try:
            can_id_text = self.can_id_input.text().strip()

            if can_id_text.lower().startswith("0x"):
                can_id_text = can_id_text[2:]

            if not can_id_text:
                raise ValueError("Introdu un CAN ID.")

            arbitration_id = int(can_id_text, 16)

        except ValueError:
            self.show_error(
                "CAN ID invalid. Introdu valoarea în format HEX."
            )
            return

        # Frame format
        is_extended = self.frame_type.currentData()

        max_id = 0x1FFFFFFF if is_extended else 0x7FF

        if not 0 <= arbitration_id <= max_id:
            self.show_error(
                "CAN ID depășește limita formatului selectat."
            )
            return

        # Validate HEX data
        try:
            data_text = self.data_input.text().strip()

            if not data_text:
                data = bytes()
            else:
                data = bytes.fromhex(data_text)

            is_fd = self.can_fd_checkbox.isChecked()
            max_length = 64 if is_fd else 8

            if len(data) > max_length:
                raise ValueError(
                    f"{'CAN-FD' if is_fd else 'Classic CAN'} "
                    f"allows maximum {max_length} bytes."
                )

        except ValueError as error:
            self.show_error(
                f"Date HEX invalide: {error}"
            )
            return

        # Send frame
        try:
            message = self.can_manager.send_message(
                arbitration_id=arbitration_id,
                data=data,
                is_extended_id=is_extended,
                is_fd=is_fd,
            )

            self.add_history_entry(message)
            self.frame_transmitted.emit(message)

            self.status_label.setText(
                "Frame transmitted successfully."
            )

            self.status_label.setStyleSheet(
                "color: #4CAF50; padding: 8px; font-weight: bold;"
            )

        except Exception as error:
            self.show_error(
                f"Transmit error: {error}"
            )

    def add_history_entry(self, message):
        """Adaugă cadrul transmis în istoricul interfeței."""

        if self.history_table.rowCount() >= self.MAX_HISTORY_ROWS:
            self.history_table.removeRow(0)

        row = self.history_table.rowCount()
        self.history_table.insertRow(row)

        timestamp = datetime.now().strftime(
            "%H:%M:%S.%f"
        )[:-3]

        frame_type = (
            "Extended"
            if message.is_extended_id
            else "Standard"
        )

        values = [
            timestamp,
            f"{message.arbitration_id:08X}",
            frame_type,
            str(message.dlc),
            message.data.hex(" ").upper(),
        ]

        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignCenter
            )
            self.history_table.setItem(row, column, item)

        self.history_table.scrollToBottom()

    def clear_history(self):
        self.history_table.setRowCount(0)

    def show_error(self, message):
        self.error_reported.emit(str(message))
        self.status_label.setText(message)
        self.status_label.setStyleSheet(
            "color: #F44336; padding: 8px; font-weight: bold;"
        )

        QMessageBox.warning(
            self,
            "CAN Transmit Error",
            message,
        )