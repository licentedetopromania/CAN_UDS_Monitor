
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
    QCheckBox,
    QTableWidget,
    QTableWidgetItem,
    QListWidget,
    QMessageBox,
    QHeaderView,
)

from can_module.can_filters import CANFilterManager
from can_module.can_receiver import CANReceiver


class CANMonitor(QWidget):
    """Interfața pentru monitorizarea traficului CAN."""

    MAX_TABLE_ROWS = 1000

    def __init__(self, parent=None):
        super().__init__(parent)

        self.filter_manager = CANFilterManager()
        self.software_filter_enabled = True

        self.can_receiver = None
        self.receiver_bus = None

        self.received_count = 0
        self.displayed_count = 0
        self.paused_count = 0
        self.is_paused = False

        self.setup_ui()
        self.connect_signals()

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(12)

        # TITLE
        title = QLabel("CAN Monitor")
        title.setStyleSheet("font-size: 20px; font-weight: bold;")
        main_layout.addWidget(title)

        # CAN FILTERS
        filter_group = QGroupBox("CAN Filters")
        filter_layout = QVBoxLayout(filter_group)

        input_layout = QHBoxLayout()

        self.can_id_input = QLineEdit()
        self.can_id_input.setPlaceholderText("CAN ID (ex: 7E0)")
        input_layout.addWidget(self.can_id_input)

        self.mask_input = QLineEdit()
        self.mask_input.setPlaceholderText("Mask (ex: 7FF)")
        self.mask_input.setText("7FF")
        input_layout.addWidget(self.mask_input)

        self.frame_type = QComboBox()
        self.frame_type.addItem("Standard 11-bit", False)
        self.frame_type.addItem("Extended 29-bit", True)
        input_layout.addWidget(self.frame_type)

        filter_layout.addLayout(input_layout)

        button_layout = QHBoxLayout()

        self.add_filter_button = QPushButton("Add Filter")
        self.remove_filter_button = QPushButton("Remove Selected")
        self.clear_filters_button = QPushButton("Clear Filters")

        button_layout.addWidget(self.add_filter_button)
        button_layout.addWidget(self.remove_filter_button)
        button_layout.addWidget(self.clear_filters_button)

        filter_layout.addLayout(button_layout)

        self.filter_enabled = QCheckBox("Enable software filtering")
        self.filter_enabled.setChecked(True)
        filter_layout.addWidget(self.filter_enabled)

        self.filters_list = QListWidget()
        self.filters_list.setMaximumHeight(100)
        filter_layout.addWidget(self.filters_list)

        main_layout.addWidget(filter_group)

        # TRAFFIC CONTROLS
        traffic_controls = QHBoxLayout()

        self.pause_button = QPushButton("Pause")
        self.clear_table_button = QPushButton("Clear Table")
        self.stop_receiver_button = QPushButton("Stop Receiver")

        self.stop_receiver_button.setEnabled(False)

        traffic_controls.addWidget(self.pause_button)
        traffic_controls.addWidget(self.clear_table_button)
        traffic_controls.addWidget(self.stop_receiver_button)
        traffic_controls.addStretch()

        main_layout.addLayout(traffic_controls)

        # CAN TRAFFIC TABLE
        traffic_group = QGroupBox("CAN Traffic")
        traffic_layout = QVBoxLayout(traffic_group)

        self.traffic_table = QTableWidget(0, 5)

        self.traffic_table.setHorizontalHeaderLabels([
            "Timestamp",
            "CAN ID",
            "Type",
            "DLC",
            "Data",
        ])

        self.traffic_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )

        self.traffic_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )

        self.traffic_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )

        self.traffic_table.setAlternatingRowColors(True)

        traffic_layout.addWidget(self.traffic_table)
        main_layout.addWidget(traffic_group)

        # STATISTICS
        self.traffic_status = QLabel(
            "Received: 0 | Displayed: 0 | Paused: 0"
        )

        main_layout.addWidget(self.traffic_status)

    def connect_signals(self):
        self.add_filter_button.clicked.connect(self.add_filter)
        self.remove_filter_button.clicked.connect(self.remove_filter)
        self.clear_filters_button.clicked.connect(self.clear_filters)

        self.filter_enabled.toggled.connect(
            self.set_software_filter_enabled
        )

        self.pause_button.clicked.connect(self.toggle_pause)
        self.clear_table_button.clicked.connect(self.clear_table)

        self.stop_receiver_button.clicked.connect(
            self.toggle_receiver
        )

    # FILTERS

    def add_filter(self):
        try:
            can_id = int(self.can_id_input.text().strip(), 16)
            can_mask = int(self.mask_input.text().strip(), 16)
            extended = self.frame_type.currentData()

            self.filter_manager.add_filter(
                can_id,
                can_mask,
                extended,
            )

            self.refresh_filter_list()
            self.can_id_input.clear()

        except (ValueError, TypeError) as error:
            QMessageBox.warning(
                self,
                "Invalid CAN Filter",
                str(error),
            )

    def remove_filter(self):
        selected = self.filters_list.currentRow()

        if selected < 0:
            return

        filters = self.filter_manager.get_filters()

        if selected < len(filters):
            current = filters[selected]

            self.filter_manager.remove_filter(
                current["can_id"],
                current["can_mask"],
                current.get("extended"),
            )

            self.refresh_filter_list()

    def clear_filters(self):
        self.filter_manager.clear_filters()
        self.refresh_filter_list()

    def refresh_filter_list(self):
        self.filters_list.clear()

        for current in self.filter_manager.get_filters():
            if current.get("extended") is True:
                frame_type = "Extended"
            elif current.get("extended") is False:
                frame_type = "Standard"
            else:
                frame_type = "Any"

            text = (
                f"ID: 0x{current['can_id']:X} | "
                f"Mask: 0x{current['can_mask']:X} | "
                f"{frame_type}"
            )

            self.filters_list.addItem(text)

    def set_software_filter_enabled(self, enabled):
        self.software_filter_enabled = enabled

    def should_display_message(self, message):
        if not self.software_filter_enabled:
            return True

        return self.filter_manager.matches(message)

    # TRAFFIC

    def add_message(self, message):
        """Procesează și afișează un cadru CAN."""

        self.received_count += 1

        if self.is_paused:
            self.paused_count += 1
            self.update_traffic_status()
            return False

        if not self.should_display_message(message):
            self.update_traffic_status()
            return False

        if self.traffic_table.rowCount() >= self.MAX_TABLE_ROWS:
            self.traffic_table.removeRow(0)

        row = self.traffic_table.rowCount()
        self.traffic_table.insertRow(row)

        timestamp = f"{message.timestamp:.3f}"
        can_id = f"{message.arbitration_id:08X}"

        frame_type = (
            "Extended" if message.is_extended_id else "Standard"
        )

        values = [
            timestamp,
            can_id,
            frame_type,
            str(message.dlc),
            message.data.hex(" ").upper(),
        ]

        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.traffic_table.setItem(row, column, item)

        self.traffic_table.scrollToBottom()

        self.displayed_count += 1
        self.update_traffic_status()

        return True

    # PAUSE / RESUME

    def toggle_pause(self):
        self.is_paused = not self.is_paused

        if self.is_paused:
            self.pause_button.setText("Resume")
        else:
            self.pause_button.setText("Pause")

        self.update_traffic_status()

    def clear_table(self):
        self.traffic_table.setRowCount(0)
        self.displayed_count = 0
        self.update_traffic_status()

    # RECEIVER

    def start_receiver(self, bus):
        """Pornește receiver-ul pe magistrala CAN indicată."""

        if bus is None:
            return False

        if self.can_receiver is not None:
            if self.can_receiver.isRunning():
                return True

        self.receiver_bus = bus

        self.can_receiver = CANReceiver(bus)

        self.can_receiver.message_received.connect(
            self.handle_received_message
        )

        self.can_receiver.error_occurred.connect(
            self.handle_receiver_error
        )

        self.can_receiver.receiver_stopped.connect(
            self.handle_receiver_stopped
        )

        self.can_receiver.start()

        self.stop_receiver_button.setText("Stop Receiver")
        self.stop_receiver_button.setEnabled(True)

        return True

    def stop_receiver(self):
        """Oprește receiver-ul fără să deconecteze magistrala CAN."""

        if self.can_receiver is not None:
            if self.can_receiver.isRunning():
                if not self.can_receiver.stop():
                    QMessageBox.warning(
                        self,
                        "CAN Receiver",
                        "Receiver could not be stopped safely.",
                    )
                    return False

        self.can_receiver = None

        self.stop_receiver_button.setText("Start Receiver")
        self.stop_receiver_button.setEnabled(
            self.receiver_bus is not None
        )

        return True

    def toggle_receiver(self):
        """Comută între Start Receiver și Stop Receiver."""

        if (
            self.can_receiver is not None
            and self.can_receiver.isRunning()
        ):
            self.stop_receiver()
        else:
            if self.receiver_bus is not None:
                self.start_receiver(self.receiver_bus)

    def handle_received_message(self, message):
        self.add_message(message)

    def handle_receiver_error(self, error):
        print(f"Eroare CAN Receiver: {error}")

    def handle_receiver_stopped(self):
        # Nu modifica starea dacă un receiver nou este deja pornit.
        if (
            self.can_receiver is not None
            and self.can_receiver.isRunning()
        ):
            return

        self.stop_receiver_button.setText("Start Receiver")
        self.stop_receiver_button.setEnabled(
            self.receiver_bus is not None
        )

    # STATISTICS

    def update_traffic_status(self):
        self.traffic_status.setText(
            f"Received: {self.received_count} | "
            f"Displayed: {self.displayed_count} | "
            f"Paused: {self.paused_count}"
        )
