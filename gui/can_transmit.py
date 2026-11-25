from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QComboBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QMessageBox,
)


class CANTransmit(QWidget):
    """Interfață pentru transmiterea cadrelor CAN."""

    MAX_HISTORY_ROWS = 500

    def __init__(self, can_manager=None, parent=None):
        super().__init__(parent)

        self.can_manager = can_manager

        self.setup_ui()
        self.connect_signals()

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(12)

        title = QLabel("CAN Transmit")
        title.setStyleSheet("font-size: 20px; font-weight: bold;")
        main_layout.addWidget(title)

        # TRANSMISSION SETTINGS
        transmit_group = QGroupBox("Frame Configuration")
        transmit_layout = QVBoxLayout(transmit_group)

        # CAN ID
        id_layout = QHBoxLayout()

        id_label = QLabel("CAN ID:")
        self.can_id_input = QLineEdit()
        self.can_id_input.setPlaceholderText("Example: 7E0")

        id_layout.addWidget(id_label)
        id_layout.addWidget(self.can_id_input)

        transmit_layout.addLayout(id_layout)

        # FRAME TYPE
        type_layout = QHBoxLayout()

        type_label = QLabel("Frame Type:")

        self.frame_type = QComboBox()
        self.frame_type.addItem("Standard 11-bit", False)
        self.frame_type.addItem("Extended 29-bit", True)

        type_layout.addWidget(type_label)
        type_layout.addWidget(self.frame_type)

        transmit_layout.addLayout(type_layout)

        # DATA
        data_layout = QVBoxLayout()

        data_label = QLabel("CAN Data (HEX):")

        self.data_input = QLineEdit()
        self.data_input.setPlaceholderText(
            "Example: 02 10 01"
        )

        data_layout.addWidget(data_label)
        data_layout.addWidget(self.data_input)

        transmit_layout.addLayout(data_layout)

        # TRANSMIT BUTTON
        self.transmit_button = QPushButton("Transmit CAN Frame")
        self.transmit_button.setMinimumHeight(38)

        transmit_layout.addWidget(self.transmit_button)

        main_layout.addWidget(transmit_group)

        # STATUS
        self.status_label = QLabel("Ready")
        self.status_label.setStyleSheet(
            "padding: 8px; font-weight: bold;"
        )

        main_layout.addWidget(self.status_label)

        # TRANSMISSION HISTORY
        history_group = QGroupBox("Transmission History")
        history_layout = QVBoxLayout(history_group)

        self.history_table = QTableWidget(0, 5)

        self.history_table.setHorizontalHeaderLabels([
            "Timestamp",
            "CAN ID",
            "Type",
            "DLC",
            "Data",
        ])

        self.history_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )

        self.history_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )

        self.history_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )

        self.history_table.setAlternatingRowColors(True)

        history_layout.addWidget(self.history_table)

        self.clear_history_button = QPushButton(
            "Clear History"
        )

        history_layout.addWidget(self.clear_history_button)

        main_layout.addWidget(history_group)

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

            if len(data) > 8:
                raise ValueError(
                    "CAN clasic permite maximum 8 bytes."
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
            )

            self.add_history_entry(message)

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
        self.status_label.setText(message)
        self.status_label.setStyleSheet(
            "color: #F44336; padding: 8px; font-weight: bold;"
        )

        QMessageBox.warning(
            self,
            "CAN Transmit Error",
            message,
        )