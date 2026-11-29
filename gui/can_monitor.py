
from pathlib import Path
from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QPixmap, QPainter, QIcon, QPalette
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QWidget,
    QFrame,
    QVBoxLayout,
    QFormLayout,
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

    counters_updated = Signal(int, int)
    dashboard_message = Signal(object)
    error_reported = Signal(str)

    MAX_TABLE_ROWS = 1000

    def __init__(self, parent=None, receiver_callback=None):
        super().__init__(parent)

        self.filter_manager = CANFilterManager()
        self.software_filter_enabled = True

        self.can_receiver = None
        self.receiver_bus = None
        self.receiver_logger = None
        self.connection_available = False
        self.receiver_callback = receiver_callback
        self.receiver_manually_stopped = False

        self.received_count = 0
        self.displayed_count = 0
        self.paused_count = 0
        self.is_paused = False

        self.setup_ui()
        self.connect_signals()

    def load_svg_icon(self, name):
        icon_path = (
            Path(__file__).resolve().parent.parent
            / "assets" / "icons" / f"{name}.svg"
        )

        if not icon_path.is_file():
            return QIcon()

        renderer = QSvgRenderer(str(icon_path))
        if not renderer.isValid():
            return QIcon()

        pixmap = QPixmap(64, 64)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()

        return QIcon(pixmap)

    def create_metric_card(self, title, value, icon_name, accent):
        card = QFrame()
        card.setObjectName("statCard")
        card.setMinimumHeight(88)
        card.setMaximumHeight(100)

        layout = QHBoxLayout(card)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(12)

        icon_box = QFrame()
        icon_box.setFixedSize(40, 40)
        icon_box.setStyleSheet(
            f"background-color: {accent}22;"
            "border: none; border-radius: 10px;"
        )

        icon_layout = QVBoxLayout(icon_box)
        icon_layout.setContentsMargins(0, 0, 0, 0)

        icon_label = QLabel()
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setPixmap(
            self.load_svg_icon(icon_name).pixmap(22, 22)
        )
        icon_layout.addWidget(icon_label)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(3)

        title_label = QLabel(title.upper())
        title_label.setStyleSheet(
            "font-size: 10px; font-weight: 700; "
            "border: none;"
        )

        value_label = QLabel(str(value))
        value_label.setStyleSheet(
            f"font-size: 24px; font-weight: 700; color: {accent}; border: none;"
        )

        text_layout.addWidget(title_label)
        text_layout.addWidget(value_label)

        layout.addWidget(icon_box)
        layout.addLayout(text_layout)
        layout.addStretch()

        return card, value_label

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(14, 12, 14, 12)
        main_layout.setSpacing(12)

        # HEADER
        header_layout = QHBoxLayout()

        title_layout = QVBoxLayout()
        title_layout.setSpacing(2)

        title = QLabel("CAN Monitor")
        title.setStyleSheet(
            "font-size: 23px; font-weight: 700; padding: 2px 0;"
        )

        subtitle = QLabel("Live bus traffic and frame inspection")
        subtitle.setStyleSheet("font-size: 11px;")

        title_layout.addWidget(title)
        title_layout.addWidget(subtitle)

        header_layout.addLayout(title_layout)
        header_layout.addStretch()

        self.monitor_status = QLabel("MONITOR READY")
        self.monitor_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.monitor_status.setMinimumWidth(142)
        self.monitor_status.setStyleSheet(
            "font-size: 10px; font-weight: 700; "
            "padding: 8px 13px; border-radius: 7px;"
            "background-color: #263b57; color: #20BFE0;"
        )

        header_layout.addWidget(self.monitor_status)
        main_layout.addLayout(header_layout)

        # LIVE STATISTICS
        stats_layout = QHBoxLayout()
        stats_layout.setSpacing(10)

        self.received_card, self.received_value = self.create_metric_card(
            "Received Frames", 0, "receive", "#20BFE0"
        )
        self.displayed_card, self.displayed_value = self.create_metric_card(
            "Displayed Frames", 0, "monitor", "#60A5FA"
        )
        self.paused_card, self.paused_value = self.create_metric_card(
            "Paused Frames", 0, "logs", "#FBBF24"
        )

        stats_layout.addWidget(self.received_card)
        stats_layout.addWidget(self.displayed_card)
        stats_layout.addWidget(self.paused_card)

        main_layout.addLayout(stats_layout)

        # FILTER PANEL
        filter_group = QGroupBox("  CAN FILTER CONFIGURATION  ")
        filter_layout = QVBoxLayout(filter_group)
        filter_layout.setContentsMargins(14, 12, 14, 12)
        filter_layout.setSpacing(10)

        fields_layout = QHBoxLayout()
        fields_layout.setSpacing(12)

        self.can_id_input = QLineEdit()
        self.can_id_input.setPlaceholderText("Ex: 7E0")
        self.can_id_input.setMinimumHeight(36)

        self.mask_input = QLineEdit()
        self.mask_input.setPlaceholderText("Ex: 7FF")
        self.mask_input.setText("7FF")
        self.mask_input.setMinimumHeight(36)

        self.frame_type = QComboBox()
        self.frame_type.addItem("Standard 11-bit", False)
        self.frame_type.addItem("Extended 29-bit", True)
        self.frame_type.setMinimumHeight(36)

        def add_field(label_text, widget, stretch=1):
            field = QVBoxLayout()
            label = QLabel(label_text)
            label.setStyleSheet(
                "font-size: 10px; font-weight: 700; letter-spacing: 1px;"
            )
            field.addWidget(label)
            field.addWidget(widget)
            fields_layout.addLayout(field, stretch)

        add_field("CAN IDENTIFIER", self.can_id_input, 2)
        add_field("MASK", self.mask_input, 2)
        add_field("FRAME FORMAT", self.frame_type, 2)

        filter_layout.addLayout(fields_layout)

        buttons_layout = QHBoxLayout()
        buttons_layout.setSpacing(8)

        self.add_filter_button = QPushButton("Add Filter")
        self.remove_filter_button = QPushButton("Remove Selected")
        self.clear_filters_button = QPushButton("Clear Filters")

        self.add_filter_button.setIcon(self.load_svg_icon("transmit"))
        self.remove_filter_button.setIcon(self.load_svg_icon("error"))
        self.clear_filters_button.setIcon(self.load_svg_icon("logs"))

        for button in (
            self.add_filter_button,
            self.remove_filter_button,
            self.clear_filters_button,
        ):
            button.setMinimumHeight(34)
            button.setIconSize(QSize(16, 16))

        buttons_layout.addWidget(self.add_filter_button)
        buttons_layout.addWidget(self.remove_filter_button)
        buttons_layout.addWidget(self.clear_filters_button)
        buttons_layout.addStretch()

        filter_layout.addLayout(buttons_layout)

        filter_bottom = QHBoxLayout()

        self.filter_enabled = QCheckBox("Enable software filtering")
        self.filter_enabled.setChecked(True)
        filter_bottom.addWidget(self.filter_enabled)
        filter_bottom.addStretch()

        active_label = QLabel("ACTIVE FILTERS")
        active_label.setStyleSheet(
            "font-size: 10px; font-weight: 700; letter-spacing: 1px;"
        )
        filter_bottom.addWidget(active_label)

        filter_layout.addLayout(filter_bottom)

        self.filters_list = QListWidget()
        self.filters_list.setMinimumHeight(42)
        self.filters_list.setMaximumHeight(66)
        filter_layout.addWidget(self.filters_list)

        main_layout.addWidget(filter_group)

        # TRAFFIC CONTROLS
        traffic_toolbar = QHBoxLayout()
        traffic_toolbar.setSpacing(8)

        self.pause_button = QPushButton("Pause")
        self.clear_table_button = QPushButton("Clear Table")
        self.stop_receiver_button = QPushButton("Stop Receiver")
        self.stop_receiver_button.setEnabled(False)

        self.pause_button.setIcon(self.load_svg_icon("monitor"))
        self.clear_table_button.setIcon(self.load_svg_icon("logs"))
        self.stop_receiver_button.setIcon(self.load_svg_icon("receive"))

        for button in (
            self.pause_button,
            self.clear_table_button,
            self.stop_receiver_button,
        ):
            button.setMinimumHeight(36)
            button.setIconSize(QSize(16, 16))

        traffic_toolbar.addWidget(self.pause_button)
        traffic_toolbar.addWidget(self.clear_table_button)
        traffic_toolbar.addStretch()
        traffic_toolbar.addWidget(self.stop_receiver_button)

        main_layout.addLayout(traffic_toolbar)

        # TRAFFIC TABLE
        traffic_group = QGroupBox("  LIVE CAN TRAFFIC  ")
        traffic_layout = QVBoxLayout(traffic_group)
        traffic_layout.setContentsMargins(12, 14, 12, 12)
        traffic_layout.setSpacing(6)

        self.traffic_table = QTableWidget(0, 5)
        self.traffic_table.setHorizontalHeaderLabels([
            "TIMESTAMP", "CAN ID", "FRAME TYPE", "DLC", "DATA BYTES"
        ])

        self.traffic_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.traffic_table.verticalHeader().setVisible(False)
        self.traffic_table.verticalHeader().setDefaultSectionSize(34)
        self.traffic_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.traffic_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.traffic_table.setAlternatingRowColors(True)
        self.traffic_table.setShowGrid(False)
        self.traffic_table.setMinimumHeight(220)

        traffic_layout.addWidget(self.traffic_table)
        main_layout.addWidget(traffic_group, 1)

        # FOOTER STATISTICS
        self.traffic_status = QLabel(
            "RECEIVED: 0     |     DISPLAYED: 0     |     PAUSED: 0"
        )
        self.traffic_status.setMinimumHeight(34)
        self.traffic_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.traffic_status.setStyleSheet(
            "font-size: 11px; font-weight: 700; "
            "padding: 8px 12px; border-radius: 7px;"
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

        self.dashboard_message.emit(message)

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

    def start_receiver(self, bus, logger=None):
        """Pornește receiver-ul pe magistrala CAN indicată."""

        if bus is None:
            return False

        if self.can_receiver is not None:
            if self.can_receiver.isRunning():
                return True

        self.receiver_bus = bus
        self.receiver_logger = logger
        self.connection_available = True

        self.can_receiver = CANReceiver(
            bus,
            logger=self.receiver_logger
        )

        self.can_receiver.message_received.connect(
            self.handle_received_message
        )

        self.can_receiver.error_occurred.connect(
            self.handle_receiver_error
        )

        self.can_receiver.receiver_stopped.connect(
            self.handle_receiver_stopped
        )

        self.receiver_manually_stopped = False

        if self.receiver_callback is not None:
            self.receiver_callback(self.can_receiver)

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

        self.receiver_manually_stopped = True
        if self.receiver_callback is not None:
            self.receiver_callback(None)

        self.can_receiver = None

        self.stop_receiver_button.setText("Start Receiver")
        self.stop_receiver_button.setEnabled(
            self.receiver_bus is not None
        )

        return True

    def set_connection_available(self, connected):
        """Actualizează disponibilitatea magistralei CAN."""

        self.connection_available = bool(connected)

        if not self.connection_available:
            self.receiver_bus = None
            self.receiver_logger = None
            self.can_receiver = None
            self.receiver_manually_stopped = True

            self.stop_receiver_button.setText("Start Receiver")
            self.stop_receiver_button.setEnabled(False)
            return

        self.stop_receiver_button.setEnabled(
            self.receiver_bus is not None
        )

    def toggle_receiver(self):
        """Comută între Start Receiver și Stop Receiver."""

        if (
            self.can_receiver is not None
            and self.can_receiver.isRunning()
        ):
            self.stop_receiver()
            return

        if self.connection_available and self.receiver_bus is not None:
            self.start_receiver(
                self.receiver_bus,
                logger=self.receiver_logger
            )

    def handle_received_message(self, message):
        self.add_message(message)

    def handle_receiver_error(self, error):
        print(f"Eroare CAN Receiver: {error}")
        self.error_reported.emit(str(error))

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
            f"RECEIVED: {self.received_count}     |     "
            f"DISPLAYED: {self.displayed_count}     |     "
            f"PAUSED: {self.paused_count}"
        )

        self.received_value.setText(str(self.received_count))
        self.displayed_value.setText(str(self.displayed_count))
        self.paused_value.setText(str(self.paused_count))

        self.counters_updated.emit(
            self.received_count,
            self.displayed_count
        )

        if self.is_paused:
            self.monitor_status.setText("MONITOR PAUSED")
            self.monitor_status.setStyleSheet(
                "font-size: 10px; font-weight: 700; "
                "padding: 8px 13px; border-radius: 7px;"
                "background-color: #493b20; color: #FBBF24;"
            )
        elif (
            self.can_receiver is not None
            and self.can_receiver.isRunning()
        ):
            self.monitor_status.setText("RECEIVING LIVE")
            self.monitor_status.setStyleSheet(
                "font-size: 10px; font-weight: 700; "
                "padding: 8px 13px; border-radius: 7px;"
                "background-color: #173c35; color: #4ade80;"
            )
        else:
            self.monitor_status.setText("MONITOR READY")
            self.monitor_status.setStyleSheet(
                "font-size: 10px; font-weight: 700; "
                "padding: 8px 13px; border-radius: 7px;"
                "background-color: #263b57; color: #20BFE0;"
            )
