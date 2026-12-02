
from pathlib import Path
import platform
import json
import time
import can

from PySide6.QtCore import QTimer, QTime, QSettings, Qt, QSize, QPointF, QPropertyAnimation
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QBrush, QPen, QFont
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis, QScatterSeries
from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QFrame,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QMessageBox,
    QFileDialog,
    QComboBox,
    QLineEdit,
    QSpinBox,
    QDoubleSpinBox,
    QGroupBox,
    QScrollArea,
    QStyledItemDelegate,
    QStyle,
    QStyleOptionViewItem,
    QGraphicsOpacityEffect,
    QGraphicsLineItem,
    QToolTip,
)

from config.settings import (
    APP_NAME,
    APP_VERSION,
    WINDOW_WIDTH,
    WINDOW_HEIGHT,
    COLORS,
    THEMES,
)

from gui.can_monitor import CANMonitor
from gui.can_transmit import CANTransmit
from gui.uds_diagnostics import UDSDiagnostics
from gui.vehicle_catalog import VehicleCatalogWidget

from can_module.can_manager import CANManager
from can_module.adapter_discovery import AdapterDiscovery
from storage.export_manager import ExportManager

from ecu.ecu_simulator import ECUSimulator
from ecu.ecu_can_adapter import ECUCANAdapter
from ecu.dtc_database import DTCDatabase
from can_module.compact_tables import fit_compact_table


class NoFocusDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        option = QStyleOptionViewItem(option)
        option.state &= ~QStyle.StateFlag.State_HasFocus
        super().paint(painter, option, index)


class DashboardInteractiveChartView(QChartView):
    def wheelEvent(self, event):
        chart = self.chart()
        if chart is None or not hasattr(self, "x_axis"):
            super().wheelEvent(event)
            return

        delta = event.angleDelta().y()
        if delta == 0:
            event.accept()
            return

        axis = self.x_axis
        old_min = axis.min()
        old_max = axis.max()
        span = old_max - old_min

        if span <= 0:
            event.accept()
            return

        factor = 0.85 if delta > 0 else 1 / 0.85
        new_span = max(5.0, min(59.0, span * factor))
        center = (old_min + old_max) / 2
        new_min = center - new_span / 2
        new_max = center + new_span / 2

        if new_min < 0:
            new_max -= new_min
            new_min = 0.0
        if new_max > 59:
            new_min -= new_max - 59
            new_max = 59.0

        axis.setRange(max(0.0, new_min), min(59.0, new_max))
        event.accept()

    def mouseMoveEvent(self, event):
        chart = self.chart()
        if chart is None or not hasattr(self, "sample_provider"):
            super().mouseMoveEvent(event)
            return

        chart_pos = chart.mapFromScene(
            self.mapToScene(event.position().toPoint())
        )
        value = chart.mapToValue(
            chart_pos, self.rx_series
        )
        index = int(round(value.x()))

        rx_samples, tx_samples = self.sample_provider()
        if not rx_samples or not tx_samples:
            super().mouseMoveEvent(event)
            return

        index = max(0, min(index, min(len(rx_samples), len(tx_samples)) - 1))
        rx = rx_samples[index]
        tx = tx_samples[index]
        seconds_ago = len(rx_samples) - 1 - index

        QToolTip.showText(
            event.globalPosition().toPoint(),
            f"{seconds_ago} secunde în urmă\nRX: {rx} cadre/s\nTX: {tx} cadre/s",
            self
        )

        plot = chart.plotArea()
        x_min = self.x_axis.min()
        x_max = self.x_axis.max()
        if x_max > x_min:
            x = plot.left() + (
                (index - x_min) / (x_max - x_min)
            ) * plot.width()
            self.crosshair.setLine(
                x, plot.top(), x, plot.bottom()
            )
            self.crosshair.show()

        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.crosshair.hide()
        QToolTip.hideText()
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event):
        chart = self.chart()
        if chart is not None:
            chart.zoomReset()
            if hasattr(self, "x_axis"):
                self.x_axis.setRange(0, 59)
        event.accept()


class MainWindow(QMainWindow):

    def __init__(self):
        super().__init__()

        self.settings = QSettings("CAN_UDS_Monitor", "CAN_UDS_Monitor")
        self.theme_mode = self.settings.value("appearance/theme", "Auto")
        if self.theme_mode not in ("Auto", "Light", "Dark"):
            self.theme_mode = "Auto"
        self.theme_colors = THEMES["dark"]

        self.can_manager = CANManager()
        self.can_transmit = CANTransmit(self.can_manager)
        self.transmitted_count = 0
        self.dashboard_tx_bits = 0
        self.errors_count = 0
        self.can_error_frames_count = 0

        self.can_transmit.frame_transmitted.connect(
            self.update_dashboard_transmitted
        )

        self.can_transmit.error_reported.connect(
            self.update_dashboard_errors
        )

        self.ecu_simulator = ECUSimulator()
        self.dtc_database = DTCDatabase()
        self.dtc_manufacturer = "AUTO"
        self.ecu_adapter = None

        self.uds_diagnostics = UDSDiagnostics(
            self.can_manager,
            dtc_database=self.dtc_database,
            get_dtc_manufacturer=lambda: (
                None
                if self.dtc_manufacturer == "AUTO"
                else self.dtc_manufacturer
            ),
            get_dtc_vin=lambda: self.ecu_simulator.did_manager.vin,
        )

        self._disconnecting = False
        self._closing = False

        self.setWindowTitle(
            f"{APP_NAME} - v{APP_VERSION}"
        )

        self.resize(WINDOW_WIDTH, WINDOW_HEIGHT)
        self.icon_dir = Path(__file__).resolve().parent.parent / "assets" / "icons"
        self.setMinimumSize(950, 650)

        self.dashboard_uds_status = "Not tested"
        self.dashboard_uds_transaction_count = 0
        self.dashboard_uds_positive_count = 0
        self.dashboard_uds_negative_count = 0
        self.dashboard_uds_error_count = 0
        self.dashboard_uds_response_times = []

        self.setup_ui()
        self.refresh_dashboard_uds_overview()
        self.uds_diagnostics.uds_transaction_completed.connect(
            self.update_dashboard_uds_monitor
        )
        self.apply_theme()

        self._dashboard_rx_last = self.can_monitor.received_count
        self._dashboard_tx_last = self.transmitted_count
        self.dashboard_rx_samples = [0] * 60
        self.dashboard_tx_samples = [0] * 60
        self.dashboard_sample_windows = [None] * 60
        self._dashboard_last_sample_time = time.time()

        self._dashboard_rx_bits_last = self.can_monitor.bus_load_rx_bits
        self._dashboard_tx_bits_last = self.dashboard_tx_bits

        self.dashboard_activity_timer = QTimer(self)
        self.dashboard_activity_timer.setInterval(1000)
        self.dashboard_activity_timer.timeout.connect(
            self.update_dashboard_activity
        )
        self.dashboard_activity_timer.start()
        self.dashboard_uds_overview_timer = QTimer(self)
        self.dashboard_uds_overview_timer.setInterval(1000)
        self.dashboard_uds_overview_timer.timeout.connect(
            self.refresh_dashboard_uds_overview
        )
        self.dashboard_uds_overview_timer.start()

        self.theme_timer = QTimer(self)
        self.theme_timer.setInterval(60000)
        self.theme_timer.timeout.connect(self.apply_theme)
        self.theme_timer.start()

        self.connection_timer = QTimer(self)
        self.connection_timer.setInterval(250)
        self.connection_timer.timeout.connect(
            self.check_connection_health
        )
        self.connection_timer.start()

        self.ecu_refresh_timer = QTimer(self)
        self.ecu_refresh_timer.setInterval(500)
        self.ecu_refresh_timer.timeout.connect(
            self.refresh_ecu_page
        )
        self.ecu_refresh_timer.timeout.connect(
            self.refresh_logs_page
        )
        self.ecu_refresh_timer.start()

    # --------------------------------------------------
    # USER INTERFACE
    # --------------------------------------------------

    def get_icon(self, name):
        icon_path = self.icon_dir / f"{name}.svg"

        if not icon_path.is_file():
            print(f"SVG lipsă: {icon_path}")
            return QIcon()

        renderer = QSvgRenderer(str(icon_path))

        if not renderer.isValid():
            print(f"SVG invalid: {icon_path}")
            return QIcon()

        pixmap = QPixmap(64, 64)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()

        return QIcon(pixmap)

    def setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(12)

        header = QFrame()
        header_layout = QHBoxLayout(header)

        title = QLabel(APP_NAME)
        title.setObjectName("appTitle")

        self.connection_status = QLabel(
            "● Disconnected"
        )
        self.connection_status.setObjectName(
            "statusDisconnected"
        )

        self.connect_button = QPushButton(
            "Connect Virtual CAN"
        )

        self.disconnect_button = QPushButton(
            "Disconnect"
        )
        self.disconnect_button.setEnabled(False)

        header_layout.addWidget(title)
        header_layout.addStretch()

        self.theme_selector = QComboBox()
        self.theme_selector.addItems(["Auto", "Light", "Dark"])
        self.theme_selector.setCurrentText(self.theme_mode)
        self.theme_selector.setToolTip("Appearance: automatic, light or dark")
        self.theme_selector.currentTextChanged.connect(self.set_theme_mode)
        header_layout.addWidget(self.theme_selector)

        header_layout.addWidget(self.connection_status)
        header_layout.addWidget(self.connect_button)
        header_layout.addWidget(self.disconnect_button)

        main_layout.addWidget(header)

        # CAN MODE CONFIGURATION
        can_config = QFrame()
        can_config_layout = QVBoxLayout(can_config)

        self.can_mode_selector = QComboBox()
        self.can_mode_selector.addItems(["Virtual CAN", "Real CAN"])

        self.hardware_interface_selector = QComboBox()

        interfaces = sorted(
            interface
            for interface in getattr(can, "VALID_INTERFACES", ())
            if interface not in ("virtual", "udp_multicast")
        )

        for interface in interfaces:
            display = {
                "canalyst": "CANalyst-II",
                "canalystii": "CANalyst-II",
                "socketcan": "SocketCAN",
                "pcan": "PCAN",
                "slcan": "SLCAN",
                "kvaser": "Kvaser",
                "vector": "Vector",
            }.get(interface.lower(), interface.replace("_", " ").title())
            self.hardware_interface_selector.addItem(display, interface)

        self.detected_adapter_selector = QComboBox()
        self.detected_adapter_selector.addItem("Not scanned yet")

        self.scan_adapters_button = QPushButton("Scan Adapters")
        self.scan_adapters_button.clicked.connect(
            self.scan_can_adapters
        )

        self.detected_adapter_selector.currentIndexChanged.connect(
            self.select_detected_adapter
        )

        self.channel_input = QLineEdit()
        self.channel_input.setPlaceholderText(
            "e.g. CANalyst-II"
        )

        self.bitrate_spin = QSpinBox()
        self.bitrate_spin.setRange(10000, 1000000)
        self.bitrate_spin.setSingleStep(50000)
        self.bitrate_spin.setValue(500000)
        self.bitrate_spin.lineEdit().setTextMargins(12, 0, 12, 0)
        self.bitrate_spin.lineEdit().setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )

        self.backend_options_input = QLineEdit()
        self.backend_options_input.setPlaceholderText(
            'Backend options JSON (e.g. {"fd": true})'
        )
        self.backend_options_input.setToolTip(
            'Optional python-can backend parameters as JSON. '
            'Examples: {"fd": true} or {"serial": "/dev/ttyUSB0"}'
        )

        config_row_one = QHBoxLayout()
        config_row_two = QHBoxLayout()

        config_row_one.addWidget(QLabel("Mode:"))
        config_row_one.addWidget(self.can_mode_selector, 1)
        config_row_one.addWidget(QLabel("Backend:"))
        config_row_one.addWidget(self.hardware_interface_selector, 1)
        config_row_one.addWidget(QLabel("Detected:"))
        config_row_one.addWidget(self.detected_adapter_selector, 2)
        config_row_one.addWidget(self.scan_adapters_button)

        config_row_two.addWidget(QLabel("Channel:"))
        config_row_two.addWidget(self.channel_input, 1)
        config_row_two.addWidget(QLabel("Bitrate:"))
        config_row_two.addWidget(self.bitrate_spin)
        config_row_two.addWidget(self.backend_options_input, 2)

        can_config_layout.addLayout(config_row_one)
        can_config_layout.addLayout(config_row_two)

        for widget in (
            self.can_mode_selector,
            self.hardware_interface_selector,
            self.detected_adapter_selector,
            self.channel_input,
            self.bitrate_spin,
            self.backend_options_input,
        ):
            widget.setMinimumHeight(42)
            widget.setStyleSheet(
                "font-family: Menlo, monospace; font-size: 14px;"
            )

        self.can_mode_selector.setMinimumWidth(145)
        self.hardware_interface_selector.setMinimumWidth(145)
        self.detected_adapter_selector.setMinimumWidth(220)
        self.channel_input.setMinimumWidth(145)
        self.bitrate_spin.setMinimumWidth(125)
        self.backend_options_input.setMinimumWidth(260)

        # Unified CAN field styling
        can_field_style = """
            QLineEdit, QComboBox, QSpinBox {
                font-family: Menlo, monospace;
                font-size: 14px;
                min-height: 42px;
                padding: 0px;
            }
        """

        for widget in (
            self.can_mode_selector,
            self.hardware_interface_selector,
            self.detected_adapter_selector,
            self.channel_input,
            self.bitrate_spin,
            self.backend_options_input,
        ):
            widget.setStyleSheet(can_field_style)

        # Identical 12px left inset for editable text
        self.channel_input.setTextMargins(12, 0, 12, 0)
        self.backend_options_input.setTextMargins(12, 0, 12, 0)
        self.bitrate_spin.lineEdit().setTextMargins(12, 0, 12, 0)

        # Keep combo boxes non-editable and selectable
        for combo in (
            self.can_mode_selector,
            self.hardware_interface_selector,
            self.detected_adapter_selector,
        ):
            combo.setEditable(False)
            combo.setStyleSheet("""
                QComboBox {
                    padding-left: 12px;
                    padding-right: 32px;
                    font-family: Menlo, monospace;
                    font-size: 14px;
                    min-height: 42px;
                }
                QComboBox::drop-down {
                    width: 28px;
                }
            """)

        self.bitrate_spin.lineEdit().setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )

        main_layout.addWidget(can_config)


        connection_bar = QFrame()
        connection_layout = QHBoxLayout(connection_bar)

        self.interface_label = QLabel(
            "Interface: Not configured"
        )

        self.channel_label = QLabel(
            "Channel: —"
        )

        self.bitrate_label = QLabel(
            "Bitrate: —"
        )

        self.can_fd_label = QLabel("CAN FD: N/A")
        self.can_fd_label.setToolTip(
            "CAN FD configuration requested for the active connection"
        )

        connection_layout.addWidget(self.interface_label)
        connection_layout.addWidget(self.channel_label)
        connection_layout.addWidget(self.bitrate_label)
        connection_layout.addWidget(self.can_fd_label)
        connection_layout.addStretch()

        main_layout.addWidget(connection_bar)

        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(False)
        self.tabs.setElideMode(Qt.TextElideMode.ElideNone)
        self.tabs.setIconSize(QSize(16, 16))


        self.can_monitor = CANMonitor(
            receiver_callback=self.can_manager.set_receiver
        )

        self.can_monitor.counters_updated.connect(
            self.update_dashboard_can_counters
        )
        self.can_monitor.error_reported.connect(
            self.update_dashboard_errors
        )
        self.can_monitor.error_frame_count_updated.connect(
            self.update_dashboard_can_error_frames
        )
        self.can_monitor.dashboard_message.connect(
            lambda message: self.add_dashboard_traffic(message, "RX")
        )


        self.tabs.addTab(
            self.create_dashboard(),
            self.get_icon("dashboard"),
            "Dashboard"
        )
        self.tabs.addTab(
            self.can_monitor,
            self.get_icon("monitor"),
            "CAN Monitor"
        )
        can_transmit_scroll = QScrollArea()
        can_transmit_scroll.setWidgetResizable(True)
        can_transmit_scroll.setFrameShape(QFrame.Shape.NoFrame)

        can_transmit_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        can_transmit_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        can_transmit_scroll.setWidget(self.can_transmit)

        self.tabs.addTab(
            can_transmit_scroll,
            self.get_icon("transmit"),
            "CAN Transmit"
        )

        self.tabs.addTab(
            self.uds_diagnostics,
            self.get_icon("diagnostics"),
            "UDS Diagnostics"
        )

        self.tabs.addTab(
            self.create_ecu_simulator_page(),
            self.get_icon("ecu"),
            "ECU Simulator"
        )

        self.vehicle_catalog = VehicleCatalogWidget()
        self.tabs.addTab(
            self.vehicle_catalog,
            self.get_icon("dashboard"),
            "Catalog Auto"
        )

        self.tabs.addTab(
            self.create_logs_page(),
            self.get_icon("logs"),
            "Logs"
        )

        self.tabs.addTab(
            self.create_hardware_diagnostics_page(),
            self.get_icon("diagnostics"),
            "Hardware Diagnostics"
        )

        main_layout.addWidget(self.tabs)

        system_name = platform.system()

        if system_name == "Darwin":
            os_name = "macOS"
        elif system_name == "Windows":
            os_name = "Windows"
        elif system_name == "Linux":
            os_name = "Linux"
        else:
            os_name = system_name

        footer = QLabel(
            f"{APP_NAME} | Version {APP_VERSION} | {os_name}"
        )
        footer.setObjectName("footer")

        main_layout.addWidget(footer)

        self.connect_button.clicked.connect(
            self.connect_can
        )

        self.can_mode_selector.currentTextChanged.connect(
            self.update_can_mode_controls
        )
        self.update_can_mode_controls()

        self.disconnect_button.clicked.connect(
            self.disconnect_can
        )

        self.uds_diagnostics.set_controls_enabled(False)

    # --------------------------------------------------
    # ECU SIMULATOR PAGE
    # --------------------------------------------------

    def create_ecu_simulator_page(self):
        page = QWidget()

        outer_layout = QVBoxLayout(page)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        content = QWidget()
        content.setMinimumWidth(0)

        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.setSpacing(14)

        heading = QLabel("ECU Simulator")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)

        # ECU STATUS
        status_group = QGroupBox("Simulator Status")
        status_group.setMinimumHeight(90)

        status_layout = QHBoxLayout(status_group)
        status_layout.setContentsMargins(16, 22, 16, 16)
        status_layout.setSpacing(20)

        self.ecu_connection_label = QLabel("● Disconnected")
        self.ecu_engine_label = QLabel("Engine: Stopped")
        self.ecu_session_label = QLabel("UDS Session: Default")

        for label in (
            self.ecu_connection_label,
            self.ecu_engine_label,
            self.ecu_session_label,
        ):
            label.setMinimumWidth(0)
            label.setWordWrap(True)
            label.setAlignment(
                Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignVCenter
            )
            status_layout.addWidget(label, 1)

        layout.addWidget(status_group)

        # VEHICLE IDENTIFICATION
        vehicle_group = QGroupBox("Vehicle Identification")
        vehicle_group.setMinimumHeight(100)

        vehicle_layout = QHBoxLayout(vehicle_group)
        vehicle_layout.setContentsMargins(16, 22, 16, 16)
        vehicle_layout.setSpacing(14)

        vin_label = QLabel("VIN:")
        vin_label.setMinimumWidth(40)

        self.vin_input = QLineEdit(
            self.ecu_simulator.did_manager.vin
        )
        self.vin_input.setMaxLength(17)
        self.vin_input.setMinimumWidth(0)
        self.vin_input.setMinimumHeight(38)
        self.vin_input.setPlaceholderText(
            "Enter 17-character VIN"
        )

        self.save_vin_button = QPushButton("Save VIN")
        self.save_vin_button.setMinimumWidth(110)
        self.save_vin_button.setMinimumHeight(38)

        self.save_vin_button.clicked.connect(
            self.save_ecu_vin
        )

        vehicle_layout.addWidget(vin_label)
        vehicle_layout.addWidget(self.vin_input, 1)
        vehicle_layout.addWidget(self.save_vin_button)

        layout.addWidget(vehicle_group)

        # ECU PARAMETERS
        parameters_group = QGroupBox("ECU Parameters")
        parameters_group.setMinimumHeight(310)

        parameters_layout = QVBoxLayout(parameters_group)
        parameters_layout.setContentsMargins(20, 24, 20, 18)
        parameters_layout.setSpacing(18)

        parameters_form = QFormLayout()
        parameters_form.setHorizontalSpacing(30)
        parameters_form.setVerticalSpacing(16)

        parameters_form.setLabelAlignment(
            Qt.AlignmentFlag.AlignRight
            | Qt.AlignmentFlag.AlignVCenter
        )

        parameters_form.setFieldGrowthPolicy(
            QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow
        )

        self.rpm_input = QSpinBox()
        self.rpm_input.setRange(0, 10000)
        self.rpm_input.setSuffix(" RPM")
        self.rpm_input.setValue(
            self.ecu_simulator.state.engine_rpm
        )

        self.temperature_input = QSpinBox()
        self.temperature_input.setRange(-40, 215)
        self.temperature_input.setSuffix(" °C")
        self.temperature_input.setValue(
            self.ecu_simulator.state.coolant_temperature
        )

        self.speed_input = QSpinBox()
        self.speed_input.setRange(0, 255)
        self.speed_input.setSuffix(" km/h")
        self.speed_input.setValue(
            self.ecu_simulator.state.vehicle_speed
        )

        self.voltage_input = QDoubleSpinBox()
        self.voltage_input.setRange(0, 20)
        self.voltage_input.setDecimals(1)
        self.voltage_input.setSingleStep(0.1)
        self.voltage_input.setSuffix(" V")
        self.voltage_input.setValue(
            self.ecu_simulator.state.voltage
        )

        for widget in (
            self.rpm_input,
            self.temperature_input,
            self.speed_input,
            self.voltage_input,
        ):
            widget.setMinimumWidth(210)
            widget.setMinimumHeight(44)
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)

        parameters_form.addRow("Engine RPM:", self.rpm_input)
        parameters_form.addRow(
            "Coolant Temperature:",
            self.temperature_input
        )
        parameters_form.addRow("Vehicle Speed:", self.speed_input)
        parameters_form.addRow("Battery Voltage:", self.voltage_input)

        parameters_layout.addLayout(parameters_form)

        parameters_buttons = QHBoxLayout()
        parameters_buttons.setSpacing(12)

        self.apply_parameters_button = QPushButton(
            "Apply Parameters"
        )
        self.apply_parameters_button.clicked.connect(
            self.apply_ecu_parameters
        )

        self.engine_start_button = QPushButton("Start Engine")
        self.engine_start_button.clicked.connect(
            self.start_engine
        )

        self.engine_stop_button = QPushButton("Stop Engine")
        self.engine_stop_button.clicked.connect(
            self.stop_engine
        )

        for button in (
            self.apply_parameters_button,
            self.engine_start_button,
            self.engine_stop_button,
        ):
            button.setMinimumHeight(40)

        parameters_buttons.addWidget(
            self.apply_parameters_button
        )
        parameters_buttons.addStretch()
        parameters_buttons.addWidget(
            self.engine_start_button
        )
        parameters_buttons.addWidget(
            self.engine_stop_button
        )

        parameters_layout.addLayout(parameters_buttons)

        layout.addWidget(parameters_group)

        # LIVE ECU DATA
        live_group = QGroupBox("Live ECU Data")
        live_group.setMinimumHeight(100)

        live_layout = QHBoxLayout(live_group)
        live_layout.setContentsMargins(16, 22, 16, 16)
        live_layout.setSpacing(20)

        self.live_rpm_label = QLabel("RPM: 0")
        self.live_temperature_label = QLabel("Temperature: 90 °C")
        self.live_speed_label = QLabel("Speed: 0 km/h")
        self.live_voltage_label = QLabel("Voltage: 12.6 V")

        for label in (
            self.live_rpm_label,
            self.live_temperature_label,
            self.live_speed_label,
            self.live_voltage_label,
        ):
            label.setMinimumWidth(0)
            label.setWordWrap(True)
            label.setMinimumHeight(35)
            live_layout.addWidget(label, 1)

        layout.addWidget(live_group)

        # DTC MANAGEMENT
        dtc_group = QGroupBox("DTC Management")
        dtc_group.setMinimumHeight(280)

        dtc_layout = QVBoxLayout(dtc_group)
        dtc_layout.setContentsMargins(16, 20, 16, 16)
        dtc_layout.setSpacing(12)

        dtc_input_layout = QHBoxLayout()
        dtc_input_layout.setSpacing(12)

        self.dtc_code_input = QLineEdit()
        self.dtc_code_input.setPlaceholderText(
            "DTC code in hexadecimal, e.g. 123456"
        )
        self.dtc_code_input.setMaxLength(6)
        self.dtc_code_input.setMinimumWidth(220)
        self.dtc_code_input.setMinimumHeight(36)

        self.dtc_status_input = QSpinBox()
        self.dtc_status_input.setRange(0, 255)
        self.dtc_status_input.setValue(0x2F)
        self.dtc_status_input.setPrefix("Status: ")
        self.dtc_status_input.setMinimumWidth(130)
        self.dtc_status_input.setMinimumHeight(36)
        self.dtc_status_input.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.add_dtc_button = QPushButton("Add DTC")
        self.add_dtc_button.setMinimumWidth(110)
        self.add_dtc_button.setMinimumHeight(36)
        self.add_dtc_button.clicked.connect(self.add_ecu_dtc)

        dtc_input_layout.addWidget(self.dtc_code_input, 1)
        dtc_input_layout.addWidget(self.dtc_status_input)
        dtc_input_layout.addWidget(self.add_dtc_button)

        dtc_layout.addLayout(dtc_input_layout)

        manufacturer_layout = QHBoxLayout()
        manufacturer_label = QLabel("DTC Manufacturer:")

        self.dtc_manufacturer_selector = QComboBox()

        manufacturer_labels = {
            "MERCEDES-BENZ": "Mercedes-Benz",
            "ALFA-ROMEO": "Alfa Romeo",
            "LAND-ROVER": "Land Rover",
            "ROLLS-ROYCE": "Rolls-Royce",
            "ASTON-MARTIN": "Aston Martin",
            "SKODA": "Škoda",
            "CITROEN": "Citroën",
            "DS": "DS Automobiles",
        }

        self.dtc_manufacturer_selector.addItem("Auto (VIN)", "AUTO")

        for manufacturer in self.dtc_database.DATABASE_FILES:
            if manufacturer in ("standard_obd2", "standard_uds", "demo_uds"):
                continue

            label = manufacturer_labels.get(
                manufacturer,
                manufacturer.replace("-", " ").title()
            )
            self.dtc_manufacturer_selector.addItem(label, manufacturer)
        self.dtc_manufacturer_selector.setMinimumHeight(34)
        self.dtc_manufacturer_selector.currentIndexChanged.connect(
            self.on_dtc_manufacturer_changed
        )

        manufacturer_layout.addWidget(manufacturer_label)
        manufacturer_layout.addWidget(
            self.dtc_manufacturer_selector, 1
        )
        dtc_layout.addLayout(manufacturer_layout)

        self.dtc_table = QTableWidget(0, 6)
        fit_compact_table(self.dtc_table, max_height=240)
        self._last_displayed_dtcs = None
        self.dtc_table.setHorizontalHeaderLabels([
            "DTC Code",
            "Status",
            "Description",
            "System",
            "Component",
            "Severity",
        ])

        self.dtc_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )

        self.dtc_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )

        self.dtc_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )

        self.dtc_table.setMinimumHeight(160)
        self.dtc_table.setAlternatingRowColors(True)

        dtc_layout.addWidget(self.dtc_table)

        dtc_buttons = QHBoxLayout()
        dtc_buttons.setSpacing(12)

        self.remove_dtc_button = QPushButton(
            "Remove Selected DTC"
        )
        self.remove_dtc_button.setMinimumHeight(36)
        self.remove_dtc_button.clicked.connect(
            self.remove_selected_dtc
        )

        self.clear_dtcs_button = QPushButton("Clear All DTCs")
        self.clear_dtcs_button.setMinimumHeight(36)
        self.clear_dtcs_button.clicked.connect(
            self.clear_ecu_dtcs
        )

        dtc_buttons.addWidget(self.remove_dtc_button)
        dtc_buttons.addWidget(self.clear_dtcs_button)
        dtc_buttons.addStretch()

        dtc_layout.addLayout(dtc_buttons)

        layout.addWidget(dtc_group)
        layout.addStretch(1)

        scroll.setWidget(content)
        outer_layout.addWidget(scroll)

        self.refresh_ecu_page()

        return page

    # --------------------------------------------------
    # DTC DATABASE
    # --------------------------------------------------

    def on_dtc_manufacturer_changed(self, index):
        manufacturer = self.dtc_manufacturer_selector.itemData(index)

        self.dtc_manufacturer = manufacturer or "AUTO"
        self._last_displayed_dtcs = None
        self.refresh_ecu_page()

    def save_ecu_vin(self):
        vin = self.vin_input.text().strip().upper()

        if len(vin) != 17:
            QMessageBox.warning(
                self,
                "Invalid VIN",
                "VIN must contain exactly 17 characters."
            )
            return

        try:
            vin.encode("ascii")
        except UnicodeEncodeError:
            QMessageBox.warning(
                self,
                "Invalid VIN",
                "VIN must contain ASCII characters only."
            )
            return

        if any(
            character in vin
            for character in ("I", "O", "Q")
        ):
            QMessageBox.warning(
                self,
                "Invalid VIN",
                "VIN cannot contain I, O or Q."
            )
            return

        self.ecu_simulator.did_manager.vin = vin
        self.vin_input.setText(vin)

        QMessageBox.information(
            self,
            "VIN Updated",
            f"ECU VIN updated successfully:\n{vin}"
        )

    def apply_ecu_parameters(self):
        state = self.ecu_simulator.state

        try:
            rpm = self.rpm_input.value()
            temperature = self.temperature_input.value()
            speed = self.speed_input.value()
            voltage = self.voltage_input.value()

            # Actualizăm RPM fără să pornim sau să oprim motorul.
            state.set_engine_rpm(
                rpm,
                update_engine_state=False
            )

            state.set_coolant_temperature(temperature)
            state.set_vehicle_speed(speed)
            state.set_voltage(voltage)

            self.refresh_ecu_page()

        except ValueError as error:
            QMessageBox.warning(
                self,
                "Invalid ECU Parameter",
                str(error)
            )

    def start_engine(self):
        try:
            state = self.ecu_simulator.state

            # Folosim RPM introdus de utilizator.
            # 800 RPM este valoarea implicită doar dacă RPM este zero.
            rpm = self.rpm_input.value()

            if rpm <= 0:
                rpm = 800

            # Pornirea motorului actualizează engine_running.
            state.set_engine_rpm(rpm)

            self.rpm_input.setValue(rpm)

            self.refresh_ecu_page()

        except ValueError as error:
            QMessageBox.warning(
                self,
                "Engine Error",
                str(error)
            )

    def stop_engine(self):
        try:
            self.ecu_simulator.state.set_engine_rpm(0)
            self.ecu_simulator.state.set_vehicle_speed(0)

            self.rpm_input.setValue(0)
            self.speed_input.setValue(0)

            self.refresh_ecu_page()

        except ValueError as error:
            QMessageBox.warning(
                self,
                "Engine Error",
                str(error)
            )

    def add_ecu_dtc(self):
        code_text = self.dtc_code_input.text().strip()

        if not code_text:
            QMessageBox.warning(
                self,
                "Invalid DTC",
                "Enter a hexadecimal DTC code."
            )
            return

        try:
            code = int(code_text, 16)

            if not 0 <= code <= 0xFFFFFF:
                raise ValueError(
                    "DTC must be between 000000 and FFFFFF."
                )

            status = self.dtc_status_input.value()

            self.ecu_simulator.add_dtc(
                code,
                status
            )

            self.dtc_code_input.clear()
            self.refresh_ecu_page()

        except ValueError as error:
            QMessageBox.warning(
                self,
                "Invalid DTC",
                str(error)
            )

    def remove_selected_dtc(self):
        row = self.dtc_table.currentRow()

        if row < 0:
            QMessageBox.information(
                self,
                "DTC Management",
                "Select a DTC first."
            )
            return

        code_item = self.dtc_table.item(row, 0)

        if code_item is None:
            return

        try:
            code = int(code_item.text(), 16)

            self.ecu_simulator.dtc_manager.remove_dtc(
                code
            )

            self.refresh_ecu_page()

        except ValueError as error:
            QMessageBox.warning(
                self,
                "DTC Error",
                str(error)
            )

    def clear_ecu_dtcs(self):
        if not self.ecu_simulator.dtc_manager.has_dtcs():
            QMessageBox.information(
                self,
                "DTC Management",
                "There are no stored DTCs."
            )
            return

        answer = QMessageBox.question(
            self,
            "Clear DTCs",
            "Are you sure you want to clear all DTCs?",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        self.ecu_simulator.dtc_manager.clear_dtcs()
        self.refresh_ecu_page()

    def refresh_ecu_page(self):
        if not hasattr(self, "ecu_connection_label"):
            return

        state = self.ecu_simulator.state
        status = self.ecu_simulator.get_status()

        adapter_running = (
            self.ecu_adapter is not None
            and self.ecu_adapter._thread is not None
            and self.ecu_adapter._thread.is_alive()
            and self.ecu_adapter.error is None
        )

        ecu_online = self.can_manager.connected and adapter_running

        if ecu_online:
            self.ecu_connection_label.setText(
                "● ECU Connected"
            )
            self.ecu_connection_label.setStyleSheet(
                f"color: {self.theme_colors['success']}; font-weight: bold;"
            )
        else:
            self.ecu_connection_label.setText(
                "● ECU Offline"
            )
            self.ecu_connection_label.setStyleSheet(
                f"color: {self.theme_colors['warning']}; font-weight: bold;"
            )

        if hasattr(self, "dashboard_ecu_status_label"):
            real_mode = (
                self.can_mode_selector.currentText() == "Real CAN"
            )

            if real_mode:
                dashboard_status = (
                    "Status: ECU response not verified"
                    if self.can_manager.connected
                    else "Status: CAN disconnected"
                )
            else:
                dashboard_status = (
                    "Status: ECU Connected"
                    if ecu_online
                    else "Status: ECU Offline"
                )

            self.dashboard_ecu_status_label.setText(
                "Address: 0x7E0\n"
                "Response ID: 0x7E8\n"
                f"{dashboard_status}"
            )

        engine_text = (
            "Running"
            if status["engine_running"]
            else "Stopped"
        )

        self.ecu_engine_label.setText(
            f"Engine: {engine_text}"
        )

        session_names = {
            0x01: "Default",
            0x02: "Programming",
            0x03: "Extended Diagnostic",
        }

        session_name = session_names.get(
            status["session"],
            "Unknown"
        )

        self.ecu_session_label.setText(
            f"UDS Session: {session_name}"
        )

        # Live ECU Data
        self.live_rpm_label.setText(
            f"RPM: {status['engine_rpm']}"
        )

        self.live_temperature_label.setText(
            f"Temperature: {status['coolant_temperature']} °C"
        )

        self.live_speed_label.setText(
            f"Speed: {status['vehicle_speed']} km/h"
        )

        self.live_voltage_label.setText(
            f"Voltage: {status['voltage']:.1f} V"
        )

        # Nu actualizăm automat câmpurile de introducere
        # la fiecare 500 ms. Astfel, timerul nu suprascrie
        # valorile introduse de utilizator.

        if not self.vin_input.hasFocus():
            self.vin_input.setText(
                self.ecu_simulator.did_manager.vin
            )

        self.engine_start_button.setEnabled(
            not status["engine_running"]
        )

        self.engine_stop_button.setEnabled(
            status["engine_running"]
        )

        # Update DTC table only when data changes
        dtcs = self.ecu_simulator.dtc_manager.get_dtcs()

        current_dtcs = tuple(
            sorted(
                (dtc["code"], dtc["status"])
                for dtc in dtcs
            )
        )

        if current_dtcs != self._last_displayed_dtcs:
            selected_codes = set()

            for index in self.dtc_table.selectionModel().selectedRows():
                item = self.dtc_table.item(index.row(), 0)

                if item is not None:
                    selected_codes.add(item.text())

            self.dtc_table.setRowCount(0)

            for dtc in dtcs:
                row = self.dtc_table.rowCount()
                self.dtc_table.insertRow(row)

                code = f"{dtc['code']:06X}"

                code_item = QTableWidgetItem(code)
                status_item = QTableWidgetItem(
                    f"0x{dtc['status']:02X}"
                )

                manufacturer = (
                    None
                    if self.dtc_manufacturer == "AUTO"
                    else self.dtc_manufacturer
                )

                description_data = self.dtc_database.lookup(
                    dtc["code"],
                    manufacturer=manufacturer,
                    vin=(
                        self.ecu_simulator.did_manager.vin
                        if manufacturer is None
                        else None
                    ),
                )

                description_item = QTableWidgetItem(
                    description_data["description"]
                )
                system_item = QTableWidgetItem(
                    description_data["system"]
                )
                component_item = QTableWidgetItem(
                    description_data["component"]
                )
                severity_item = QTableWidgetItem(
                    description_data["severity"]
                )

                self.dtc_table.setItem(row, 0, code_item)
                self.dtc_table.setItem(row, 1, status_item)
                self.dtc_table.setItem(row, 2, description_item)
                self.dtc_table.setItem(row, 3, system_item)
                self.dtc_table.setItem(row, 4, component_item)
                self.dtc_table.setItem(row, 5, severity_item)

                if code in selected_codes:
                    self.dtc_table.selectRow(row)

            self._last_displayed_dtcs = current_dtcs

    def scan_can_adapters(self):
        if self.can_manager.connected:
            return

        self.scan_adapters_button.setEnabled(False)
        self.detected_adapter_selector.clear()
        self.detected_adapter_selector.addItem("Scanning...")

        try:
            result = AdapterDiscovery().scan()
            detected = []

            for config in result.get("detected_adapters", []):
                interface = config.get("interface")
                channel = config.get("channel")

                if not interface:
                    continue

                item = {
                    "kind": "can",
                    "interface": interface,
                    "channel": channel,
                }

                if item not in detected:
                    detected.append(item)

            usb_inventory = result.get("usb_inventory", {})
            usb_devices = usb_inventory.get("devices", [])

            self.detected_adapter_selector.clear()

            if not detected and not usb_devices:
                self.detected_adapter_selector.addItem(
                    "No CAN adapter or USB device detected"
                )
            else:
                if not detected:
                    self.detected_adapter_selector.addItem(
                        "No CAN configuration detected"
                    )

                for adapter in detected:
                    description = (
                        f"{adapter['interface']} / {adapter['channel']}"
                        if adapter["channel"] is not None
                        else adapter["interface"]
                    )

                    self.detected_adapter_selector.addItem(
                        "CAN: " + description,
                        adapter
                    )

                for device in usb_devices:
                    vid = device.get("vid")
                    pid = device.get("pid")

                    usb_ids = (
                        f"VID:PID {vid:04X}:{pid:04X}"
                        if isinstance(vid, int) and isinstance(pid, int)
                        else "VID/PID unavailable"
                    )

                    prefix = (
                        "Possible CAN USB"
                        if device.get("classification") == "possible_can_adapter"
                        else "USB"
                    )

                    description = (
                        f"{prefix}: {device.get('name', 'Unknown')} | "
                        f"{device.get('manufacturer', 'Unknown')} | "
                        f"{usb_ids}"
                    )

                    self.detected_adapter_selector.addItem(
                        description,
                        {"kind": "usb", "device": device}
                    )

            details = (
                f"CAN configurations detected: {len(detected)}\n"
                f"USB devices detected: {len(usb_devices)}\n"
                f"Possible CAN USB devices: "
                f"{len(usb_inventory.get('possible_can_adapters', []))}"
            )

            warnings_list = result.get("warnings", [])
            usb_errors = usb_inventory.get("errors", [])

            if warnings_list:
                details += (
                    "\n\nOptional CAN driver warnings: "
                    + str(len(warnings_list))
                )

            if usb_errors:
                details += (
                    "\nUSB scan warnings: "
                    + "; ".join(usb_errors)
                )

            QMessageBox.information(
                self,
                "CAN and USB Adapter Scan",
                details
            )

        except Exception as error:
            self.detected_adapter_selector.clear()
            self.detected_adapter_selector.addItem("Scan failed")

            QMessageBox.warning(
                self,
                "CAN Adapter Scan",
                f"Adapter detection failed:\n{error}"
            )

        finally:
            self.scan_adapters_button.setEnabled(
                not self.can_manager.connected
                and self.can_mode_selector.currentText() == "Real CAN"
            )

    def select_detected_adapter(self, index):
        if index < 0:
            return

        adapter = self.detected_adapter_selector.itemData(index)

        if not isinstance(adapter, dict):
            return

        interface = adapter.get("interface")
        channel = adapter.get("channel")

        if interface:
            backend_index = self.hardware_interface_selector.findData(interface)
            if backend_index >= 0:
                self.hardware_interface_selector.setCurrentIndex(backend_index)
            else:
                display = {
                    "canalyst": "CANalyst-II",
                    "canalystii": "CANalyst-II",
                    "socketcan": "SocketCAN",
                    "pcan": "PCAN",
                    "slcan": "SLCAN",
                    "kvaser": "Kvaser",
                    "vector": "Vector",
                }.get(str(interface).lower(), str(interface))
                self.hardware_interface_selector.setCurrentText(display)

        if channel is not None:
            self.channel_input.setText(str(channel))

    # --------------------------------------------------
    # CONNECTION STATE
    # --------------------------------------------------

    def update_can_mode_controls(self, *_args):
        connected = self.can_manager.connected
        real_mode = (
            self.can_mode_selector.currentText() == "Real CAN"
        )

        self.can_mode_selector.setEnabled(not connected)
        self.hardware_interface_selector.setEnabled(
            not connected and real_mode
        )
        self.channel_input.setEnabled(
            not connected and real_mode
        )
        self.bitrate_spin.setEnabled(
            not connected and real_mode
        )
        self.backend_options_input.setEnabled(
            not connected and real_mode
        )

        self.detected_adapter_selector.setEnabled(
            not connected and real_mode
        )

        self.scan_adapters_button.setEnabled(
            not connected and real_mode
        )

        self.connect_button.setText(
            "Connect Real CAN" if real_mode
            else "Connect Virtual CAN"
        )


        if hasattr(self, "system_status_label"):
            if connected:
                active_interface = str(
                    getattr(self.can_manager, "interface", "") or ""
                ).strip().lower()

                if active_interface == "virtual":
                    mode_label = "Virtual CAN"
                elif active_interface:
                    mode_label = "Real CAN"
                else:
                    mode_label = self.can_mode_selector.currentText()
            else:
                mode_label = self.can_mode_selector.currentText()

            status_lines = [
                line
                for line in self.system_status_label.text().splitlines()
                if not line.startswith("CAN mode:")
            ]

            insert_at = (
                1 if status_lines
                and status_lines[0] == "Application initialized"
                else 0
            )
            status_lines.insert(insert_at, f"CAN mode: {mode_label}")
            self.system_status_label.setText("\n".join(status_lines))

    def update_connection_ui(self, connected):
        if connected:
            self.connection_status.setText("● Connected")
            self.connection_status.setObjectName("statusConnected")
            self.connection_status.setStyleSheet(
                f"color: {self.theme_colors['success']}; font-weight: bold;"
            )

            interface = self.can_manager.interface or "unknown"
            channel = self.can_manager.channel or "—"
            bitrate = self.can_manager.bitrate

            if interface.lower() == "virtual":
                interface = "virtual"

            self.interface_label.setText(
                f"Interface: {interface}"
            )
            self.channel_label.setText(
                f"Channel: {channel}"
            )
            self.bitrate_label.setText(
                "Bitrate: virtual" if interface == "virtual"
                else (
                    "Bitrate: —" if bitrate is None
                    else f"Bitrate: {bitrate}"
                )
            )

        else:
            self.connection_status.setText("● Disconnected")
            self.connection_status.setObjectName("statusDisconnected")
            self.connection_status.setStyleSheet(
                f"color: {self.theme_colors['warning']}; font-weight: bold;"
            )

            self.interface_label.setText("Interface: Not configured")
            self.channel_label.setText("Channel: —")
            self.bitrate_label.setText("Bitrate: —")

        if not connected or str(
            getattr(self.can_manager, "interface", "") or ""
        ).lower() == "virtual":
            self.can_fd_label.setText("CAN FD: N/A")
        else:
            fd_enabled = bool(
                getattr(self.can_manager, "can_fd_enabled", False)
            )
            self.can_fd_label.setText(
                "CAN FD: ENABLED" if fd_enabled
                else "CAN FD: DISABLED"
            )

        interface = self.can_manager.interface or "virtual"
        channel = self.can_manager.channel or "can_test"

        can_status = (
            f"CAN interface: Connected ({interface} / {channel})"
            if connected else "CAN interface: Not connected"
        )

        self.system_status_label.setText(
            "Application initialized\n"
            f"{can_status}\n"
            f"UDS: {self.dashboard_uds_status}"
        )

        self.connect_button.setEnabled(not connected)
        self.disconnect_button.setEnabled(connected)

        self.update_can_mode_controls()

        self.uds_diagnostics.set_controls_enabled(connected)
        self.can_monitor.set_connection_available(connected)
        self.refresh_ecu_page()

    # --------------------------------------------------
    # CAN CONNECTION
    # --------------------------------------------------

    def connect_can(self):
        if self.can_manager.connected:
            return

        real_mode = (
            self.can_mode_selector.currentText() == "Real CAN"
        )

        if real_mode:
            interface = self.hardware_interface_selector.currentData() or self.hardware_interface_selector.currentText()
            channel = self.channel_input.text().strip()
            bitrate = self.bitrate_spin.value()

            if not interface or not channel:
                QMessageBox.warning(
                    self,
                    "CAN Configuration",
                    "Select a hardware backend and enter a channel."
                )
                return

            try:
                options_text = self.backend_options_input.text().strip()
                backend_options = (
                    json.loads(options_text)
                    if options_text else {}
                )

                if not isinstance(backend_options, dict):
                    raise ValueError(
                        "Backend options must be a JSON object."
                    )

                reserved = {"interface", "channel", "bitrate"}
                conflicts = reserved.intersection(backend_options)

                if conflicts:
                    raise ValueError(
                        "Do not put interface, channel or bitrate "
                        "in backend options. Use their dedicated fields."
                    )

                success = self.can_manager.connect_hardware(
                    interface=interface,
                    channel=channel,
                    bitrate=bitrate,
                    **backend_options
                )
            except Exception as error:
                QMessageBox.critical(
                    self,
                    "CAN Connection Error",
                    str(error)
                )
                return
        else:
            channel = "can_test"
            success = self.can_manager.connect_virtual(
                channel=channel
            )

        if not success:
            QMessageBox.critical(
                self,
                "CAN Connection Error",
                "Could not connect to the selected CAN bus."
            )
            return

        try:
            self.can_monitor.start_receiver(
                self.can_manager.bus,
                logger=self.can_manager.data_logger
            )

            receiver = self.can_monitor.can_receiver

            if receiver is None:
                raise RuntimeError(
                    "CAN Receiver did not start correctly."
                )

            self.can_manager.set_receiver(receiver)

            # ECU Simulator Adapter este pornit exclusiv în Virtual CAN.
            if not real_mode:
                self.ecu_adapter = ECUCANAdapter(
                    simulator=self.ecu_simulator,
                    channel=channel
                )

                self.ecu_adapter.start()

                if (
                    self.ecu_adapter._thread is None
                    or not self.ecu_adapter._thread.is_alive()
                ):
                    raise RuntimeError(
                        "ECU CAN Adapter did not start correctly."
                    )

        except Exception as error:
            cleanup_errors = []

            if self.ecu_adapter is not None:
                try:
                    self.ecu_adapter.stop()
                    self.ecu_adapter = None
                except Exception as stop_error:
                    cleanup_errors.append(
                        f"ECU Adapter: {stop_error}"
                    )

            receiver = self.can_monitor.can_receiver

            if receiver is not None and receiver.isRunning():
                try:
                    if not receiver.stop():
                        cleanup_errors.append(
                            "CAN Receiver could not be stopped."
                        )
                except Exception as stop_error:
                    cleanup_errors.append(
                        f"CAN Receiver: {stop_error}"
                    )

            if not cleanup_errors:
                self.can_manager.set_receiver(None)
                self.can_manager.disconnect()
                self.can_monitor.set_connection_available(False)

            message = str(error)

            if cleanup_errors:
                message += (
                    "\n\nCleanup errors:\n"
                    + "\n".join(cleanup_errors)
                    + "\n\nConnection resources were retained "
                    "to avoid closing an active bus."
                )

            QMessageBox.critical(
                self,
                "CAN Connection Error",
                message
            )
            return

        self.update_connection_ui(True)

    # --------------------------------------------------
    # CONNECTION HEALTH MONITOR
    # --------------------------------------------------

    def check_connection_health(self):
        if (
            self._disconnecting
            or self._closing
            or not self.can_manager.connected
        ):
            return

        receiver = self.can_monitor.can_receiver

        if receiver is None or not receiver.isRunning():
            if not self.can_monitor.receiver_manually_stopped:
                self.handle_connection_failure(
                    "CAN Receiver stopped unexpectedly."
                )
                return

        # Real CAN nu necesită ECU Simulator Adapter.
        if self.can_manager.interface != "virtual":
            return

        if self.ecu_adapter is None:
            self.handle_connection_failure(
                "ECU CAN Adapter is not available."
            )
            return

        if self.ecu_adapter.error is not None:
            self.handle_connection_failure(
                f"ECU CAN Adapter error:\n"
                f"{self.ecu_adapter.error}"
            )
            return

        thread = self.ecu_adapter._thread

        if thread is None or not thread.is_alive():
            self.handle_connection_failure(
                "ECU CAN Adapter stopped unexpectedly."
            )

    def handle_connection_failure(self, message):
        if self._disconnecting or self._closing:
            return

        self.connection_timer.stop()

        QMessageBox.warning(
            self,
            "Connection Failure",
            message + "\n\nThe application will attempt "
            "to disconnect safely."
        )

        self.disconnect_can()

        if self.can_manager.connected:
            self.connection_timer.start()

    # --------------------------------------------------
    # CAN DISCONNECTION
    # --------------------------------------------------

    def disconnect_can(self):
        if self._disconnecting:
            return

        self._disconnecting = True

        try:
            if self.ecu_adapter is not None:
                try:
                    self.ecu_adapter.stop()
                except Exception as error:
                    QMessageBox.warning(
                        self,
                        "ECU Simulator",
                        f"Could not stop ECU adapter:\n{error}"
                    )
                    return

                self.ecu_adapter = None

            receiver = self.can_monitor.can_receiver

            if receiver is not None and receiver.isRunning():
                try:
                    if not receiver.stop():
                        QMessageBox.warning(
                            self,
                            "CAN Receiver",
                            "Receiver could not be stopped safely."
                        )
                        return
                except Exception as error:
                    QMessageBox.warning(
                        self,
                        "CAN Receiver",
                        f"Could not stop CAN receiver:\n{error}"
                    )
                    return

            self.can_manager.set_receiver(None)
            self.can_manager.disconnect()

            self.update_connection_ui(False)

        finally:
            self._disconnecting = False

    # --------------------------------------------------
    # DASHBOARD
    # --------------------------------------------------

    def create_dashboard_activity_chart(self):
        self.dashboard_rx_series = QLineSeries()
        self.dashboard_rx_series.setName("RX")
        self.dashboard_rx_series.setPen(
            QPen(QColor("#3B82F6"), 3)
        )

        self.dashboard_tx_series = QLineSeries()
        self.dashboard_tx_series.setName("TX")
        self.dashboard_peak_series = QScatterSeries()
        self.dashboard_peak_series.setName("Traffic peaks")
        self.dashboard_peak_series.setMarkerSize(11)
        self.dashboard_peak_series.setColor(QColor("#F59E0B"))
        self.dashboard_peak_series.setBorderColor(QColor("#FFFFFF"))
        self.dashboard_tx_series.setPen(
            QPen(QColor("#22C55E"), 3)
        )

        self.dashboard_chart = QChart()
        self.dashboard_chart.setAnimationOptions(
            QChart.AnimationOption.SeriesAnimations
        )
        self.dashboard_chart.setAnimationDuration(180)
        self.dashboard_chart.addSeries(self.dashboard_rx_series)
        self.dashboard_chart.addSeries(self.dashboard_tx_series)
        self.dashboard_chart.addSeries(self.dashboard_peak_series)
        self.dashboard_chart.legend().setVisible(True)
        self.dashboard_chart.legend().setAlignment(
            Qt.AlignmentFlag.AlignBottom
        )

        self.dashboard_x_axis = QValueAxis()
        self.dashboard_x_axis.setRange(0, 59)
        self.dashboard_x_axis.setTickCount(7)
        self.dashboard_x_axis.setLabelFormat("%d")
        self.dashboard_x_axis.setTitleText("Last 60 seconds")

        self.dashboard_y_axis = QValueAxis()
        self.dashboard_y_axis.setRange(0, 5)
        self.dashboard_y_axis.setTickCount(6)
        self.dashboard_y_axis.setLabelFormat("%d")
        self.dashboard_y_axis.setTitleText("Frames / second")

        self.dashboard_chart.addAxis(
            self.dashboard_x_axis,
            Qt.AlignmentFlag.AlignBottom
        )
        self.dashboard_chart.addAxis(
            self.dashboard_y_axis,
            Qt.AlignmentFlag.AlignLeft
        )

        self.dashboard_rx_series.attachAxis(self.dashboard_x_axis)
        self.dashboard_rx_series.attachAxis(self.dashboard_y_axis)
        self.dashboard_tx_series.attachAxis(self.dashboard_x_axis)
        self.dashboard_tx_series.attachAxis(self.dashboard_y_axis)
        self.dashboard_peak_series.attachAxis(self.dashboard_x_axis)
        self.dashboard_peak_series.attachAxis(self.dashboard_y_axis)
        self.dashboard_peak_series.clicked.connect(
            self.select_dashboard_peak_frames
        )

        view = DashboardInteractiveChartView(self.dashboard_chart)
        view.setRubberBand(QChartView.RubberBand.RectangleRubberBand)
        view.setRenderHint(QPainter.RenderHint.Antialiasing)
        view.rx_series = self.dashboard_rx_series
        view.x_axis = self.dashboard_x_axis
        view.sample_provider = lambda: (
            self.dashboard_rx_samples,
            self.dashboard_tx_samples
        )
        view.crosshair = QGraphicsLineItem(self.dashboard_chart)
        view.crosshair.setPen(QPen(QColor("#9CA3AF"), 1, Qt.PenStyle.DashLine))
        view.crosshair.setZValue(1000)
        view.crosshair.hide()
        view.setMinimumHeight(310)

        self.update_dashboard_chart_theme()
        return view

    def reset_dashboard_zoom(self):
        self.dashboard_x_axis.setRange(0, 59)
        self.save_dashboard_preferences()

    def save_dashboard_preferences(self):
        if not hasattr(self, "dashboard_chart_view"):
            return
        self.settings.setValue(
            "dashboard/chart_visible",
            not self.dashboard_chart_view.isHidden()
        )
        self.settings.setValue(
            "dashboard/chart_x_min", self.dashboard_x_axis.min()
        )
        self.settings.setValue(
            "dashboard/chart_x_max", self.dashboard_x_axis.max()
        )
        for name, widget in (
            ("a_from", self.dashboard_a_from),
            ("a_to", self.dashboard_a_to),
            ("b_from", self.dashboard_b_from),
            ("b_to", self.dashboard_b_to),
        ):
            self.settings.setValue(
                f"dashboard/{name}", widget.value()
            )
        self.settings.sync()

    def restore_dashboard_preferences(self):
        visible = self.settings.value(
            "dashboard/chart_visible", True, type=bool
        )
        self.dashboard_chart_view.setVisible(visible)
        self.dashboard_chart_toggle_button.setText(
            "Hide chart" if visible else "Show chart"
        )
        for name, widget, default in (
            ("a_from", self.dashboard_a_from, 30),
            ("a_to", self.dashboard_a_to, 20),
            ("b_from", self.dashboard_b_from, 10),
            ("b_to", self.dashboard_b_to, 0),
        ):
            widget.setValue(
                int(self.settings.value(f"dashboard/{name}", default))
            )
            widget.valueChanged.connect(
                self.save_dashboard_preferences
            )
        x_min = float(self.settings.value(
            "dashboard/chart_x_min", 0.0
        ))
        x_max = float(self.settings.value(
            "dashboard/chart_x_max", 59.0
        ))
        if x_max > x_min:
            self.dashboard_x_axis.setRange(x_min, x_max)
        self.dashboard_x_axis.rangeChanged.connect(
            self.save_dashboard_preferences
        )

    def toggle_dashboard_chart(self):
        chart_hidden = self.dashboard_chart_view.isHidden()
        self.dashboard_chart_view.setVisible(chart_hidden)
        self.dashboard_help_label.setVisible(chart_hidden)
        self.dashboard_chart_toggle_button.setText(
            "Hide chart" if chart_hidden else "Show chart"
        )
        self.save_dashboard_preferences()

    def update_dashboard_chart_theme(self):
        if not hasattr(self, "dashboard_chart"):
            return

        colors = self.theme_colors
        dark_mode = QColor(colors["panel"]).lightness() < 128

        text_color = "#FFFFFF" if dark_mode else colors["muted"]

        self.dashboard_chart.setBackgroundBrush(
            QBrush(QColor(colors["header"]))
        )
        self.dashboard_chart.setPlotAreaBackgroundBrush(
            QBrush(QColor(colors["panel"]))
        )
        self.dashboard_chart.setPlotAreaBackgroundVisible(True)

        self.dashboard_chart.legend().setLabelColor(
            QColor(text_color)
        )

        for axis in (
            self.dashboard_x_axis,
            self.dashboard_y_axis
        ):
            axis.setLabelsColor(QColor(text_color))
            axis.setTitleBrush(QBrush(QColor(text_color)))
            axis.setLinePenColor(QColor(colors["secondary"]))
            grid_pen = QPen(QColor(colors["secondary"]))
            grid_pen.setStyle(Qt.PenStyle.DotLine)
            grid_pen.setWidthF(1.0)
            grid_color = grid_pen.color()
            grid_color.setAlpha(110)
            grid_pen.setColor(grid_color)
            axis.setGridLinePen(grid_pen)

        # Restore original RX/TX series colors
        self.dashboard_rx_series.setPen(
            QPen(QColor("#3B82F6"), 3)
        )
        self.dashboard_tx_series.setPen(
            QPen(QColor("#22C55E"), 3)
        )

        if hasattr(self, "dashboard_rx_rate_label"):
            self.dashboard_rx_rate_label.setStyleSheet(
                "color: #3B82F6; font-size: 15px; font-weight: 700;"
            )
            self.dashboard_tx_rate_label.setStyleSheet(
                "color: #22C55E; font-size: 15px; font-weight: 700;"
            )

    def update_dashboard_activity(self):
        self.dashboard_paused_frames_label.setText(
            f"Paused: {self.can_monitor.paused_count}"
        )
        self.refresh_dashboard_can_health()
        rx_current = self.can_monitor.received_count
        tx_current = self.transmitted_count

        rx_delta = max(0, rx_current - self._dashboard_rx_last)
        tx_delta = max(0, tx_current - self._dashboard_tx_last)

        rx_bits_current = self.can_monitor.bus_load_rx_bits
        tx_bits_current = self.dashboard_tx_bits

        rx_bits_delta = max(
            0, rx_bits_current - self._dashboard_rx_bits_last
        )
        tx_bits_delta = max(
            0, tx_bits_current - self._dashboard_tx_bits_last
        )

        self._dashboard_rx_bits_last = rx_bits_current
        self._dashboard_tx_bits_last = tx_bits_current

        self._dashboard_rx_last = rx_current
        self._dashboard_tx_last = tx_current

        from datetime import datetime

        if rx_delta > 0 or tx_delta > 0:
            self.dashboard_last_activity = datetime.now()

        if self.dashboard_last_activity is None:
            activity_text = "Last activity: No CAN traffic yet"
        else:
            elapsed = max(
                0,
                int((datetime.now() - self.dashboard_last_activity).total_seconds())
            )

            if elapsed < 2:
                ago = "Just now"
            elif elapsed < 60:
                ago = f"{elapsed} seconds ago"
            elif elapsed < 120:
                ago = "1 minute ago"
            else:
                minutes = elapsed // 60
                ago = f"{minutes} minutes ago"

            activity_text = f"Last activity: {ago}."

        self.dashboard_last_activity_label.setText(activity_text)

        sample_end = time.time()
        sample_start = self._dashboard_last_sample_time
        self._dashboard_last_sample_time = sample_end
        self.dashboard_rx_samples.append(rx_delta)
        self.dashboard_tx_samples.append(tx_delta)
        self.dashboard_sample_windows.append((sample_start, sample_end))

        self.dashboard_rx_samples = self.dashboard_rx_samples[-60:]
        self.dashboard_tx_samples = self.dashboard_tx_samples[-60:]
        self.dashboard_sample_windows = self.dashboard_sample_windows[-60:]

        self.dashboard_rx_series.clear()
        self.dashboard_tx_series.clear()

        for index, value in enumerate(self.dashboard_rx_samples):
            self.dashboard_rx_series.append(index, value)

        for index, value in enumerate(self.dashboard_tx_samples):
            self.dashboard_tx_series.append(index, value)

        self.dashboard_peak_series.clear()
        activity_samples = [
            max(rx, tx)
            for rx, tx in zip(
                self.dashboard_rx_samples,
                self.dashboard_tx_samples
            )
        ]
        activity_threshold = max(
            3, max(activity_samples, default=0) * 0.6
        )
        for index in range(1, len(activity_samples) - 1):
            value = activity_samples[index]
            if (
                value >= activity_threshold
                and value > activity_samples[index - 1]
                and value >= activity_samples[index + 1]
            ):
                self.dashboard_peak_series.append(index, value)

        peak = max(
            self.dashboard_rx_samples + self.dashboard_tx_samples,
            default=0
        )
        self.dashboard_y_axis.setRange(
            0, max(5, ((peak + 5) // 5) * 5)
        )

        self.dashboard_rx_rate_label.setText(
            f"RX   {rx_delta} frames/s   |   {rx_current} total"
        )
        self.dashboard_tx_rate_label.setText(
            f"TX   {tx_delta} frames/s   |   {tx_current} total"
        )

        interface = getattr(self.can_manager, "interface", None)
        bitrate = getattr(self.can_manager, "bitrate", None)
        can_fd_enabled = getattr(
            self.can_manager, "can_fd_enabled", False
        )

        if can_fd_enabled:
            self.dashboard_bus_load_label.setText(
                "ESTIMATED BUS LOAD  N/A  ·  CAN FD"
            )
        else:
            if interface == "virtual":
                bitrate = 500000
                mode_label = "SIM"
            else:
                mode_label = "EST."

            if not bitrate or bitrate <= 0:
                self.dashboard_bus_load_label.setText(
                    "ESTIMATED BUS LOAD  N/A  ·  BITRATE UNKNOWN"
                )
            else:
                estimated_bits = rx_bits_delta + tx_bits_delta
                load_percent = estimated_bits / float(bitrate) * 100
                bitrate_label = f"{bitrate / 1000:g} kbps"
                self.dashboard_bus_load_label.setText(
                    f"ESTIMATED BUS LOAD  {load_percent:.3f}%  ·  "
                    f"{bitrate_label}  ·  {mode_label}"
                )

        traffic_active = (rx_delta + tx_delta) > 0
        connected = bool(
            getattr(self.can_manager, "connected", False)
        )
        receiver = getattr(self.can_monitor, "can_receiver", None)
        receiver_running = (
            receiver is not None and receiver.isRunning()
        )

        if not connected:
            status = "DISCONNECTED"
            color = "#EF4444"
            background = "rgba(239, 68, 68, 20)"
            border = "rgba(239, 68, 68, 90)"
        elif not receiver_running:
            status = "RECEIVER STOPPED"
            color = "#F59E0B"
            background = "rgba(245, 158, 11, 20)"
            border = "rgba(245, 158, 11, 90)"
        elif self.can_monitor.is_paused:
            status = "MONITOR PAUSED"
            color = "#F59E0B"
            background = "rgba(245, 158, 11, 20)"
            border = "rgba(245, 158, 11, 90)"
        elif traffic_active:
            status = "TRAFFIC ACTIVE"
            color = "#22C55E"
            background = "rgba(34, 197, 94, 20)"
            border = "rgba(34, 197, 94, 90)"
        else:
            status = "NO TRAFFIC"
            color = "#9CA3AF"
            background = "rgba(156, 163, 175, 20)"
            border = "rgba(156, 163, 175, 90)"

        self.dashboard_traffic_status.setText(f"● {status}")
        self.dashboard_traffic_status.setStyleSheet(f"""
            QLabel {{
                color: {color};
                background-color: {background};
                border: 1px solid {border};
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
                font-weight: 700;
            }}
        """)

    def refresh_dashboard_can_health(self):
        connected = bool(getattr(self.can_manager, "connected", False))
        receiver = getattr(self.can_monitor, "can_receiver", None)
        receiver_running = (
            receiver is not None
            and receiver.isRunning()
        )

        if not connected:
            status = "DISCONNECTED"
            color = "#EF4444"
            background = "rgba(239, 68, 68, 20)"
            border = "rgba(239, 68, 68, 90)"
        elif receiver_running:
            status = "CONNECTED"
            color = "#22C55E"
            background = "rgba(34, 197, 94, 20)"
            border = "rgba(34, 197, 94, 90)"
        else:
            status = "RECEIVER STOPPED"
            color = "#F59E0B"
            background = "rgba(245, 158, 11, 20)"
            border = "rgba(245, 158, 11, 90)"

        self.dashboard_can_health_label.setText(
            f"CAN LINK: {status}"
        )
        self.dashboard_can_health_label.setStyleSheet(f"""
            QLabel {{
                color: {color};
                background-color: {background};
                border: 1px solid {border};
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
                font-weight: 700;
            }}
        """)

    def compare_dashboard_intervals(self):
        intervals = (
            (self.dashboard_a_from.value(), self.dashboard_a_to.value()),
            (self.dashboard_b_from.value(), self.dashboard_b_to.value()),
        )

        totals = []
        sample_count = len(self.dashboard_rx_samples)

        for older, newer in intervals:
            if older <= newer:
                self.dashboard_comparison_result.setText(
                    "Invalid interval: the start must be older than the end."
                )
                return

            start_index = max(0, sample_count - 1 - older)
            end_index = min(sample_count, sample_count - newer)

            rx_total = sum(self.dashboard_rx_samples[start_index:end_index])
            tx_total = sum(self.dashboard_tx_samples[start_index:end_index])
            totals.append((rx_total, tx_total))

        a_rx, a_tx = totals[0]
        b_rx, b_tx = totals[1]

        def difference(first, second):
            if first == 0:
                return "N/A" if second == 0 else "+∞"
            change = (second - first) / first * 100
            return f"{change:+.1f}%"

        self.dashboard_comparison_result.setText(
            f"Interval A — RX: {a_rx} | TX: {a_tx}    "
            f"Interval B — RX: {b_rx} | TX: {b_tx}\n"
            f"Change B vs A — RX: {difference(a_rx, b_rx)} | "
            f"TX: {difference(a_tx, b_tx)}"
        )

    def add_dashboard_traffic(self, message, direction):
        from PySide6.QtWidgets import QTableWidgetItem

        table = self.traffic_table
        if table.rowCount() >= 1000:
            table.removeRow(0)

        row = table.rowCount()
        table.insertRow(row)

        can_id = (
            f"0x{message.arbitration_id:08X}"
            if message.is_extended_id
            else f"0x{message.arbitration_id:03X}"
        )

        values = [
            f"{message.timestamp:.3f}",
            can_id,
            str(message.dlc),
            message.data.hex(" ").upper(),
            direction,
        ]

        received_at = time.time()
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column == 0:
                item.setData(Qt.ItemDataRole.UserRole, received_at)

            if column in (0, 1, 3):
                item.setFont(QFont("Menlo", 10))

            if column in (1, 2, 4):
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            if column == 4:
                if direction == "RX":
                    item.setForeground(QBrush(QColor("#3B82F6")))
                    item.setBackground(QBrush(QColor(59, 130, 246, 24)))
                else:
                    item.setForeground(QBrush(QColor("#22C55E")))
                    item.setBackground(QBrush(QColor(34, 197, 94, 24)))

                item.setFont(QFont("Arial", 10, QFont.Weight.Bold))

            table.setItem(row, column, item)

        table.scrollToBottom()

    def select_dashboard_peak_frames(self, point):
        index = int(round(point.x()))
        if not 0 <= index < len(self.dashboard_sample_windows):
            return

        window = self.dashboard_sample_windows[index]
        if window is None:
            return

        start_time, end_time = window
        table = self.traffic_table
        table.clearSelection()
        table.setSelectionMode(
            QTableWidget.SelectionMode.MultiSelection
        )
        selected_rows = []
        for row in range(table.rowCount()):
            item = table.item(row, 0)
            if item is None:
                continue
            received_at = item.data(Qt.ItemDataRole.UserRole)
            if received_at is not None and start_time <= received_at <= end_time:
                table.selectRow(row)
                selected_rows.append(row)

        if selected_rows:
            table.scrollToItem(table.item(selected_rows[0], 0))
            self.dashboard_last_activity_label.setText(
                f"Peak selected: {len(selected_rows)} CAN frames"
            )
        else:
            self.dashboard_last_activity_label.setText(
                "Peak selected: no frames retained in the traffic table"
            )

    def animate_dashboard_value(self, label):
        if not hasattr(self, "_dashboard_value_animations"):
            self._dashboard_value_animations = {}
        effect = label.graphicsEffect()
        if not isinstance(effect, QGraphicsOpacityEffect):
            effect = QGraphicsOpacityEffect(label)
            label.setGraphicsEffect(effect)
        animation = self._dashboard_value_animations.get(label)
        if animation is None:
            animation = QPropertyAnimation(
                effect, b"opacity", self
            )
            self._dashboard_value_animations[label] = animation
        animation.stop()
        animation.setDuration(180)
        animation.setStartValue(0.72)
        animation.setEndValue(1.0)
        effect.setOpacity(0.72)
        animation.start()

    def update_dashboard_can_counters(self, received, displayed):
        self.animate_dashboard_value(self.frames_card.value_label)
        self.frames_card.value_label.setText(str(received))
        self.frames_displayed_label.setText(
            f"Displayed: {displayed}"
        )

    def update_dashboard_transmitted(self, message):
        self.transmitted_count += 1

        # Estimare brută a dimensiunii cadrului TX.
        frame_overhead_bits = 67 if message.is_extended_id else 47
        self.dashboard_tx_bits += frame_overhead_bits + (message.dlc * 8)

        self.animate_dashboard_value(
            self.transmitted_card.value_label
        )
        self.transmitted_card.value_label.setText(
            str(self.transmitted_count)
        )
        self.add_dashboard_traffic(message, "TX")

    def update_dashboard_errors(self, message):
        """Numără erorile raportate de aplicație și comunicație."""
        self.errors_count += 1
        self.refresh_dashboard_error_breakdown()

    def update_dashboard_can_error_frames(self, count):
        """Actualizează numărul cadrelor CAN Error Frame recepționate live."""
        self.can_error_frames_count = int(count)
        self.refresh_dashboard_error_breakdown()

    def refresh_dashboard_error_breakdown(self):
        if not hasattr(self, "errors_total_value"):
            return

        app_comm = int(self.errors_count)
        can_errors = int(self.can_error_frames_count)

        for label in (
            self.errors_app_comm_value,
            self.errors_can_frames_value,
            self.errors_total_value,
        ):
            self.animate_dashboard_value(label)
        self.errors_app_comm_value.setText(str(app_comm))
        self.errors_can_frames_value.setText(str(can_errors))

        total_errors = app_comm + can_errors
        self.errors_total_value.setText(str(total_errors))

        severity_color = (
            "#22C55E" if total_errors == 0 else "#EF4444"
        )
        self.errors_total_value.setStyleSheet(
            f"color: {severity_color}; "
            "font-size: 29px; font-weight: 700; padding: 0;"
        )
        self.errors_total_value.setToolTip(
            "No errors reported."
            if total_errors == 0
            else (
                f"{total_errors} total errors: "
                f"{app_comm} application/communication, "
                f"{can_errors} CAN error frames."
            )
        )

    def create_dashboard(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        page = QWidget()
        page.setObjectName("dashboardPage")

        self.dashboard_page = page
        self.update_dashboard_theme()

        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(16)  # dashboard_spacing_v7

        # Dashboard heading
        heading_layout = QVBoxLayout()
        heading_layout.setContentsMargins(0, 0, 0, 0)
        heading_layout.setSpacing(2)

        heading = QLabel("Dashboard")
        heading.setAlignment(
            Qt.AlignmentFlag.AlignLeft
            | Qt.AlignmentFlag.AlignVCenter
        )
        heading.setObjectName("dashboardTitle")
        heading.setContentsMargins(0, 0, 0, 0)
        heading.setIndent(0)
        heading.setStyleSheet(
            "font-size: 23px; font-weight: 700; padding: 2px 0;"
        )

        subtitle = QLabel("Real-time CAN bus monitoring and system overview")
        subtitle.setAlignment(
            Qt.AlignmentFlag.AlignLeft
            | Qt.AlignmentFlag.AlignVCenter
        )
        subtitle.setObjectName("dashboardSubtitle")
        subtitle.setContentsMargins(0, 0, 0, 0)
        subtitle.setIndent(0)
        subtitle.setStyleSheet("font-size: 11px;")

        heading_layout.addWidget(heading)
        heading_layout.addWidget(subtitle)
        layout.addLayout(heading_layout)

        # Three equal dashboard statistic cards.
        summary_layout = QHBoxLayout()
        summary_layout.setSpacing(16)

        self.frames_card = self.create_stat_card(
            "Received Frames", "0", "receive"
        )

        # Keep the main counter visible and place details to its right.
        frames_value = self.frames_card.value_label
        frames_layout = self.frames_card.text_layout

        frames_row = QWidget()
        frames_row.setStyleSheet(
            "background: transparent; border: none;"
        )
        frames_row_layout = QHBoxLayout(frames_row)
        frames_row_layout.setContentsMargins(0, 0, 0, 0)
        frames_row_layout.setSpacing(10)

        frames_layout.removeWidget(frames_value)
        frames_value.setParent(frames_row)
        frames_value.setMinimumWidth(0)
        frames_row_layout.addWidget(frames_value)

        frames_details = QVBoxLayout()
        frames_details.setContentsMargins(0, 0, 0, 0)
        frames_details.setSpacing(3)

        detail_style = (
            "font-size: 10px; font-weight: 700; "
            "background: transparent; border: none;"
        )
        self.frames_displayed_label = QLabel("Displayed: 0")
        self.dashboard_paused_frames_label = QLabel("Paused: 0")

        for detail in (
            self.frames_displayed_label,
            self.dashboard_paused_frames_label,
        ):
            detail.setStyleSheet(detail_style)
            frames_details.addWidget(detail)

        frames_row_layout.addLayout(frames_details)
        frames_row_layout.addStretch(1)
        frames_layout.addWidget(frames_row)
        self.transmitted_card = self.create_stat_card(
            "Transmitted Frames", "0", "transmit"
        )
        self.errors_card = self.create_stat_card(
            "Errors", "0", "error"
        )

        self.errors_total_value = self.errors_card.value_label

        # Place the two error categories to the right of the main total.
        def find_value_layout(layout, widget):
            for index in range(layout.count()):
                item = layout.itemAt(index)
                if item.widget() is widget:
                    return layout
                child = item.layout()
                if child is not None:
                    found = find_value_layout(child, widget)
                    if found is not None:
                        return found
            return None

        value_layout = find_value_layout(
            self.errors_card.layout(),
            self.errors_total_value
        )
        if value_layout is None:
            raise RuntimeError(
                "Nu am putut identifica layout-ul valorii Errors."
            )

        details_container = QWidget()
        details_container.setStyleSheet(
            "background: transparent; border: none;"
        )
        details_layout = QVBoxLayout(details_container)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.setSpacing(3)

        value_row = QWidget()
        value_row.setStyleSheet(
            "background: transparent; border: none;"
        )
        value_row_layout = QHBoxLayout(value_row)
        value_row_layout.setContentsMargins(0, 0, 0, 0)
        value_row_layout.setSpacing(10)

        value_layout.replaceWidget(
            self.errors_total_value, value_row
        )
        self.errors_total_value.setParent(value_row)
        value_row_layout.addWidget(self.errors_total_value)
        value_row_layout.addStretch(1)

        def add_error_detail(label, color):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(5)

            name = QLabel(label)
            name.setStyleSheet(
                f"color: {color}; font-size: 10px; "
                "font-weight: 600; background: transparent; border: none;"
            )

            value = QLabel("0")
            value.setStyleSheet(
                f"color: {color}; font-size: 10px; "
                "font-weight: 700; background: transparent; border: none;"
            )

            row.addWidget(name)
            row.addStretch(1)
            row.addWidget(value)
            details_layout.addLayout(row)
            return value

        self.errors_app_comm_value = add_error_detail(
            "APP / COMM", "#FBBF24"
        )
        self.errors_can_frames_value = add_error_detail(
            "CAN Error Frames", "#F87171"
        )

        value_row_layout.addWidget(details_container)
        value_layout.addWidget(value_row)

        for card in (
            self.frames_card,
            self.transmitted_card,
            self.errors_card
        ):
            card.setFixedHeight(112)

        summary_layout.addWidget(self.frames_card, 1)
        summary_layout.addWidget(self.transmitted_card, 1)
        summary_layout.addWidget(self.errors_card, 1)
        layout.addLayout(summary_layout)

        # UDS Diagnostic Monitor section
        uds_panel = QFrame()
        uds_panel.setObjectName("dashboardSection")
        uds_layout = QVBoxLayout(uds_panel)
        uds_layout.setContentsMargins(16, 14, 16, 14)
        uds_layout.setSpacing(12)

        uds_layout.addWidget(
            self.create_dashboard_section_heading(
                "UDS Diagnostics", "diagnostics"
            )
        )

        content_layout = QHBoxLayout()
        content_layout.setSpacing(16)
        content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        # Left column: last UDS transaction
        left_column = QVBoxLayout()
        left_column.setSpacing(12)

        left_column.addWidget(
            self.create_dashboard_section_heading(
                "Last Transaction", "monitor"
            )
        )

        uds_fields = [
            ("Last Request", "dashboard_uds_request_label"),
            ("Last Response", "dashboard_uds_response_label"),
            ("Response Type", "dashboard_uds_type_label"),
            ("NRC", "dashboard_uds_nrc_label"),
            ("Response Time", "dashboard_uds_time_label"),
        ]

        for field_name, attribute_name in uds_fields:
            field_layout = QHBoxLayout()
            field_layout.setSpacing(12)

            field_title = QLabel(field_name)
            field_title.setMinimumWidth(120)
            field_title.setStyleSheet(
                "font-weight: 600; color: #9CA3AF;"
            )

            field_value = QLabel("No UDS transactions yet")
            field_value.setWordWrap(True)
            field_value.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )

            setattr(self, attribute_name, field_value)

            field_layout.addWidget(field_title)
            field_layout.addWidget(field_value, 1)
            left_column.addLayout(field_layout)

        left_column.addStretch()

        # Right column: response time chart and statistics
        right_column = QVBoxLayout()
        right_column.setSpacing(12)

        right_column.addWidget(
            self.create_dashboard_section_heading(
                "Response Time History", "dashboard"
            )
        )

        self.dashboard_uds_chart = QChart()
        self.dashboard_uds_series = QLineSeries()
        self.dashboard_uds_chart.addSeries(
            self.dashboard_uds_series
        )
        self.dashboard_uds_points = QScatterSeries()
        self.dashboard_uds_points.setMarkerSize(8.0)
        self.dashboard_uds_points.setColor(QColor("#60A5FA"))
        self.dashboard_uds_points.setBorderColor(QColor("#FFFFFF"))
        self.dashboard_uds_points.hovered.connect(
            self.show_dashboard_uds_point_tooltip
        )
        self.dashboard_uds_chart.addSeries(
            self.dashboard_uds_points
        )
        self.dashboard_uds_chart.legend().setVisible(False)
        self.dashboard_uds_chart.setTitle("")

        self.dashboard_uds_x_axis = QValueAxis()
        self.dashboard_uds_x_axis.setRange(1, 20)
        self.dashboard_uds_x_axis.setTitleText("Transaction")
        self.dashboard_uds_x_axis.setLabelFormat("%.0f")

        self.dashboard_uds_y_axis = QValueAxis()
        self.dashboard_uds_y_axis.setRange(0, 1)
        self.dashboard_uds_y_axis.setTitleText("ms")
        self.dashboard_uds_y_axis.setLabelFormat("%.2f")

        self.dashboard_uds_chart.addAxis(
            self.dashboard_uds_x_axis,
            Qt.AlignmentFlag.AlignBottom
        )
        self.dashboard_uds_chart.addAxis(
            self.dashboard_uds_y_axis,
            Qt.AlignmentFlag.AlignLeft
        )

        self.dashboard_uds_series.attachAxis(
            self.dashboard_uds_x_axis
        )
        self.dashboard_uds_series.attachAxis(
            self.dashboard_uds_y_axis
        )
        self.dashboard_uds_points.attachAxis(
            self.dashboard_uds_x_axis
        )
        self.dashboard_uds_points.attachAxis(
            self.dashboard_uds_y_axis
        )

        self.dashboard_uds_chart_view = QChartView(
            self.dashboard_uds_chart
        )
        self.dashboard_uds_chart_view.setRenderHint(
            QPainter.RenderHint.Antialiasing
        )
        self.dashboard_uds_chart_view.setMinimumHeight(210)
        right_column.addWidget(self.dashboard_uds_chart_view)
        response_metrics_layout = QHBoxLayout()
        self.dashboard_uds_min_label = QLabel("MIN: —")
        self.dashboard_uds_avg_label = QLabel("AVG: —")
        self.dashboard_uds_max_label = QLabel("MAX: —")
        for metric_label in (
            self.dashboard_uds_min_label,
            self.dashboard_uds_avg_label,
            self.dashboard_uds_max_label,
        ):
            metric_label.setStyleSheet(
                "font-weight: 700; padding: 5px 8px;"
            )
            response_metrics_layout.addWidget(metric_label)
        response_metrics_layout.addStretch()
        right_column.addLayout(response_metrics_layout)

        stats_layout = QHBoxLayout()
        self.dashboard_uds_total_label = QLabel("Total: 0")
        self.dashboard_uds_positive_label = QLabel("Positive: 0")
        self.dashboard_uds_negative_label = QLabel("Negative: 0")
        self.dashboard_uds_error_label = QLabel("Errors: 0")

        for stat_label in (
            self.dashboard_uds_total_label,
            self.dashboard_uds_positive_label,
            self.dashboard_uds_negative_label,
            self.dashboard_uds_error_label,
        ):
            stat_label.setStyleSheet(
                "font-weight: 600; padding: 4px;"
            )
            stats_layout.addWidget(stat_label)

        right_column.addLayout(stats_layout)

        self.dashboard_uds_status_label = QLabel(
            "Status: Waiting for UDS transactions"
        )
        self.dashboard_uds_status_label.setObjectName(
            "dashboardUdsStatus"
        )
        self.dashboard_uds_status_label.setToolTip(
            "Latest UDS diagnostic operation result."
        )
        self.set_dashboard_uds_status(
            "Status: Waiting for UDS transactions"
        )
        right_column.addWidget(self.dashboard_uds_status_label)

        content_layout.addLayout(left_column, 5)
        content_layout.addLayout(right_column, 6)

        # Extended UDS Dashboard

        overview_row = QHBoxLayout()
        overview_row.setSpacing(16)

        overview_fields = [
            ("ECU STATUS", "dashboard_uds_ecu_status_label", "Disconnected"),
            ("DIAGNOSTIC SESSION", "dashboard_uds_session_label", "Unknown"),
            ("VIN", "dashboard_uds_vin_label", "Not read"),
            ("DTC SUMMARY", "dashboard_uds_dtc_label", "Not read"),
            ("CAN RX", "dashboard_uds_rx_count_label", "0 frames"),
            ("CAN TX", "dashboard_uds_tx_count_label", "0 frames"),
        ]

        for caption, attribute, initial in overview_fields:
            field = QVBoxLayout()
            heading = QLabel(caption)
            heading.setStyleSheet(
                "font-size: 10px; font-weight: 700; color: #9CA3AF;"
            )
            value = QLabel(initial)
            value.setWordWrap(True)
            value.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            value.setMinimumWidth(0)
            value.setStyleSheet("font-size: 12px; font-weight: 600;")
            setattr(self, attribute, value)
            field.addWidget(heading)
            field.addWidget(value)
            overview_row.addLayout(field, 1)

        uds_layout.addLayout(overview_row)

        uds_layout.addWidget(
            self.create_dashboard_section_heading(
                "Quick UDS Actions", "transmit"
            )
        )

        actions_card = QFrame()
        actions_card.setObjectName("udsCard")
        actions_card_layout = QVBoxLayout(actions_card)
        actions_card_layout.setContentsMargins(12, 12, 12, 12)
        actions_card_layout.setSpacing(8)

        action_roles = {
            "vin": "primary",
            "dtc": "primary",
            "tester": "success",
            "clear": "danger",
        }

        actions_row = QHBoxLayout()
        for caption, action in (
            ("Read VIN", "vin"),
            ("Read DTC", "dtc"),
            ("Tester Present", "tester"),
            ("Clear DTC", "clear"),
        ):
            button = QPushButton(caption)
            button.setProperty("canRole", action_roles[action])
            button.clicked.connect(
                lambda checked=False, selected=action:
                    self.run_dashboard_uds_action(selected)
            )
            setattr(self, f"dashboard_uds_{action}_button", button)
            actions_row.addWidget(button)

        actions_row.addStretch()
        actions_card_layout.addLayout(actions_row)

        clear_confirm_row = QHBoxLayout()
        self.dashboard_uds_clear_prompt = QLabel(
            "Clear all diagnostic trouble codes?"
        )
        self.dashboard_uds_clear_prompt.setWordWrap(True)
        self.dashboard_uds_clear_confirm_button = QPushButton("Confirm")
        self.dashboard_uds_clear_confirm_button.setProperty(
            "canRole", "danger"
        )
        self.dashboard_uds_clear_cancel_button = QPushButton("Cancel")

        self.dashboard_uds_clear_confirm_button.clicked.connect(
            lambda: self.run_dashboard_uds_action("clear_confirm")
        )
        self.dashboard_uds_clear_cancel_button.clicked.connect(
            self.cancel_dashboard_uds_clear
        )

        clear_confirm_row.addWidget(self.dashboard_uds_clear_prompt, 1)
        clear_confirm_row.addWidget(
            self.dashboard_uds_clear_confirm_button
        )
        clear_confirm_row.addWidget(
            self.dashboard_uds_clear_cancel_button
        )
        actions_card_layout.addLayout(clear_confirm_row)

        for widget in (
            self.dashboard_uds_clear_prompt,
            self.dashboard_uds_clear_confirm_button,
            self.dashboard_uds_clear_cancel_button,
        ):
            widget.hide()

        uds_layout.addWidget(actions_card)

        uds_layout.addWidget(
            self.create_dashboard_section_heading(
                "Recent UDS Operations", "logs"
            )
        )

        self.dashboard_uds_history_table = QTableWidget(0, 4)
        self.dashboard_uds_history_table.setObjectName(
            "dashboardUdsHistoryTable"
        )
        self.dashboard_uds_history_table.setHorizontalHeaderLabels([
            "Time", "Operation", "Result", "Response Time"
        ])
        history_header = self.dashboard_uds_history_table.horizontalHeader()
        history_header.setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        history_header.setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        history_header.setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        history_header.setSectionResizeMode(
            3, QHeaderView.ResizeMode.ResizeToContents
        )
        history_header.setMinimumHeight(36)

        self.dashboard_uds_history_table.verticalHeader().setVisible(False)
        self.dashboard_uds_history_table.verticalHeader().setDefaultSectionSize(34)
        self.dashboard_uds_history_table.setAlternatingRowColors(True)
        self.dashboard_uds_history_table.setShowGrid(False)
        self.dashboard_uds_history_table.setWordWrap(False)
        self.dashboard_uds_history_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.dashboard_uds_history_table.setSelectionMode(
            QTableWidget.SelectionMode.SingleSelection
        )
        self.dashboard_uds_history_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.dashboard_uds_history_table.setMinimumHeight(190)
        self.dashboard_uds_history_table.setMaximumHeight(230)
        uds_layout.addWidget(self.dashboard_uds_history_table)

        uds_layout.addLayout(content_layout)

        layout.addWidget(uds_panel)

        # CAN Bus Activity section
        activity_panel = QFrame()
        activity_panel.setObjectName("dashboardSection")
        activity_layout = QVBoxLayout(activity_panel)
        activity_layout.setContentsMargins(16, 14, 16, 14)
        activity_layout.setSpacing(12)

        activity_heading = QHBoxLayout()

        activity_title = QLabel("CAN Bus Activity")
        activity_title.setObjectName("dashboardSectionTitle")

        self.dashboard_traffic_status = QLabel("● DISCONNECTED")
        self.dashboard_traffic_status.setObjectName(
            "dashboardTrafficStatus"
        )
        self.dashboard_traffic_status.setToolTip(
            "CAN activity state. MONITOR PAUSED means CAN reception "
            "continues, but frames are not added to the monitor table."
        )
        self.dashboard_traffic_status.setStyleSheet("""
            QLabel {
                color: #EF4444;
                background-color: rgba(239, 68, 68, 20);
                border: 1px solid rgba(239, 68, 68, 90);
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
                font-weight: 700;
            }
        """)

        activity_heading.addWidget(activity_title)
        activity_heading.addStretch()

        traffic_controls_layout = QVBoxLayout()
        traffic_controls_layout.setContentsMargins(0, 0, 0, 0)
        traffic_controls_layout.setSpacing(4)
        traffic_controls_layout.addWidget(
            self.dashboard_traffic_status,
            alignment=Qt.AlignmentFlag.AlignRight
        )

        self.dashboard_chart_toggle_button = QPushButton("Hide chart")
        self.dashboard_chart_toggle_button.setFixedSize(100, 26)
        self.dashboard_chart_toggle_button.setToolTip(
            "Collapse or expand the CAN Bus Activity chart"
        )
        self.dashboard_chart_toggle_button.setStyleSheet("""
            QPushButton {
                color: white;
                background-color: #0F766E;
                border: 1px solid #115E59;
                border-radius: 6px;
                padding: 3px 8px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #0D9488;
            }
            QPushButton:pressed {
                background-color: #115E59;
            }
        """)
        self.dashboard_chart_toggle_button.clicked.connect(
            self.toggle_dashboard_chart
        )
        traffic_controls_layout.addWidget(
            self.dashboard_chart_toggle_button,
            alignment=Qt.AlignmentFlag.AlignRight
        )
        self.dashboard_reset_zoom_button = QPushButton("Reset view")
        self.dashboard_reset_zoom_button.setFixedSize(100, 26)
        self.dashboard_reset_zoom_button.setStyleSheet("""
                 QPushButton {
                color: white;
                background-color: #2563EB;
                border: 1px solid #1D4ED8;
                border-radius: 6px;
                padding: 3px 8px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #1D4ED8; }
            QPushButton:pressed { background-color: #1E40AF; }    """)
        self.dashboard_reset_zoom_button.clicked.connect(
            self.reset_dashboard_zoom
        )
        traffic_controls_layout.addWidget(
            self.dashboard_reset_zoom_button,
            alignment=Qt.AlignmentFlag.AlignRight
        )
        activity_heading.addLayout(traffic_controls_layout)

        activity_layout.addLayout(activity_heading)

        activity_rates = QHBoxLayout()
        activity_rates.setContentsMargins(0, 0, 0, 0)
        activity_rates.setSpacing(16)

        self.dashboard_rx_rate_label = QLabel("RX   0 frames/s   |   0 total")
        self.dashboard_tx_rate_label = QLabel("TX   0 frames/s   |   0 total")
        self.dashboard_bus_load_label = QLabel("ESTIMATED BUS LOAD  N/A")
        self.dashboard_bus_load_label.setToolTip(
            "Approximate CAN bus utilization based on estimated frame bits "
            "over a one-second interval. This is not a hardware measurement. "
            "CAN FD data-phase timing and bit stuffing are not included."
        )
        self.dashboard_bus_load_label.setStyleSheet("""
            QLabel {
                color: #F0A44B;
                background-color: rgba(240, 164, 75, 20);
                border: 1px solid rgba(240, 164, 75, 90);
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
                font-weight: 700;
            }
        """)

        activity_rates.addWidget(self.dashboard_rx_rate_label)
        activity_rates.addWidget(self.dashboard_tx_rate_label)
        self.dashboard_can_health_label = QLabel("CAN LINK: DISCONNECTED")
        self.dashboard_can_health_label.setToolTip(
            "Shows CAN manager connection and receiver thread state. "
            "Does not indicate physical bus health."
        )
        self.dashboard_can_health_label.setStyleSheet("""
            QLabel {
                color: #EF4444;
                background-color: rgba(239, 68, 68, 20);
                border: 1px solid rgba(239, 68, 68, 90);
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
                font-weight: 700;
            }
        """)
        activity_rates.addWidget(self.dashboard_bus_load_label)
        activity_rates.addWidget(self.dashboard_can_health_label)
        activity_rates.addStretch()

        activity_layout.addLayout(activity_rates)

        comparison_layout = QHBoxLayout()
        comparison_layout.setSpacing(8)

        comparison_layout.addWidget(QLabel("Interval A:"))
        self.dashboard_a_from = QSpinBox()
        self.dashboard_a_from.setRange(1, 59)
        self.dashboard_a_from.setValue(30)
        self.dashboard_a_from.setSuffix(" s ago")
        self.dashboard_a_to = QSpinBox()
        self.dashboard_a_to.setRange(0, 58)
        self.dashboard_a_to.setValue(20)
        self.dashboard_a_to.setSuffix(" s ago")
        comparison_layout.addWidget(self.dashboard_a_from)
        comparison_layout.addWidget(QLabel("to"))
        comparison_layout.addWidget(self.dashboard_a_to)

        comparison_layout.addSpacing(12)
        comparison_layout.addWidget(QLabel("Interval B:"))
        self.dashboard_b_from = QSpinBox()
        self.dashboard_b_from.setRange(1, 59)
        self.dashboard_b_from.setValue(10)
        self.dashboard_b_from.setSuffix(" s ago")
        self.dashboard_b_to = QSpinBox()
        self.dashboard_b_to.setRange(0, 58)
        self.dashboard_b_to.setValue(0)
        self.dashboard_b_to.setSuffix(" s ago")
        comparison_layout.addWidget(self.dashboard_b_from)
        comparison_layout.addWidget(QLabel("to"))
        comparison_layout.addWidget(self.dashboard_b_to)

        self.dashboard_compare_button = QPushButton("Compare")
        self.dashboard_compare_button.clicked.connect(
            self.compare_dashboard_intervals
        )
        comparison_layout.addWidget(self.dashboard_compare_button)
        comparison_layout.addStretch()
        activity_layout.addLayout(comparison_layout)

        self.dashboard_comparison_result = QLabel(
            "Select two intervals and compare RX/TX traffic"
        )
        self.dashboard_comparison_result.setWordWrap(True)
        self.dashboard_comparison_result.setStyleSheet(
            "color: #9CA3AF; font-size: 12px;"
        )
        activity_layout.addWidget(self.dashboard_comparison_result)

        self.dashboard_last_activity = None
        self.dashboard_last_activity_label = QLabel(
            "Last activity: No CAN traffic yet"
        )
        self.dashboard_last_activity_label.setStyleSheet(
            "color: #9CA3AF; font-size: 12px;"
        )
        activity_layout.addWidget(self.dashboard_last_activity_label)

        self.dashboard_chart_view = self.create_dashboard_activity_chart()
        self.dashboard_chart_view.setMinimumHeight(300)
        activity_layout.addWidget(self.dashboard_chart_view)
        self.restore_dashboard_preferences()

        self.dashboard_help_label = QLabel(
            "Rotița apropie, tragerea selectează, dublu-click revine la 60 s; "
            "setările se salvează automat."
        )
        self.dashboard_help_label.setWordWrap(True)
        self.dashboard_help_label.setStyleSheet(
            "color: #9CA3AF; font-size: 11px;"
        )
        activity_layout.addWidget(self.dashboard_help_label)
        self.dashboard_help_label.setVisible(not self.dashboard_chart_view.isHidden())

        layout.addWidget(activity_panel)


        # Recent CAN Traffic section
        traffic_panel = QFrame()
        traffic_panel.setObjectName("dashboardSection")
        traffic_layout = QVBoxLayout(traffic_panel)
        traffic_layout.setContentsMargins(16, 14, 16, 14)
        traffic_layout.setSpacing(12)

        traffic_title = QLabel("Recent CAN Traffic")
        traffic_title.setObjectName("dashboardSectionTitle")
        traffic_layout.addWidget(traffic_title)

        # Live Last RX Frame panel
        last_rx_panel = QFrame()
        last_rx_panel.setObjectName("dashboardSection")
        last_rx_layout = QHBoxLayout(last_rx_panel)
        last_rx_layout.setContentsMargins(10, 8, 10, 8)
        last_rx_layout.setSpacing(18)

        self.last_rx_frame_labels = {}
        for field_name in ("CAN ID", "DLC", "DATA", "TIMESTAMP"):
            field_layout = QVBoxLayout()
            field_layout.setSpacing(4)

            field_title = QLabel(field_name)
            field_title.setStyleSheet(
                "color: #9CA3AF; font-size: 10px; font-weight: 700;"
            )

            field_value = QLabel("—")
            field_value.setWordWrap(True)
            field_value.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            field_value.setStyleSheet(
                "font-family: Menlo, monospace; "
                "font-size: 11px; font-weight: 600;"
            )

            field_layout.addWidget(field_title)
            field_layout.addWidget(field_value)
            last_rx_layout.addLayout(field_layout, 1)
            self.last_rx_frame_labels[field_name] = field_value

        traffic_layout.addWidget(last_rx_panel)

        self.traffic_table = QTableWidget(0, 5)
        self.traffic_table.setHorizontalHeaderLabels([
            "Timestamp", "CAN ID", "DLC", "Data", "Direction"
        ])

        self.traffic_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.traffic_table.verticalHeader().setVisible(False)
        self.traffic_table.setAlternatingRowColors(True)
        self.traffic_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.traffic_table.setSelectionMode(
            QTableWidget.SelectionMode.SingleSelection
        )
        self.traffic_table.setShowGrid(False)
        self.traffic_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.traffic_table.setMinimumHeight(230)
        self.traffic_table.verticalHeader().setDefaultSectionSize(32)
        self.traffic_table.horizontalHeader().setMinimumHeight(34)

        traffic_layout.addWidget(self.traffic_table)
        layout.addWidget(traffic_panel)

        # System and ECU information
        bottom_layout = QHBoxLayout()
        bottom_layout.setSpacing(16)

        system_panel = self.create_info_panel(
            "System Status",
            "Application initialized\n"
            "CAN interface: Not connected\n"
            f"UDS: {self.dashboard_uds_status}",
        )

        self.system_status_label = system_panel.findChild(
            QLabel, "panelContent"
        )

        ecu_panel = self.create_info_panel(
            "Active ECU",
            "Address: 0x7E0\n"
            "Response ID: 0x7E8\n"
            "Status: ECU Offline",
        )

        self.dashboard_ecu_status_label = ecu_panel.findChild(
            QLabel, "panelContent"
        )

        bottom_layout.addWidget(system_panel)
        bottom_layout.addWidget(ecu_panel)
        layout.addLayout(bottom_layout)

        layout.addStretch()
        scroll.setWidget(page)
        return scroll

    # --------------------------------------------------
    def add_dashboard_traffic(self, message, direction):
        from PySide6.QtWidgets import QTableWidgetItem

        table = self.traffic_table
        if table.rowCount() >= 1000:
            table.removeRow(0)

        row = table.rowCount()
        table.insertRow(row)

        can_id = (
            f"0x{message.arbitration_id:08X}"
            if message.is_extended_id
            else f"0x{message.arbitration_id:03X}"
        )

        values = [
            f"{message.timestamp:.3f}",
            can_id,
            str(message.dlc),
            message.data.hex(" ").upper(),
            direction,
        ]

        received_at = time.time()
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column == 0:
                item.setData(Qt.ItemDataRole.UserRole, received_at)

            if column in (0, 1, 3):
                item.setFont(QFont("Menlo", 10))

            if column in (1, 2, 4):
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            if column == 4:
                if direction == "RX":
                    item.setForeground(QBrush(QColor("#3B82F6")))
                    item.setBackground(QBrush(QColor(59, 130, 246, 24)))
                else:
                    item.setForeground(QBrush(QColor("#22C55E")))
                    item.setBackground(QBrush(QColor(34, 197, 94, 24)))

                item.setFont(QFont("Arial", 10, QFont.Weight.Bold))

            table.setItem(row, column, item)

        if direction == "RX":
            from datetime import datetime

            timestamp_text = datetime.fromtimestamp(
                float(message.timestamp)
            ).strftime("%H:%M:%S.%f")[:-3]

            self.last_rx_frame_labels["CAN ID"].setText(can_id)
            self.last_rx_frame_labels["DLC"].setText(str(message.dlc))
            self.last_rx_frame_labels["DATA"].setText(
                message.data.hex(" ").upper() or "(empty)"
            )
            self.last_rx_frame_labels["TIMESTAMP"].setText(
                timestamp_text
            )

        table.scrollToBottom()

    def select_dashboard_peak_frames(self, point):
        index = int(round(point.x()))
        if not 0 <= index < len(self.dashboard_sample_windows):
            return

        window = self.dashboard_sample_windows[index]
        if window is None:
            return

        start_time, end_time = window
        table = self.traffic_table
        table.clearSelection()
        table.setSelectionMode(
            QTableWidget.SelectionMode.MultiSelection
        )
        selected_rows = []
        for row in range(table.rowCount()):
            item = table.item(row, 0)
            if item is None:
                continue
            received_at = item.data(Qt.ItemDataRole.UserRole)
            if received_at is not None and start_time <= received_at <= end_time:
                table.selectRow(row)
                selected_rows.append(row)

        if selected_rows:
            table.scrollToItem(table.item(selected_rows[0], 0))
            self.dashboard_last_activity_label.setText(
                f"Peak selected: {len(selected_rows)} CAN frames"
            )
        else:
            self.dashboard_last_activity_label.setText(
                "Peak selected: no frames retained in the traffic table"
            )

    def animate_dashboard_value(self, label):
        if not hasattr(self, "_dashboard_value_animations"):
            self._dashboard_value_animations = {}
        effect = label.graphicsEffect()
        if not isinstance(effect, QGraphicsOpacityEffect):
            effect = QGraphicsOpacityEffect(label)
            label.setGraphicsEffect(effect)
        animation = self._dashboard_value_animations.get(label)
        if animation is None:
            animation = QPropertyAnimation(
                effect, b"opacity", self
            )
            self._dashboard_value_animations[label] = animation
        animation.stop()
        animation.setDuration(180)
        animation.setStartValue(0.72)
        animation.setEndValue(1.0)
        effect.setOpacity(0.72)
        animation.start()

    def update_dashboard_can_counters(self, received, displayed):
        self.animate_dashboard_value(self.frames_card.value_label)
        self.frames_card.value_label.setText(str(received))
        self.frames_displayed_label.setText(
            f"Displayed: {displayed}"
        )

    def update_dashboard_transmitted(self, message):
        self.transmitted_count += 1

        # Estimare brută a dimensiunii cadrului TX.
        frame_overhead_bits = 67 if message.is_extended_id else 47
        self.dashboard_tx_bits += frame_overhead_bits + (message.dlc * 8)

        self.animate_dashboard_value(
            self.transmitted_card.value_label
        )
        self.transmitted_card.value_label.setText(
            str(self.transmitted_count)
        )
        self.add_dashboard_traffic(message, "TX")

    def update_dashboard_errors(self, message):
        """Numără erorile raportate de aplicație și comunicație."""
        self.errors_count += 1
        self.refresh_dashboard_error_breakdown()

    def update_dashboard_can_error_frames(self, count):
        """Actualizează numărul cadrelor CAN Error Frame recepționate live."""
        self.can_error_frames_count = int(count)
        self.refresh_dashboard_error_breakdown()

    def refresh_dashboard_error_breakdown(self):
        if not hasattr(self, "errors_total_value"):
            return

        app_comm = int(self.errors_count)
        can_errors = int(self.can_error_frames_count)

        for label in (
            self.errors_app_comm_value,
            self.errors_can_frames_value,
            self.errors_total_value,
        ):
            self.animate_dashboard_value(label)
        self.errors_app_comm_value.setText(str(app_comm))
        self.errors_can_frames_value.setText(str(can_errors))

        total_errors = app_comm + can_errors
        self.errors_total_value.setText(str(total_errors))

        severity_color = (
            "#22C55E" if total_errors == 0 else "#EF4444"
        )
        self.errors_total_value.setStyleSheet(
            f"color: {severity_color}; "
            "font-size: 29px; font-weight: 700; padding: 0;"
        )
        self.errors_total_value.setToolTip(
            "No errors reported."
            if total_errors == 0
            else (
                f"{total_errors} total errors: "
                f"{app_comm} application/communication, "
                f"{can_errors} CAN error frames."
            )
        )

    def create_dashboard(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        page = QWidget()
        page.setObjectName("dashboardPage")

        self.dashboard_page = page
        self.update_dashboard_theme()

        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(16)  # dashboard_spacing_v7

        # Dashboard heading
        heading_layout = QVBoxLayout()
        heading_layout.setContentsMargins(0, 0, 0, 0)
        heading_layout.setSpacing(2)

        heading = QLabel("Dashboard")
        heading.setAlignment(
            Qt.AlignmentFlag.AlignLeft
            | Qt.AlignmentFlag.AlignVCenter
        )
        heading.setObjectName("dashboardTitle")
        heading.setContentsMargins(0, 0, 0, 0)
        heading.setIndent(0)
        heading.setStyleSheet(
            "font-size: 23px; font-weight: 700; padding: 2px 0;"
        )

        subtitle = QLabel("Real-time CAN bus monitoring and system overview")
        subtitle.setAlignment(
            Qt.AlignmentFlag.AlignLeft
            | Qt.AlignmentFlag.AlignVCenter
        )
        subtitle.setObjectName("dashboardSubtitle")
        subtitle.setContentsMargins(0, 0, 0, 0)
        subtitle.setIndent(0)
        subtitle.setStyleSheet("font-size: 11px;")

        heading_layout.addWidget(heading)
        heading_layout.addWidget(subtitle)
        layout.addLayout(heading_layout)

        # Three equal dashboard statistic cards.
        summary_layout = QHBoxLayout()
        summary_layout.setSpacing(16)

        self.frames_card = self.create_stat_card(
            "Received Frames", "0", "receive"
        )

        # Keep the main counter visible and place details to its right.
        frames_value = self.frames_card.value_label
        frames_layout = self.frames_card.text_layout

        frames_row = QWidget()
        frames_row.setStyleSheet(
            "background: transparent; border: none;"
        )
        frames_row_layout = QHBoxLayout(frames_row)
        frames_row_layout.setContentsMargins(0, 0, 0, 0)
        frames_row_layout.setSpacing(10)

        frames_layout.removeWidget(frames_value)
        frames_value.setParent(frames_row)
        frames_value.setMinimumWidth(0)
        frames_row_layout.addWidget(frames_value)

        frames_details = QVBoxLayout()
        frames_details.setContentsMargins(0, 0, 0, 0)
        frames_details.setSpacing(3)

        detail_style = (
            "font-size: 10px; font-weight: 700; "
            "background: transparent; border: none;"
        )
        self.frames_displayed_label = QLabel("Displayed: 0")
        self.dashboard_paused_frames_label = QLabel("Paused: 0")

        for detail in (
            self.frames_displayed_label,
            self.dashboard_paused_frames_label,
        ):
            detail.setStyleSheet(detail_style)
            frames_details.addWidget(detail)

        frames_row_layout.addLayout(frames_details)
        frames_row_layout.addStretch(1)
        frames_layout.addWidget(frames_row)
        self.transmitted_card = self.create_stat_card(
            "Transmitted Frames", "0", "transmit"
        )
        self.errors_card = self.create_stat_card(
            "Errors", "0", "error"
        )

        self.errors_total_value = self.errors_card.value_label

        # Place the two error categories to the right of the main total.
        def find_value_layout(layout, widget):
            for index in range(layout.count()):
                item = layout.itemAt(index)
                if item.widget() is widget:
                    return layout
                child = item.layout()
                if child is not None:
                    found = find_value_layout(child, widget)
                    if found is not None:
                        return found
            return None

        value_layout = find_value_layout(
            self.errors_card.layout(),
            self.errors_total_value
        )
        if value_layout is None:
            raise RuntimeError(
                "Nu am putut identifica layout-ul valorii Errors."
            )

        details_container = QWidget()
        details_container.setStyleSheet(
            "background: transparent; border: none;"
        )
        details_layout = QVBoxLayout(details_container)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.setSpacing(3)

        value_row = QWidget()
        value_row.setStyleSheet(
            "background: transparent; border: none;"
        )
        value_row_layout = QHBoxLayout(value_row)
        value_row_layout.setContentsMargins(0, 0, 0, 0)
        value_row_layout.setSpacing(10)

        value_layout.replaceWidget(
            self.errors_total_value, value_row
        )
        self.errors_total_value.setParent(value_row)
        value_row_layout.addWidget(self.errors_total_value)
        value_row_layout.addStretch(1)

        def add_error_detail(label, color):
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(5)

            name = QLabel(label)
            name.setStyleSheet(
                f"color: {color}; font-size: 10px; "
                "font-weight: 600; background: transparent; border: none;"
            )

            value = QLabel("0")
            value.setStyleSheet(
                f"color: {color}; font-size: 10px; "
                "font-weight: 700; background: transparent; border: none;"
            )

            row.addWidget(name)
            row.addStretch(1)
            row.addWidget(value)
            details_layout.addLayout(row)
            return value

        self.errors_app_comm_value = add_error_detail(
            "APP / COMM", "#FBBF24"
        )
        self.errors_can_frames_value = add_error_detail(
            "CAN Error Frames", "#F87171"
        )

        value_row_layout.addWidget(details_container)
        value_layout.addWidget(value_row)

        for card in (
            self.frames_card,
            self.transmitted_card,
            self.errors_card
        ):
            card.setFixedHeight(112)

        summary_layout.addWidget(self.frames_card, 1)
        summary_layout.addWidget(self.transmitted_card, 1)
        summary_layout.addWidget(self.errors_card, 1)
        layout.addLayout(summary_layout)

        # UDS Diagnostic Monitor section
        uds_panel = QFrame()
        uds_panel.setObjectName("dashboardSection")
        uds_layout = QVBoxLayout(uds_panel)
        uds_layout.setContentsMargins(16, 14, 16, 14)
        uds_layout.setSpacing(12)

        uds_layout.addWidget(
            self.create_dashboard_section_heading(
                "UDS Diagnostics", "diagnostics"
            )
        )

        content_layout = QHBoxLayout()
        content_layout.setSpacing(16)
        content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        # Left column: last UDS transaction
        left_column = QVBoxLayout()
        left_column.setSpacing(12)

        left_column.addWidget(
            self.create_dashboard_section_heading(
                "Last Transaction", "monitor"
            )
        )

        uds_fields = [
            ("Last Request", "dashboard_uds_request_label"),
            ("Last Response", "dashboard_uds_response_label"),
            ("Response Type", "dashboard_uds_type_label"),
            ("NRC", "dashboard_uds_nrc_label"),
            ("Response Time", "dashboard_uds_time_label"),
        ]

        for field_name, attribute_name in uds_fields:
            field_layout = QHBoxLayout()
            field_layout.setSpacing(12)

            field_title = QLabel(field_name)
            field_title.setMinimumWidth(120)
            field_title.setStyleSheet(
                "font-weight: 600; color: #9CA3AF;"
            )

            field_value = QLabel("No UDS transactions yet")
            field_value.setWordWrap(True)
            field_value.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )

            setattr(self, attribute_name, field_value)

            field_layout.addWidget(field_title)
            field_layout.addWidget(field_value, 1)
            left_column.addLayout(field_layout)

        left_column.addStretch()

        # Right column: response time chart and statistics
        right_column = QVBoxLayout()
        right_column.setSpacing(12)

        right_column.addWidget(
            self.create_dashboard_section_heading(
                "Response Time History", "dashboard"
            )
        )

        self.dashboard_uds_chart = QChart()
        self.dashboard_uds_series = QLineSeries()
        self.dashboard_uds_chart.addSeries(
            self.dashboard_uds_series
        )
        self.dashboard_uds_points = QScatterSeries()
        self.dashboard_uds_points.setMarkerSize(8.0)
        self.dashboard_uds_points.setColor(QColor("#60A5FA"))
        self.dashboard_uds_points.setBorderColor(QColor("#FFFFFF"))
        self.dashboard_uds_points.hovered.connect(
            self.show_dashboard_uds_point_tooltip
        )
        self.dashboard_uds_chart.addSeries(
            self.dashboard_uds_points
        )
        self.dashboard_uds_chart.legend().setVisible(False)
        self.dashboard_uds_chart.setTitle("")

        self.dashboard_uds_x_axis = QValueAxis()
        self.dashboard_uds_x_axis.setRange(1, 20)
        self.dashboard_uds_x_axis.setTitleText("Transaction")
        self.dashboard_uds_x_axis.setLabelFormat("%.0f")

        self.dashboard_uds_y_axis = QValueAxis()
        self.dashboard_uds_y_axis.setRange(0, 1)
        self.dashboard_uds_y_axis.setTitleText("ms")
        self.dashboard_uds_y_axis.setLabelFormat("%.2f")

        self.dashboard_uds_chart.addAxis(
            self.dashboard_uds_x_axis,
            Qt.AlignmentFlag.AlignBottom
        )
        self.dashboard_uds_chart.addAxis(
            self.dashboard_uds_y_axis,
            Qt.AlignmentFlag.AlignLeft
        )

        self.dashboard_uds_series.attachAxis(
            self.dashboard_uds_x_axis
        )
        self.dashboard_uds_series.attachAxis(
            self.dashboard_uds_y_axis
        )
        self.dashboard_uds_points.attachAxis(
            self.dashboard_uds_x_axis
        )
        self.dashboard_uds_points.attachAxis(
            self.dashboard_uds_y_axis
        )

        self.dashboard_uds_chart_view = QChartView(
            self.dashboard_uds_chart
        )
        self.dashboard_uds_chart_view.setRenderHint(
            QPainter.RenderHint.Antialiasing
        )
        self.dashboard_uds_chart_view.setMinimumHeight(210)
        right_column.addWidget(self.dashboard_uds_chart_view)
        response_metrics_layout = QHBoxLayout()
        self.dashboard_uds_min_label = QLabel("MIN: —")
        self.dashboard_uds_avg_label = QLabel("AVG: —")
        self.dashboard_uds_max_label = QLabel("MAX: —")
        for metric_label in (
            self.dashboard_uds_min_label,
            self.dashboard_uds_avg_label,
            self.dashboard_uds_max_label,
        ):
            metric_label.setStyleSheet(
                "font-weight: 700; padding: 5px 8px;"
            )
            response_metrics_layout.addWidget(metric_label)
        response_metrics_layout.addStretch()
        right_column.addLayout(response_metrics_layout)

        stats_layout = QHBoxLayout()
        self.dashboard_uds_total_label = QLabel("Total: 0")
        self.dashboard_uds_positive_label = QLabel("Positive: 0")
        self.dashboard_uds_negative_label = QLabel("Negative: 0")
        self.dashboard_uds_error_label = QLabel("Errors: 0")

        for stat_label in (
            self.dashboard_uds_total_label,
            self.dashboard_uds_positive_label,
            self.dashboard_uds_negative_label,
            self.dashboard_uds_error_label,
        ):
            stat_label.setStyleSheet(
                "font-weight: 600; padding: 4px;"
            )
            stats_layout.addWidget(stat_label)

        right_column.addLayout(stats_layout)

        self.dashboard_uds_status_label = QLabel(
            "Status: Waiting for UDS transactions"
        )
        self.dashboard_uds_status_label.setObjectName(
            "dashboardUdsStatus"
        )
        self.dashboard_uds_status_label.setToolTip(
            "Latest UDS diagnostic operation result."
        )
        self.set_dashboard_uds_status(
            "Status: Waiting for UDS transactions"
        )
        right_column.addWidget(self.dashboard_uds_status_label)

        content_layout.addLayout(left_column, 5)
        content_layout.addLayout(right_column, 6)

        # Extended UDS Dashboard

        overview_row = QHBoxLayout()
        overview_row.setSpacing(16)

        overview_fields = [
            ("ECU STATUS", "dashboard_uds_ecu_status_label", "Disconnected"),
            ("DIAGNOSTIC SESSION", "dashboard_uds_session_label", "Unknown"),
            ("VIN", "dashboard_uds_vin_label", "Not read"),
            ("DTC SUMMARY", "dashboard_uds_dtc_label", "Not read"),
            ("CAN RX", "dashboard_uds_rx_count_label", "0 frames"),
            ("CAN TX", "dashboard_uds_tx_count_label", "0 frames"),
        ]

        for caption, attribute, initial in overview_fields:
            field = QVBoxLayout()
            heading = QLabel(caption)
            heading.setStyleSheet(
                "font-size: 10px; font-weight: 700; color: #9CA3AF;"
            )
            value = QLabel(initial)
            value.setWordWrap(True)
            value.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            value.setMinimumWidth(0)
            value.setStyleSheet("font-size: 12px; font-weight: 600;")
            setattr(self, attribute, value)
            field.addWidget(heading)
            field.addWidget(value)
            overview_row.addLayout(field, 1)

        uds_layout.addLayout(overview_row)

        uds_layout.addWidget(
            self.create_dashboard_section_heading(
                "Quick UDS Actions", "transmit"
            )
        )

        actions_card = QFrame()
        actions_card.setObjectName("udsCard")
        actions_card_layout = QVBoxLayout(actions_card)
        actions_card_layout.setContentsMargins(12, 12, 12, 12)
        actions_card_layout.setSpacing(8)

        action_roles = {
            "vin": "primary",
            "dtc": "primary",
            "tester": "success",
            "clear": "danger",
        }

        actions_row = QHBoxLayout()
        for caption, action in (
            ("Read VIN", "vin"),
            ("Read DTC", "dtc"),
            ("Tester Present", "tester"),
            ("Clear DTC", "clear"),
        ):
            button = QPushButton(caption)
            button.setProperty("canRole", action_roles[action])
            button.clicked.connect(
                lambda checked=False, selected=action:
                    self.run_dashboard_uds_action(selected)
            )
            setattr(self, f"dashboard_uds_{action}_button", button)
            actions_row.addWidget(button)

        actions_row.addStretch()
        actions_card_layout.addLayout(actions_row)

        clear_confirm_row = QHBoxLayout()
        self.dashboard_uds_clear_prompt = QLabel(
            "Clear all diagnostic trouble codes?"
        )
        self.dashboard_uds_clear_prompt.setWordWrap(True)
        self.dashboard_uds_clear_confirm_button = QPushButton("Confirm")
        self.dashboard_uds_clear_confirm_button.setProperty(
            "canRole", "danger"
        )
        self.dashboard_uds_clear_cancel_button = QPushButton("Cancel")

        self.dashboard_uds_clear_confirm_button.clicked.connect(
            lambda: self.run_dashboard_uds_action("clear_confirm")
        )
        self.dashboard_uds_clear_cancel_button.clicked.connect(
            self.cancel_dashboard_uds_clear
        )

        clear_confirm_row.addWidget(self.dashboard_uds_clear_prompt, 1)
        clear_confirm_row.addWidget(
            self.dashboard_uds_clear_confirm_button
        )
        clear_confirm_row.addWidget(
            self.dashboard_uds_clear_cancel_button
        )
        actions_card_layout.addLayout(clear_confirm_row)

        for widget in (
            self.dashboard_uds_clear_prompt,
            self.dashboard_uds_clear_confirm_button,
            self.dashboard_uds_clear_cancel_button,
        ):
            widget.hide()

        uds_layout.addWidget(actions_card)

        uds_layout.addWidget(
            self.create_dashboard_section_heading(
                "Recent UDS Operations", "logs"
            )
        )

        self.dashboard_uds_history_table = QTableWidget(0, 4)
        self.dashboard_uds_history_table.setObjectName(
            "dashboardUdsHistoryTable"
        )
        self.dashboard_uds_history_table.setHorizontalHeaderLabels([
            "Time", "Operation", "Result", "Response Time"
        ])
        history_header = self.dashboard_uds_history_table.horizontalHeader()
        history_header.setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        history_header.setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        history_header.setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        history_header.setSectionResizeMode(
            3, QHeaderView.ResizeMode.ResizeToContents
        )
        history_header.setMinimumHeight(36)

        self.dashboard_uds_history_table.verticalHeader().setVisible(False)
        self.dashboard_uds_history_table.verticalHeader().setDefaultSectionSize(34)
        self.dashboard_uds_history_table.setAlternatingRowColors(True)
        self.dashboard_uds_history_table.setShowGrid(False)
        self.dashboard_uds_history_table.setWordWrap(False)
        self.dashboard_uds_history_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.dashboard_uds_history_table.setSelectionMode(
            QTableWidget.SelectionMode.SingleSelection
        )
        self.dashboard_uds_history_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.dashboard_uds_history_table.setMinimumHeight(190)
        self.dashboard_uds_history_table.setMaximumHeight(230)
        uds_layout.addWidget(self.dashboard_uds_history_table)

        uds_layout.addLayout(content_layout)

        layout.addWidget(uds_panel)

        # CAN Bus Activity section
        activity_panel = QFrame()
        activity_panel.setObjectName("dashboardSection")
        activity_layout = QVBoxLayout(activity_panel)
        activity_layout.setContentsMargins(16, 14, 16, 14)
        activity_layout.setSpacing(12)

        activity_heading = QHBoxLayout()

        activity_title = QLabel("CAN Bus Activity")
        activity_title.setObjectName("dashboardSectionTitle")

        self.dashboard_traffic_status = QLabel("● DISCONNECTED")
        self.dashboard_traffic_status.setObjectName(
            "dashboardTrafficStatus"
        )
        self.dashboard_traffic_status.setToolTip(
            "CAN activity state. MONITOR PAUSED means CAN reception "
            "continues, but frames are not added to the monitor table."
        )
        self.dashboard_traffic_status.setStyleSheet("""
            QLabel {
                color: #EF4444;
                background-color: rgba(239, 68, 68, 20);
                border: 1px solid rgba(239, 68, 68, 90);
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
                font-weight: 700;
            }
        """)

        activity_heading.addWidget(activity_title)
        activity_heading.addStretch()

        traffic_controls_layout = QVBoxLayout()
        traffic_controls_layout.setContentsMargins(0, 0, 0, 0)
        traffic_controls_layout.setSpacing(4)
        traffic_controls_layout.addWidget(
            self.dashboard_traffic_status,
            alignment=Qt.AlignmentFlag.AlignRight
        )

        self.dashboard_chart_toggle_button = QPushButton("Hide chart")
        self.dashboard_chart_toggle_button.setFixedSize(100, 26)
        self.dashboard_chart_toggle_button.setToolTip(
            "Collapse or expand the CAN Bus Activity chart"
        )
        self.dashboard_chart_toggle_button.setStyleSheet("""
            QPushButton {
                color: white;
                background-color: #0F766E;
                border: 1px solid #115E59;
                border-radius: 6px;
                padding: 3px 8px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #0D9488;
            }
            QPushButton:pressed {
                background-color: #115E59;
            }
        """)
        self.dashboard_chart_toggle_button.clicked.connect(
            self.toggle_dashboard_chart
        )
        traffic_controls_layout.addWidget(
            self.dashboard_chart_toggle_button,
            alignment=Qt.AlignmentFlag.AlignRight
        )
        self.dashboard_reset_zoom_button = QPushButton("Reset view")
        self.dashboard_reset_zoom_button.setFixedSize(100, 26)
        self.dashboard_reset_zoom_button.setStyleSheet("""
                 QPushButton {
                color: white;
                background-color: #2563EB;
                border: 1px solid #1D4ED8;
                border-radius: 6px;
                padding: 3px 8px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #1D4ED8; }
            QPushButton:pressed { background-color: #1E40AF; }    """)
        self.dashboard_reset_zoom_button.clicked.connect(
            self.reset_dashboard_zoom
        )
        traffic_controls_layout.addWidget(
            self.dashboard_reset_zoom_button,
            alignment=Qt.AlignmentFlag.AlignRight
        )
        activity_heading.addLayout(traffic_controls_layout)

        activity_layout.addLayout(activity_heading)

        activity_rates = QHBoxLayout()
        activity_rates.setContentsMargins(0, 0, 0, 0)
        activity_rates.setSpacing(16)

        self.dashboard_rx_rate_label = QLabel("RX   0 frames/s   |   0 total")
        self.dashboard_tx_rate_label = QLabel("TX   0 frames/s   |   0 total")
        self.dashboard_bus_load_label = QLabel("ESTIMATED BUS LOAD  N/A")
        self.dashboard_bus_load_label.setToolTip(
            "Approximate CAN bus utilization based on estimated frame bits "
            "over a one-second interval. This is not a hardware measurement. "
            "CAN FD data-phase timing and bit stuffing are not included."
        )
        self.dashboard_bus_load_label.setStyleSheet("""
            QLabel {
                color: #F0A44B;
                background-color: rgba(240, 164, 75, 20);
                border: 1px solid rgba(240, 164, 75, 90);
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
                font-weight: 700;
            }
        """)

        activity_rates.addWidget(self.dashboard_rx_rate_label)
        activity_rates.addWidget(self.dashboard_tx_rate_label)
        self.dashboard_can_health_label = QLabel("CAN LINK: DISCONNECTED")
        self.dashboard_can_health_label.setToolTip(
            "Shows CAN manager connection and receiver thread state. "
            "Does not indicate physical bus health."
        )
        self.dashboard_can_health_label.setStyleSheet("""
            QLabel {
                color: #EF4444;
                background-color: rgba(239, 68, 68, 20);
                border: 1px solid rgba(239, 68, 68, 90);
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
                font-weight: 700;
            }
        """)
        activity_rates.addWidget(self.dashboard_bus_load_label)
        activity_rates.addWidget(self.dashboard_can_health_label)
        activity_rates.addStretch()

        activity_layout.addLayout(activity_rates)

        comparison_layout = QHBoxLayout()
        comparison_layout.setSpacing(8)

        comparison_layout.addWidget(QLabel("Interval A:"))
        self.dashboard_a_from = QSpinBox()
        self.dashboard_a_from.setRange(1, 59)
        self.dashboard_a_from.setValue(30)
        self.dashboard_a_from.setSuffix(" s ago")
        self.dashboard_a_to = QSpinBox()
        self.dashboard_a_to.setRange(0, 58)
        self.dashboard_a_to.setValue(20)
        self.dashboard_a_to.setSuffix(" s ago")
        comparison_layout.addWidget(self.dashboard_a_from)
        comparison_layout.addWidget(QLabel("to"))
        comparison_layout.addWidget(self.dashboard_a_to)

        comparison_layout.addSpacing(12)
        comparison_layout.addWidget(QLabel("Interval B:"))
        self.dashboard_b_from = QSpinBox()
        self.dashboard_b_from.setRange(1, 59)
        self.dashboard_b_from.setValue(10)
        self.dashboard_b_from.setSuffix(" s ago")
        self.dashboard_b_to = QSpinBox()
        self.dashboard_b_to.setRange(0, 58)
        self.dashboard_b_to.setValue(0)
        self.dashboard_b_to.setSuffix(" s ago")
        comparison_layout.addWidget(self.dashboard_b_from)
        comparison_layout.addWidget(QLabel("to"))
        comparison_layout.addWidget(self.dashboard_b_to)

        self.dashboard_compare_button = QPushButton("Compare")
        self.dashboard_compare_button.clicked.connect(
            self.compare_dashboard_intervals
        )
        comparison_layout.addWidget(self.dashboard_compare_button)
        comparison_layout.addStretch()
        activity_layout.addLayout(comparison_layout)

        self.dashboard_comparison_result = QLabel(
            "Select two intervals and compare RX/TX traffic"
        )
        self.dashboard_comparison_result.setWordWrap(True)
        self.dashboard_comparison_result.setStyleSheet(
            "color: #9CA3AF; font-size: 12px;"
        )
        activity_layout.addWidget(self.dashboard_comparison_result)

        self.dashboard_last_activity = None
        self.dashboard_last_activity_label = QLabel(
            "Last activity: No CAN traffic yet"
        )
        self.dashboard_last_activity_label.setStyleSheet(
            "color: #9CA3AF; font-size: 12px;"
        )
        activity_layout.addWidget(self.dashboard_last_activity_label)

        self.dashboard_chart_view = self.create_dashboard_activity_chart()
        self.dashboard_chart_view.setMinimumHeight(300)
        activity_layout.addWidget(self.dashboard_chart_view)
        self.restore_dashboard_preferences()

        self.dashboard_help_label = QLabel(
            "Rotița apropie, tragerea selectează, dublu-click revine la 60 s; "
            "setările se salvează automat."
        )
        self.dashboard_help_label.setWordWrap(True)
        self.dashboard_help_label.setStyleSheet(
            "color: #9CA3AF; font-size: 11px;"
        )
        activity_layout.addWidget(self.dashboard_help_label)
        self.dashboard_help_label.setVisible(not self.dashboard_chart_view.isHidden())

        layout.addWidget(activity_panel)


        # Recent CAN Traffic section
        traffic_panel = QFrame()
        traffic_panel.setObjectName("dashboardSection")
        traffic_layout = QVBoxLayout(traffic_panel)
        traffic_layout.setContentsMargins(16, 14, 16, 14)
        traffic_layout.setSpacing(12)

        traffic_title = QLabel("Recent CAN Traffic")
        traffic_title.setObjectName("dashboardSectionTitle")
        traffic_layout.addWidget(traffic_title)

        self.traffic_table = QTableWidget(0, 5)
        self.traffic_table.setHorizontalHeaderLabels([
            "Timestamp", "CAN ID", "DLC", "Data", "Direction"
        ])

        self.traffic_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.traffic_table.verticalHeader().setVisible(False)
        self.traffic_table.setAlternatingRowColors(True)
        self.traffic_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.traffic_table.setSelectionMode(
            QTableWidget.SelectionMode.SingleSelection
        )
        self.traffic_table.setShowGrid(False)
        self.traffic_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.traffic_table.setMinimumHeight(230)
        self.traffic_table.verticalHeader().setDefaultSectionSize(32)
        self.traffic_table.horizontalHeader().setMinimumHeight(34)

        traffic_layout.addWidget(self.traffic_table)
        layout.addWidget(traffic_panel)

        # System and ECU information
        bottom_layout = QHBoxLayout()
        bottom_layout.setSpacing(16)

        system_panel = self.create_info_panel(
            "System Status",
            "Application initialized\n"
            "CAN interface: Not connected\n"
            f"UDS: {self.dashboard_uds_status}",
        )

        self.system_status_label = system_panel.findChild(
            QLabel, "panelContent"
        )

        ecu_panel = self.create_info_panel(
            "Active ECU",
            "Address: 0x7E0\n"
            "Response ID: 0x7E8\n"
            "Status: ECU Offline",
        )

        self.dashboard_ecu_status_label = ecu_panel.findChild(
            QLabel, "panelContent"
        )

        bottom_layout.addWidget(system_panel)
        bottom_layout.addWidget(ecu_panel)
        layout.addLayout(bottom_layout)

        layout.addStretch()
        scroll.setWidget(page)
        return scroll

    # --------------------------------------------------
    # DASHBOARD COMPONENTS
    # --------------------------------------------------

    def update_dashboard_uds_monitor(self, event):
        """Actualizează monitorul și statisticile din tranzacții UDS reale."""
        request = event.get("request", b"")
        self.dashboard_uds_request_label.setText(
            request.hex(" ").upper() if request else "(empty)"
        )

        response = event.get("response")

        if response is None:
            error_text = event.get("error") or "No response"
            self.dashboard_uds_response_label.setText(
                f"Communication error: {error_text}"
            )
            self.dashboard_uds_type_label.setText("Error / Timeout")
            self.dashboard_uds_nrc_label.setText("—")
            self.dashboard_uds_error_count += 1
            status = "Communication Error"
        else:
            response_payload = bytes(response.get("payload", b""))

            if response.get("positive"):
                response_sid = response.get("response_id")
                if response_sid is None:
                    response_sid = (
                        int(response["service_id"]) + 0x40
                    ) & 0xFF

                response_bytes = (
                    bytes([int(response_sid)]) + response_payload
                )
                self.dashboard_uds_type_label.setText("Positive")
                self.dashboard_uds_nrc_label.setText("—")
                self.dashboard_uds_positive_count += 1
                status = "Positive Response"
            else:
                service_id = int(response["service_id"])
                nrc = int(response["nrc"])
                response_bytes = (
                    bytes([0x7F, service_id, nrc])
                    + response_payload
                )

                self.dashboard_uds_type_label.setText("Negative")
                nrc_text = f"0x{nrc:02X}"
                description = response.get("description", "")
                if description:
                    nrc_text += f" — {description}"
                self.dashboard_uds_nrc_label.setText(nrc_text)
                self.dashboard_uds_negative_count += 1
                status = "Negative Response"

            self.dashboard_uds_response_label.setText(
                response_bytes.hex(" ").upper()
                if response_bytes else "(empty)"
            )

        elapsed_ms = float(event.get("response_time_ms", 0.0))
        self.dashboard_uds_time_label.setText(f"{elapsed_ms:.2f} ms")

        # Count only actual UDS transaction events
        self.dashboard_uds_transaction_count += 1

        # Keep the last 20 real response-time measurements
        self.dashboard_uds_response_times.append(elapsed_ms)
        self.dashboard_uds_response_times = (
            self.dashboard_uds_response_times[-20:]
        )

        self.dashboard_uds_series.clear()
        self.dashboard_uds_points.clear()
        for index, value in enumerate(
            self.dashboard_uds_response_times, start=1
        ):
            self.dashboard_uds_series.append(
                float(index), float(value)
            )
            self.dashboard_uds_points.append(
                float(index), float(value)
            )
        values = self.dashboard_uds_response_times
        if values:
            self.dashboard_uds_min_label.setText(
                f"MIN: {min(values):.2f} ms"
            )
            self.dashboard_uds_avg_label.setText(
                f"AVG: {sum(values) / len(values):.2f} ms"
            )
            self.dashboard_uds_max_label.setText(
                f"MAX: {max(values):.2f} ms"
            )
        else:
            self.dashboard_uds_min_label.setText("MIN: —")
            self.dashboard_uds_avg_label.setText("AVG: —")
            self.dashboard_uds_max_label.setText("MAX: —")

        maximum_ms = max(
            self.dashboard_uds_response_times,
            default=1.0
        )
        self.dashboard_uds_y_axis.setRange(
            0.0, max(1.0, maximum_ms * 1.2)
        )

        self.dashboard_uds_total_label.setText(
            f"Total: {self.dashboard_uds_transaction_count}"
        )
        self.dashboard_uds_positive_label.setText(
            f"Positive: {self.dashboard_uds_positive_count}"
        )
        self.dashboard_uds_negative_label.setText(
            f"Negative: {self.dashboard_uds_negative_count}"
        )
        self.dashboard_uds_error_label.setText(
            f"Errors: {self.dashboard_uds_error_count}"
        )
        self.refresh_dashboard_error_breakdown()
        self.set_dashboard_uds_status(
            f"Status: {status}"
        )
        self.dashboard_uds_status = status
        status_lines = self.system_status_label.text().splitlines()
        status_lines = [line for line in status_lines if not line.startswith("UDS:")]
        status_lines.append(f"UDS: {status}")
        self.system_status_label.setText("\n".join(status_lines))
        self.add_dashboard_uds_history(event)
        self.refresh_dashboard_uds_overview()


    def show_dashboard_uds_point_tooltip(self, point, state):
        if not state:
            QToolTip.hideText()
            return

        QToolTip.showText(
            self.dashboard_uds_chart_view.mapToGlobal(
                self.dashboard_uds_chart_view.rect().center()
            ),
            f"Transaction {int(point.x())}\n"
            f"Response time: {point.y():.2f} ms",
            self.dashboard_uds_chart_view
        )

    def set_dashboard_uds_status(self, text):
        """Display UDS results using the shared Dashboard badge style."""
        self.dashboard_uds_status_label.setText(text)
        normalized = text.lower()

        if any(word in normalized for word in (
            "successful", "positive response"
        )):
            color = "#22C55E"
            background = "rgba(34, 197, 94, 20)"
            border = "rgba(34, 197, 94, 90)"
        elif any(word in normalized for word in (
            "failed", "error", "disconnected",
            "no ecu response", "invalid response"
        )):
            color = "#EF4444"
            background = "rgba(239, 68, 68, 20)"
            border = "rgba(239, 68, 68, 90)"
        elif any(word in normalized for word in (
            "negative response", "rejected",
            "confirm", "cancelled", "not configured"
        )):
            color = "#F59E0B"
            background = "rgba(245, 158, 11, 20)"
            border = "rgba(245, 158, 11, 90)"
        else:
            color = "#9CA3AF"
            background = "rgba(156, 163, 175, 20)"
            border = "rgba(156, 163, 175, 90)"

        self.dashboard_uds_status_label.setStyleSheet(f"""
            QLabel {{
                color: {color};
                background-color: {background};
                border: 1px solid {border};
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
                font-weight: 700;
            }}
        """)

    def create_dashboard_section_heading(self, text, icon_name):
        """Create a consistent Dashboard heading with an SVG icon."""
        header = QFrame()
        header.setObjectName("dashboardSectionHeading")

        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 3, 0, 3)
        header_layout.setSpacing(10)

        icon_label = QLabel()
        icon_label.setFixedSize(22, 22)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        icon = self.get_icon(icon_name)
        if not icon.isNull():
            icon_label.setPixmap(icon.pixmap(QSize(20, 20)))

        title_label = QLabel(text)
        title_label.setObjectName("dashboardSectionTitle")

        header_layout.addWidget(icon_label)
        header_layout.addWidget(title_label)
        header_layout.addStretch()

        return header

    def refresh_dashboard_uds_overview(self):
        """Refresh UDS overview using live CAN and ECU data."""
        if not hasattr(self, "dashboard_uds_ecu_status_label"):
            return

        connected = bool(self.can_manager.connected)

        # ECU status expires when no response has been received recently.
        last_response = getattr(
            self.uds_diagnostics,
            "last_ecu_response_at",
            None
        )
        timeout = float(getattr(
            self.uds_diagnostics,
            "ECU_RESPONSE_TIMEOUT_SECONDS",
            5.0
        ))

        if not connected:
            ecu_status = "Disconnected"
        elif last_response is None:
            ecu_status = "CAN connected — waiting for ECU response"
        else:
            elapsed = max(
                0.0,
                time.monotonic() - last_response
            )
            if elapsed <= timeout:
                ecu_status = (
                    f"ECU responding — last response {elapsed:.1f}s ago"
                )
            else:
                ecu_status = (
                    f"No recent ECU response — {elapsed:.1f}s ago"
                )

        self.dashboard_uds_ecu_status_label.setText(ecu_status)

        # Active diagnostic session.
        session = self.uds_diagnostics.active_session
        session_names = {
            0x01: "Default (0x01)",
            0x02: "Programming (0x02)",
            0x03: "Extended (0x03)",
        }
        self.dashboard_uds_session_label.setText(
            session_names.get(session, "Unknown")
        )

        # VIN from the existing UDS diagnostics interface.
        vin_label = getattr(
            self.uds_diagnostics,
            "ecu_vin_value_label",
            None
        )
        vin_text = vin_label.text().strip() if vin_label else ""

        if vin_text.startswith("VIN:"):
            vin_text = vin_text[4:].strip()

        self.dashboard_uds_vin_label.setText(
            vin_text if vin_text and vin_text != "--" else "Not read"
        )

        # DTC status byte is column 1, not column 2.
        # Count each status bit independently.
        dtc_table = getattr(
            self.uds_diagnostics,
            "dtc_table",
            None
        )

        if dtc_table is not None:
            active = 0
            pending = 0
            confirmed = 0

            for row in range(dtc_table.rowCount()):
                item = dtc_table.item(row, 1)
                if item is None:
                    continue

                try:
                    status = int(
                        item.text().strip(),
                        16
                    )
                except (ValueError, TypeError):
                    continue

                if status & 0x01:
                    active += 1
                if status & 0x04:
                    pending += 1
                if status & 0x08:
                    confirmed += 1

            self.dashboard_uds_dtc_label.setText(
                f"Total: {dtc_table.rowCount()} | "
                f"Active: {active} | "
                f"Pending: {pending} | "
                f"Confirmed: {confirmed}"
            )

        # Live CAN counters.
        self.dashboard_uds_rx_count_label.setText(
            f"{self.can_monitor.received_count:,} frames"
        )
        self.dashboard_uds_tx_count_label.setText(
            f"{self.transmitted_count:,} frames"
        )

        # Dashboard actions follow the CAN connection state.
        for action in ("vin", "dtc", "tester", "clear"):
            button = getattr(
                self,
                f"dashboard_uds_{action}_button",
                None
            )
            if button is not None:
                button.setEnabled(connected)

    def cancel_dashboard_uds_clear(self):
        self.dashboard_uds_clear_prompt.hide()
        self.dashboard_uds_clear_confirm_button.hide()
        self.dashboard_uds_clear_cancel_button.hide()
        self.set_dashboard_uds_status(
            "Status: DTC clear cancelled"
        )

    def run_dashboard_uds_action(self, action):
        """Run Dashboard UDS actions and show results inline."""
        if action == "clear":
            self.dashboard_uds_clear_prompt.show()
            self.dashboard_uds_clear_confirm_button.show()
            self.dashboard_uds_clear_cancel_button.show()
            self.set_dashboard_uds_status(
                "Status: Confirm before clearing DTCs"
            )
            return

        if action == "clear_confirm":
            self.dashboard_uds_clear_prompt.hide()
            self.dashboard_uds_clear_confirm_button.hide()
            self.dashboard_uds_clear_cancel_button.hide()

        if not self.can_manager.connected:
            self.set_dashboard_uds_status(
                "Status: CAN is disconnected"
            )
            return

        if self.can_manager.receiver is None:
            self.set_dashboard_uds_status(
                "Status: CAN receiver is not configured"
            )
            return

        try:
            uds = self.uds_diagnostics

            if action == "vin":
                response = uds.execute_request(
                    bytes([0x22, 0xF1, 0x90]),
                    "Read VIN",
                    show_error=False
                )
                if response is None:
                    self.set_dashboard_uds_status(
                        "Status: Read VIN failed - no ECU response"
                    )
                elif not response["positive"]:
                    self.set_dashboard_uds_status(
                        "Status: Read VIN rejected - "
                        + response["description"]
                    )
                else:
                    payload = response["payload"]
                    if len(payload) < 3 or payload[:2] != bytes([0xF1, 0x90]):
                        self.set_dashboard_uds_status(
                            "Status: Read VIN failed - invalid response"
                        )
                    else:
                        vin = payload[2:].decode(
                            "ascii", errors="replace"
                        ).strip()
                        uds.ecu_vin_value_label.setText("VIN: " + vin)
                        self.dashboard_uds_vin_label.setText(
                            vin if vin else "Empty VIN"
                        )
                        self.set_dashboard_uds_status(
                            "Status: Read VIN successful - " + vin
                        )

            elif action == "dtc":
                uds.read_dtcs()

            elif action == "tester":
                response = uds.execute_request(
                    bytes([0x3E, 0x00]),
                    "Tester Present",
                    show_error=False
                )
                if response is None:
                    self.set_dashboard_uds_status(
                        "Status: Tester Present failed - no ECU response"
                    )
                elif not response["positive"]:
                    self.set_dashboard_uds_status(
                        "Status: Tester Present rejected - "
                        + response["description"]
                    )
                elif response["payload"] != bytes([0x00]):
                    self.set_dashboard_uds_status(
                        "Status: Tester Present failed - invalid response"
                    )
                else:
                    self.set_dashboard_uds_status(
                        "Status: Tester Present successful - ECU responding"
                    )

            elif action == "clear_confirm":
                response = uds.execute_request(
                    bytes([0x14, 0xFF, 0xFF, 0xFF]),
                    "Clear Diagnostic Information",
                    show_error=False
                )
                if response is None:
                    self.set_dashboard_uds_status(
                        "Status: Clear DTC failed - no ECU response"
                    )
                elif response["positive"]:
                    uds.dtc_table.setRowCount(0)
                    self.set_dashboard_uds_status(
                        "Status: Clear DTC successful"
                    )
                else:
                    self.set_dashboard_uds_status(
                        "Status: Clear DTC rejected - "
                        + response["description"]
                    )

        except Exception as error:
            self.set_dashboard_uds_status(
                "Status: UDS operation error - " + str(error)
            )
        finally:
            self.refresh_dashboard_uds_overview()

    def add_dashboard_uds_history(self, event):
        """Record the latest real UDS transaction."""
        table = getattr(self, "dashboard_uds_history_table", None)
        if table is None:
            return

        request = bytes(event.get("request") or b"")
        response = event.get("response")

        service_names = {
            0x10: "Diagnostic Session Control",
            0x14: "Clear Diagnostic Information",
            0x19: "Read DTC Information",
            0x22: "Read Data By Identifier",
            0x27: "Security Access",
            0x3E: "Tester Present",
        }

        operation = (
            service_names.get(
                request[0], f"UDS Service 0x{request[0]:02X}"
            )
            if request else "Unknown operation"
        )

        if response is None:
            result = "TIMEOUT / ERROR"
        elif response.get("positive"):
            result = "PASS"
        else:
            result = "FAIL"

        elapsed = float(event.get("response_time_ms") or 0.0)

        if table.rowCount() >= 10:
            table.removeRow(0)

        row = table.rowCount()
        table.insertRow(row)
        values = (
            time.strftime("%H:%M:%S"),
            operation,
            result,
            f"{elapsed:.2f} ms",
        )
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)

            if column in (0, 2, 3):
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignCenter
                )

            if column == 2:
                status_styles = {
                    "PASS": ("#16A34A", "#FFFFFF"),
                    "FAIL": ("#D97706", "#FFFFFF"),
                    "TIMEOUT / ERROR": ("#DC2626", "#FFFFFF"),
                }
                foreground, background = status_styles.get(
                    result, ("#6B7280", "#FFFFFF")
                )
                item.setForeground(QBrush(QColor(foreground)))
                item.setBackground(QBrush(QColor(background)))
                font = item.font()
                font.setBold(True)
                item.setFont(font)

            table.setItem(row, column, item)

        table.setRowHeight(row, 34)
        table.scrollToBottom()

    def update_dashboard_uds_chart_theme(self):
        """Aplică tema curentă graficului UDS."""
        if not hasattr(self, "dashboard_uds_chart"):
            return

        colors = self.theme_colors
        dark_mode = QColor(colors["panel"]).lightness() < 128
        text_color = "#FFFFFF" if dark_mode else colors["muted"]

        self.dashboard_uds_chart.setBackgroundBrush(
            QBrush(QColor(colors["header"]))
        )
        self.dashboard_uds_chart.setPlotAreaBackgroundBrush(
            QBrush(QColor(colors["panel"]))
        )
        self.dashboard_uds_chart.setPlotAreaBackgroundVisible(True)
        self.dashboard_uds_chart.setTitleBrush(
            QBrush(QColor(text_color))
        )

        for axis in (
            self.dashboard_uds_x_axis,
            self.dashboard_uds_y_axis
        ):
            axis.setLabelsColor(QColor(text_color))
            axis.setTitleBrush(QBrush(QColor(text_color)))
            axis.setLinePenColor(QColor(colors["secondary"]))
            axis.setGridLineColor(QColor(colors["secondary"]))

        self.dashboard_uds_series.setPen(
            QPen(QColor("#A855F7"), 3)
        )

    def update_dashboard_theme(self):
        if not hasattr(self, "dashboard_page"):
            return

        colors = self.theme_colors
        success_text = (
            "#102033" if colors["success"].lower() == "#4ade80"
            else "#FFFFFF"
        )

        self.dashboard_page.setStyleSheet(f"""
            QWidget#dashboardPage {{
                background-color: {colors['background']};
            }}

            QFrame#dashboardSection {{
                background-color: {colors['panel']};
                border: 1px solid {colors['secondary']};
                border-radius: 12px;
            }}

            QLabel#dashboardTitle {{
                color: {colors['text']};
                font-size: 23px;
                font-weight: 700;
                padding: 2px 0;
                background: transparent;
                border: none;
            }}

            QLabel#dashboardSubtitle {{
                color: {colors['text']};
                font-size: 11px;
                padding: 0px;
                background: transparent;
                border: none;
            }}

            QLabel#dashboardSectionTitle {{
                color: {colors['text']};
                font-size: 15px;
                font-weight: 700;
                padding: 2px 0 6px 0;
            }}

            /* Dashboard UDS action button colors */
            QFrame#udsCard QPushButton {{
                border-radius: 8px;
                padding: 9px 16px;
                min-height: 28px;
                font-size: 13px;
                font-weight: 600;
            }}

            QFrame#udsCard QPushButton[canRole="primary"] {{
                background-color: {colors['primary']};
                color: #FFFFFF;
                border: 1px solid {colors['primary']};
            }}
            QFrame#udsCard QPushButton[canRole="primary"]:hover:!disabled {{
                background-color: {QColor(colors['primary']).darker(115).name()};
                border-color: {QColor(colors['primary']).darker(115).name()};
                color: #FFFFFF;
            }}

            QFrame#udsCard QPushButton[canRole="success"] {{
                background-color: {colors['success']};
                color: {success_text};
                border: 1px solid {colors['success']};
            }}
            QFrame#udsCard QPushButton[canRole="success"]:hover:!disabled {{
                background-color: {QColor(colors['success']).darker(115).name()};
                border-color: {QColor(colors['success']).darker(115).name()};
                color: {success_text};
            }}

            QFrame#udsCard QPushButton[canRole="danger"] {{
                background-color: #DC2626;
                color: #FFFFFF;
                border: 1px solid #DC2626;
            }}
            QFrame#udsCard QPushButton[canRole="danger"]:hover:!disabled {{
                background-color: #B91C1C;
                border-color: #B91C1C;
                color: #FFFFFF;
            }}
        """)

    def create_stat_card(self, title, value, icon_name):
        card = QFrame()
        card.setObjectName("statCard")
        card.setProperty("statType", icon_name)
        card.setMinimumHeight(112)

        card_layout = QHBoxLayout(card)
        card_layout.setContentsMargins(18, 14, 18, 14)
        card_layout.setSpacing(16)

        icon_container = QFrame()
        icon_container.setObjectName("statIconContainer")
        icon_container.setProperty("statType", icon_name)
        icon_container.setFixedSize(52, 52)

        icon_layout = QVBoxLayout(icon_container)
        icon_layout.setContentsMargins(0, 0, 0, 0)

        icon_label = QLabel()
        icon_label.setObjectName("statIcon")
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setPixmap(self.get_icon(icon_name).pixmap(28, 28))
        icon_layout.addWidget(icon_label)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(5)

        title_label = QLabel(title)
        title_label.setObjectName("statTitle")

        value_label = QLabel(value)
        value_label.setObjectName("statValue")

        accent_colors = {
            "receive": "#3B82F6",
            "transmit": "#22C55E",
            "error": "#F59E0B",
        }
        value_label.setStyleSheet(
            f"color: {accent_colors.get(icon_name, self.theme_colors['success'])};"
            "font-size: 29px; font-weight: 700; padding: 0;"
        )

        text_layout.addWidget(title_label)
        text_layout.addWidget(value_label)

        card_layout.addWidget(icon_container)
        card_layout.addLayout(text_layout)
        card_layout.addStretch()

        card.value_label = value_label
        card.text_layout = text_layout
        return card

    def create_info_panel(self, title, content):
        panel = QFrame()
        panel.setObjectName("infoPanel")
        panel.setMinimumHeight(112)

        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(16, 14, 16, 14)
        panel_layout.setSpacing(8)

        heading = QLabel(title)
        heading.setObjectName("panelTitle")

        text = QLabel(content)
        text.setObjectName("panelContent")
        text.setWordWrap(True)

        panel_layout.addWidget(heading)
        panel_layout.addWidget(text)
        panel_layout.addStretch()

        return panel

    # --------------------------------------------------
    # PLACEHOLDER MODULES
    # --------------------------------------------------

    def create_hardware_diagnostics_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        title = QLabel("Hardware Diagnostics")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        self.hardware_summary_label = QLabel(
            "Hardware scan has not been performed."
        )
        self.hardware_summary_label.setWordWrap(True)
        layout.addWidget(self.hardware_summary_label)

        toolbar = QHBoxLayout()
        toolbar.addStretch()

        refresh_button = QPushButton("Refresh Hardware Scan")
        refresh_button.clicked.connect(
            self.refresh_hardware_diagnostics
        )
        toolbar.addWidget(refresh_button)

        layout.addLayout(toolbar)

        self.hardware_diagnostics_table = QTableWidget()
        fit_compact_table(self.hardware_diagnostics_table, max_height=240)
        self.hardware_diagnostics_table.setColumnCount(4)
        self.hardware_diagnostics_table.setHorizontalHeaderLabels([
            "Category",
            "Backend / Device",
            "Status",
            "Details",
        ])
        self.hardware_diagnostics_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.hardware_diagnostics_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.hardware_diagnostics_table.setAlternatingRowColors(True)
        self.hardware_diagnostics_table.verticalHeader().setVisible(False)

        header = self.hardware_diagnostics_table.horizontalHeader()
        header.setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        header.setStretchLastSection(True)

        layout.addWidget(self.hardware_diagnostics_table)

        self.refresh_hardware_diagnostics()
        return page

    def refresh_hardware_diagnostics(self):
        table = getattr(self, "hardware_diagnostics_table", None)
        if table is None:
            return

        table.setRowCount(0)
        terminal_rows = []

        def add_row(category, name, status, details):
            row = table.rowCount()
            table.insertRow(row)
            values = (category, name, status, details)
            for column, value in enumerate(values):
                table.setItem(
                    row, column, QTableWidgetItem(str(value))
                )
            terminal_rows.append(values)

        try:
            result = AdapterDiscovery().scan()
            platform_info = result.get("platform", {})
            usb = result.get("usb_inventory", {})

            backends = result.get("backends", [])
            devices = usb.get("devices", [])
            confirmed = result.get("detected_adapters", [])
            possible = result.get("possible_can_configs", [])
            serial_configs = result.get("serial_configs", [])
            warnings_list = result.get("warnings", [])
            errors = result.get("errors", [])

            system = platform_info.get("system", "Unknown")
            machine = platform_info.get("machine", "Unknown")
            version = platform_info.get("python_can_version", "Unknown")

            self.hardware_summary_label.setText(
                f"System: {system} | Architecture: {machine} | "
                f"python-can: {version}\n"
                f"Confirmed CAN adapters: {len(confirmed)} | "
                f"Possible CAN configurations: {len(possible)} | "
                f"Unverified serial ports: {len(serial_configs)} | "
                f"USB devices: {len(devices)} | "
                f"Registered backends: {len(backends)}"
            )

            for adapter in confirmed:
                add_row(
                    "CAN adapter",
                    adapter.get("interface", "Unknown"),
                    "Detected configuration",
                    str(adapter)
                )

            for adapter in possible:
                add_row(
                    "Possible CAN",
                    adapter.get("channel", adapter.get("interface", "Unknown")),
                    "Unverified CAN device",
                    str(adapter)
                )

            for serial_config in serial_configs:
                add_row(
                    "Serial port",
                    serial_config.get("channel", "Unknown"),
                    "Unidentified serial device",
                    "Serial port detected; no CAN adapter identification available."
                )

            for backend in backends:
                add_row(
                    "CAN backend",
                    backend.get("interface", "Unknown"),
                    backend.get("status", "Not verified"),
                    backend.get("details", "Hardware not verified.")
                )

            for device in devices:
                vid = device.get("vid")
                pid = device.get("pid")
                usb_ids = (
                    f"VID:PID {vid:04X}:{pid:04X}"
                    if isinstance(vid, int) and isinstance(pid, int)
                    else "VID/PID unavailable"
                )
                possible_usb = (
                    device.get("classification") == "possible_can_adapter"
                )
                add_row(
                    "USB device",
                    device.get("name", "Unknown"),
                    "Possible CAN adapter" if possible_usb
                    else "Unclassified USB device",
                    f"{device.get('manufacturer') or 'Unknown'} | {usb_ids}"
                )

            for config in result.get("non_hardware_configs", []):
                add_row(
                    "Non-hardware interface",
                    config.get("interface", "Unknown"),
                    "Not a physical adapter",
                    str(config.get("channel", ""))
                )

            for warning in warnings_list:
                add_row(
                    "CAN warning",
                    "Optional dependency / driver",
                    "Warning",
                    warning
                )

            for error in errors + usb.get("errors", []):
                add_row(
                    "Scan error",
                    "Hardware discovery",
                    "Error",
                    error
                )

            if not table.rowCount():
                add_row(
                    "Information",
                    "Hardware scan",
                    "No results",
                    "No hardware or backend information was reported."
                )

            print("\\n========== HARDWARE DIAGNOSTICS ==========")
            print(f"{'CATEGORY':<24} | {'DEVICE / BACKEND':<34} | {'STATUS':<38} | DETAILS")
            print("-" * 150)
            for category, name, status, details in terminal_rows:
                print(f"{category:<24} | {name:<34} | {status:<38} | {details}")
            print("========== END HARDWARE DIAGNOSTICS ==========\\n")

        except Exception as error:
            self.hardware_summary_label.setText("Hardware scan failed.")
            add_row(
                "Scan error",
                "Hardware discovery",
                "Error",
                str(error)
            )

    def create_logs_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        title = QLabel("CAN Traffic Logs")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)

        toolbar.addWidget(QLabel("Direction:"))

        self.logs_filter = QComboBox()
        self.logs_filter.addItems(["All", "TX", "RX"])
        self.logs_filter.currentTextChanged.connect(
            self.refresh_logs_page
        )
        toolbar.addWidget(self.logs_filter)

        toolbar.addStretch()

        self.logs_count_label = QLabel("Messages: 0")
        toolbar.addWidget(self.logs_count_label)

        layout.addLayout(toolbar)

        self.logs_table = QTableWidget()
        self.logs_table.setColumnCount(6)
        self.logs_table.setHorizontalHeaderLabels([
            "Timestamp",
            "Direction",
            "CAN ID",
            "Frame",
            "DLC",
            "Data"
        ])

        self.logs_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.logs_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.logs_table.setAlternatingRowColors(True)
        self.logs_table.verticalHeader().setVisible(False)

        header = self.logs_table.horizontalHeader()
        header.setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        header.setStretchLastSection(True)

        layout.addWidget(self.logs_table)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)

        clear_button = QPushButton("Clear Logs")
        clear_button.clicked.connect(self.clear_logs)
        buttons.addWidget(clear_button)

        buttons.addStretch()

        csv_button = QPushButton("Export CSV")
        csv_button.clicked.connect(self.export_logs_csv)
        buttons.addWidget(csv_button)

        json_button = QPushButton("Export JSON")
        json_button.clicked.connect(self.export_logs_json)
        buttons.addWidget(json_button)

        layout.addLayout(buttons)

        self._logs_signature = None
        self.refresh_logs_page()

        return page

    def refresh_logs_page(self, *_args):
        if not hasattr(self, "logs_table"):
            return

        messages = self.can_manager.data_logger.get_messages()

        direction = self.logs_filter.currentText()
        if direction in ("TX", "RX"):
            messages = [
                message for message in messages
                if message["direction"] == direction
            ]

        last_message = (
            tuple(sorted(messages[-1].items()))
            if messages else None
        )

        signature = (
            len(messages),
            last_message,
            direction
        )

        if signature == self._logs_signature:
            return

        self._logs_signature = signature
        self.logs_table.setRowCount(len(messages))

        for row, message in enumerate(messages):
            timestamp = f'{message["timestamp"]:.6f}'
            can_id = (
                f'0x{message["arbitration_id"]:08X}'
                if message["is_extended_id"]
                else f'0x{message["arbitration_id"]:03X}'
            )

            values = [
                timestamp,
                message["direction"],
                can_id,
                "Extended" if message["is_extended_id"] else "Standard",
                str(message["dlc"]),
                message["data"]
            ]

            for column, value in enumerate(values):
                self.logs_table.setItem(
                    row,
                    column,
                    QTableWidgetItem(value)
                )

        total = self.can_manager.data_logger.get_count()
        self.logs_count_label.setText(
            f"Messages: {len(messages)} shown / {total} total"
        )

        if messages:
            self.logs_table.scrollToBottom()

    def clear_logs(self):
        self.can_manager.data_logger.clear()
        self._logs_signature = None
        self.refresh_logs_page()

    def export_logs_csv(self):
        self._export_logs("csv")

    def export_logs_json(self):
        self._export_logs("json")

    def _export_logs(self, file_type):
        messages = self.can_manager.data_logger.get_messages()

        if not messages:
            QMessageBox.information(
                self,
                "Logs & Export",
                "There are no CAN messages to export."
            )
            return

        extension = file_type.lower()
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            f"Export CAN logs as {extension.upper()}",
            f"can_logs.{extension}",
            f"{extension.upper()} Files (*.{extension})"
        )

        if not file_path:
            return

        try:
            if extension == "csv":
                ExportManager.export_csv(messages, file_path)
            else:
                ExportManager.export_json(messages, file_path)

            QMessageBox.information(
                self,
                "Export successful",
                f"CAN logs exported successfully to:\\n{file_path}"
            )

        except Exception as error:
            QMessageBox.critical(
                self,
                "Export error",
                str(error)
            )

    def create_placeholder(self, section_name):
        page = QWidget()

        layout = QVBoxLayout(page)

        title = QLabel(section_name)
        title.setObjectName("sectionTitle")

        description = QLabel(
            f"The {section_name} module will be implemented "
            "in the next development stage."
        )

        description.setWordWrap(True)

        layout.addWidget(title)
        layout.addWidget(description)
        layout.addStretch()

        return page

    # --------------------------------------------------
    # APPLICATION STYLES
    # --------------------------------------------------

    def set_theme_mode(self, mode):
        if mode not in ("Auto", "Light", "Dark"):
            return
        self.theme_mode = mode
        self.settings.setValue("appearance/theme", mode)
        self.apply_theme()

    def apply_theme(self):
        if self.theme_mode == "Auto":
            hour = QTime.currentTime().hour()
            theme_name = "light" if 7 <= hour < 19 else "dark"
        else:
            theme_name = self.theme_mode.lower()

        self.theme_colors = THEMES[theme_name]
        self.apply_styles()
        if hasattr(self, "can_monitor"):
            self.can_monitor.apply_theme(self.theme_colors)


        if hasattr(self, "dashboard_page"):
            self.update_dashboard_theme()

        self.update_dashboard_chart_theme()
        self.update_dashboard_uds_chart_theme()

    def apply_styles(self):
        COLORS = self.theme_colors
        is_light_theme = (
            COLORS["background"].lower() == "#eef2f7"
        )
        warning_role_styles = ""
        if is_light_theme:
            warning_role_styles = """
                QPushButton[canRole="warning"] {
                    background-color: #B96B12;
                    color: #FFFFFF;
                    border: 1px solid #B96B12;
                }
                QPushButton[canRole="warning"]:hover:!disabled {
                    background-color: #9C570B;
                    color: #FFFFFF;
                    border-color: #9C570B;
                }
                QPushButton[canRole="warning"]:pressed {
                    background-color: #804608;
                    color: #FFFFFF;
                    border-color: #804608;
                }
                QPushButton[canRole="warning"]:disabled {
                    background-color: #D8C2AA;
                    color: #FFFFFF;
                    border-color: #D8C2AA;
                }
                QPushButton[canRole="warning"]:focus {
                    border: 2px solid #6B3D0A;
                }
            """

        uds_success_text = (
            "#102033" if COLORS["success"].lower() == "#4ade80"
            else "#ffffff"
        )
        self.setStyleSheet(f"""
            QWidget {{
                background-color: {COLORS['background']};
                color: {COLORS['text']};
                font-family: "SF Pro Text", "Helvetica Neue", Arial;
                font-size: 14px;
            }}

            QMainWindow {{
                background-color: {COLORS['background']};
            }}

            QFrame {{
                background-color: {COLORS['panel']};
                border-radius: 8px;
            }}

            QLabel {{
                background-color: transparent;
                padding: 3px 6px;
            }}

            QLabel#appTitle {{
                font-size: 22px;
                font-weight: 700;
                padding: 4px 0;
            }}

            QLabel#sectionTitle {{
                background-color: {COLORS['panel_header']};
                color: {COLORS['text']};
                font-size: 17px;
                font-weight: 700;
                padding: 9px 12px;
                border-radius: 7px;
            }}

            QLabel#panelTitle {{
                font-size: 15px;
                font-weight: 700;
            }}

            QLabel#panelContent {{
                color: {COLORS['muted']};
                font-size: 13px;
                padding: 2px 0;
            }}

            QLabel#statTitle {{
                color: {COLORS['muted']};
                font-size: 13px;
                font-weight: 600;
            }}

            QLabel#statValue {{
                color: {COLORS['success']};
                font-size: 27px;
                font-weight: 700;
            }}

            QLabel#statusDisconnected {{
                color: {COLORS['warning']};
                font-weight: 700;
            }}

            QLabel#statusConnected {{
                color: {COLORS['success']};
                font-weight: 700;
            }}

            QLabel#footer {{
                color: {COLORS['muted']};
                font-size: 12px;
                padding: 5px 2px;
            }}

            QPushButton {{
                background-color: {COLORS['secondary']};
                color: {COLORS['text']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 6px;
                padding: 8px 14px;
                min-height: 24px;
                font-size: 14px;
                font-weight: 600;
            }}

            QPushButton:hover:!disabled {{
                background-color: {COLORS['panel_header']};
                color: {COLORS['text']};
            }}

            QPushButton:pressed {{
                background-color: {COLORS['panel_header']};
                color: {COLORS['text']};
            }}

            QPushButton:disabled {{
                color: {COLORS['muted']};
                background-color: {COLORS['secondary']};
                border-color: transparent;
            }}

            QPushButton[canRole="primary"] {{
                background-color: {COLORS['primary']};
                color: #FFFFFF;
                border: 1px solid {COLORS['primary']};
            }}
            QPushButton[canRole="success"] {{
                background-color: {COLORS['success']};
                color: {uds_success_text};
                border: 1px solid {COLORS['success']};
            }}
            QPushButton[canRole="warning"] {{
                background-color: {COLORS['warning']};
                color: #172033;
                border: 1px solid {COLORS['warning']};
            }}
            QPushButton[canRole="danger"] {{
                background-color: #DC2626;
                color: #FFFFFF;
                border: 1px solid #DC2626;
            }}

            QLabel[canStatus="success"],
            QLabel[canStatus="warning"],
            QLabel[canStatus="danger"],
            QLabel[canStatus="info"] {{
                border-radius: 9px;
                padding: 3px 9px;
                font-weight: 700;
            }}
            QLabel[canStatus="success"] {{
                background-color: #14532D;
                color: #FFFFFF;
                border: 1px solid #22C55E;
            }}
            QLabel[canStatus="warning"] {{
                background-color: #78350F;
                color: #FFFFFF;
                border: 1px solid #F59E0B;
            }}
            QLabel[canStatus="danger"] {{
                background-color: #7F1D1D;
                color: #FFFFFF;
                border: 1px solid #EF4444;
            }}
            QLabel[canStatus="info"] {{
                background-color: #1E3A5F;
                color: #FFFFFF;
                border: 1px solid {COLORS['primary']};
            }}

            QPushButton:focus {{
                border: 1px solid {COLORS['panel_header']};
            }}

            {warning_role_styles}

            QLineEdit {{
                background-color: {COLORS['header']};
                color: {COLORS['text']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 6px;
                padding: 9px 16px;
                min-height: 32px;
                selection-background-color: {COLORS['panel_header']};
            }}

            QLineEdit:focus {{
                border: 1px solid {COLORS['panel_header']};
            }}

            QSpinBox, QDoubleSpinBox {{
                background-color: {COLORS['header']};
                color: {COLORS['text']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 6px;
                padding: 7px 28px 7px 12px;
                min-height: 32px;
                selection-background-color: {COLORS['panel_header']};
            }}

            QSpinBox:focus, QDoubleSpinBox:focus {{
                border: 1px solid {COLORS['panel_header']};
            }}

            QSpinBox QLineEdit, QDoubleSpinBox QLineEdit {{
                background: transparent;
                border: none;
                border-radius: 0px;
                padding: 0px;
                margin: 0px;
            }}

            QSpinBox::up-button, QDoubleSpinBox::up-button {{
                subcontrol-origin: border;
                subcontrol-position: top right;
                width: 20px;
                border: none;
                background-color: transparent;
                margin: 1px;
            }}

            QSpinBox::down-button, QDoubleSpinBox::down-button {{
                subcontrol-origin: border;
                subcontrol-position: bottom right;
                width: 20px;
                border: none;
                background-color: transparent;
                margin: 1px;
            }}

            QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
            QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
                background-color: {COLORS['secondary']};
            }}

            QComboBox {{
                combobox-popup: 0;
                background-color: {COLORS['header']};
                color: {COLORS['text']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 6px;
                padding: 7px 32px 7px 12px;
                min-height: 30px;
            }}

            QComboBox:hover {{
                border: 1px solid {COLORS['panel_header']};
            }}

            QComboBox:focus {{
                border: 1px solid {COLORS['panel_header']};
            }}

            QComboBox::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 26px;
                border: none;
                background-color: transparent;
                margin: 1px;
            }}

            QComboBox::down-arrow {{
                width: 10px;
                height: 10px;
            }}

            QComboBox QAbstractItemView QScrollBar:vertical {{
                width: 6px;
                margin: 0px;
            }}

            QComboBox QAbstractItemView QScrollBar:horizontal {{
                height: 6px;
                margin: 0px;
            }}

            QComboBox QAbstractItemView {{
                background-color: {COLORS['panel']};
                color: {COLORS['text']};
                border: 1px solid {COLORS['secondary']};
                selection-background-color: {COLORS['panel_header']};
                selection-color: {COLORS['text']};
                padding: 0px;
                outline: none;
            }}

            QComboBox QAbstractItemView::item {{
                background-color: {COLORS['panel']};
                color: {COLORS['text']};
                padding: 7px 10px;
                border: none;
            }}

            QComboBox QAbstractItemView::item:hover,
            QComboBox QAbstractItemView::item:selected {{
                background-color: {COLORS['panel_header']};
                color: {COLORS['text']};
                border: none;
            }}

            QPlainTextEdit {{
                background-color: {COLORS['header']};
                color: {COLORS['text']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 6px;
                padding: 9px 12px;
                selection-background-color: {COLORS['panel_header']};
            }}

            QPlainTextEdit:focus {{
                border-color: {COLORS['panel_header']};
            }}

            QGroupBox {{
                background-color: {COLORS['panel']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 8px;
                margin-top: 14px;
                padding: 14px 12px 12px 12px;
                font-weight: 600;
            }}

            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 6px;
                color: {COLORS['text']};
            }}

            QTabWidget::pane {{
                background-color: {COLORS['background']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 7px;
                top: -1px;
            }}

            QTabBar::tab {{
                background-color: {COLORS['header']};
                color: {COLORS['muted']};
                padding: 8px 7px;
                margin-right: 2px;
                min-width: 0px;
                min-height: 22px;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
            }}

            QTabBar::tab:selected {{
                background-color: {COLORS['panel_header']};
                color: {COLORS['text']};
                font-weight: 700;
            }}

            QTabBar::tab:hover:!selected {{
                background-color: {COLORS['secondary']};
                color: {COLORS['text']};
            }}

            /* UDS CARD CONTROLS */
            QFrame#udsCard QPushButton {{
                border-radius: 8px;
                padding: 9px 16px;
                min-height: 28px;
                font-size: 13px;
                font-weight: 600;
            }}

            QFrame#udsCard QPushButton:hover:!disabled {{
                background-color: {COLORS['panel_header']};
                color: {COLORS['text']};
                border-color: {COLORS['panel_header']};
            }}

            QFrame#udsCard QPushButton:pressed {{
                background-color: {COLORS['panel_header']};
                border-color: {COLORS['panel_header']};
            }}

            QFrame#udsCard QLineEdit {{
                border-radius: 8px;
                padding: 8px 12px;
                min-height: 32px;
            }}

            QFrame#udsCard QComboBox {{
                border-radius: 8px;
                padding: 8px 32px 8px 12px;
                min-height: 30px;
            }}

            QFrame#udsCard QSpinBox,
            QFrame#udsCard QDoubleSpinBox {{
                border-radius: 8px;
                padding: 8px 28px 8px 12px;
                min-height: 32px;
            }}

            QFrame#udsCard QPlainTextEdit {{
                border-radius: 8px;
                padding: 10px 12px;
            }}

            QFrame#udsCard QTableWidget {{
                border-radius: 8px;
                padding: 3px;
            }}

            QFrame#udsSectionHeader {{
                background-color: {COLORS['panel_header']};
                border: 1px solid {COLORS['secondary']};
                border-left: 3px solid {COLORS['panel_header']};
                border-radius: 8px;
            }}

            QFrame#udsSectionHeader QLabel {{
                background-color: transparent;
                border: none;
            }}

            QFrame#udsSectionHeader QLabel#sectionTitle {{
                color: {COLORS['text']};
                font-size: 14px;
                font-weight: 700;
                padding: 0px;
            }}

            QFrame#udsCard {{
                background-color: {COLORS['panel']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 11px;
            }}


            QLabel#udsMemoryResult {{
                color: {COLORS['text']};
                background-color: {COLORS['header']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 7px;
                padding: 10px 12px;
                font-family: "Menlo", "Monospace";
                font-size: 12px;
                font-weight: 600;
            }}

            QLabel#udsDynamicResult {{
                color: {COLORS['text']};
                background-color: {COLORS['header']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 7px;
                padding: 10px 12px;
                font-family: "Menlo", "Monospace";
                font-size: 12px;
                font-weight: 600;
            }}

            QComboBox#udsWriteDidCombo,
            QLineEdit#udsWriteDidInput {{
                min-height: 20px;
                padding: 8px 10px;
                border: 1px solid {COLORS['secondary']};
                border-radius: 7px;
                background-color: {COLORS['header']};
                color: {COLORS['text']};
                font-size: 12px;
            }}

            QComboBox#udsWriteDidCombo:focus,
            QLineEdit#udsWriteDidInput:focus {{
                border: 1px solid {COLORS['success']};
            }}

            QPushButton#udsWriteDidButton {{
                color: {uds_success_text};
                background-color: {COLORS['success']};
                border: 1px solid {COLORS['success']};
                border-radius: 7px;
                padding: 8px 16px;
                font-weight: 700;
            }}

            QPushButton#udsWriteDidButton:hover {{
                background-color: {COLORS['panel_header']};
                border-color: {COLORS['panel_header']};
                color: {COLORS['text']};
            }}

            QPushButton#udsWriteDidButton:pressed {{
                background-color: {COLORS['secondary']};
            }}

            QPushButton#udsWriteDidButton:disabled {{
                color: {COLORS['muted']};
                background-color: {COLORS['header']};
                border-color: {COLORS['secondary']};
            }}

            QPushButton#udsRequestSeedButton {{
                color: #ffffff;
                background-color: #2563eb;
                border: 1px solid #1d4ed8;
                border-radius: 7px;
                padding: 8px 14px;
                font-weight: 700;
            }}

            QPushButton#udsRequestSeedButton:hover {{
                background-color: #1d4ed8;
            }}

            QPushButton#udsRequestSeedButton:pressed {{
                background-color: #1e40af;
            }}

            QPushButton#udsSendKeyButton {{
                color: {uds_success_text};
                background-color: {COLORS['success']};
                border: 1px solid {COLORS['success']};
                border-radius: 7px;
                padding: 8px 14px;
                font-weight: 700;
            }}

            QPushButton#udsSendKeyButton:hover {{
                background-color: {COLORS['panel_header']};
                color: {COLORS['text']};
            }}

            QLabel#udsSecurityLocked {{
                color: {COLORS['warning']};
                background-color: {COLORS['header']};
                border: 1px solid {COLORS['warning']};
                border-radius: 7px;
                padding: 7px 12px;
                font-weight: 700;
            }}

            QLabel#udsSecurityUnlocked {{
                color: {COLORS['success']};
                background-color: {COLORS['header']};
                border: 1px solid {COLORS['success']};
                border-radius: 7px;
                padding: 7px 12px;
                font-weight: 700;
            }}

            QLabel#udsEcuDataValue {{
                color: {COLORS['text']};
                background-color: {COLORS['header']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 7px;
                padding: 9px 12px;
                font-family: "Menlo", "Monospace";
                font-size: 12px;
                font-weight: 600;
            }}

            QLabel#udsTesterActive {{
                color: {COLORS['success']};
                font-weight: 700;
                padding: 5px 10px;
                background-color: {COLORS['header']};
                border-radius: 6px;
            }}

            QLabel#udsTesterOff {{
                color: {COLORS['muted']};
                font-weight: 600;
                padding: 5px 10px;
                background-color: {COLORS['header']};
                border-radius: 6px;
            }}

            QPushButton#udsResetButton {{
                color: #ffffff;
                background-color: #b91c1c;
                border: 1px solid #991b1b;
                border-radius: 7px;
                padding: 8px 16px;
                font-weight: 700;
            }}

            QPushButton#udsResetButton:hover {{
                background-color: #dc2626;
                border-color: #b91c1c;
            }}

            QPushButton#udsResetButton:pressed {{
                background-color: #991b1b;
            }}

            QPushButton#udsResetButton:disabled {{
                color: {COLORS['muted']};
                background-color: {COLORS['header']};
                border-color: {COLORS['secondary']};
            }}

            QLabel#udsInfoValue {{
                color: {COLORS['text']};
                font-weight: 700;
                padding: 4px 9px;
                background-color: {COLORS['header']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 6px;
            }}

            QLabel#udsRoutineRunning {{
                color: {COLORS['warning']};
                font-weight: 700;
                padding: 5px 10px;
                background-color: {COLORS['header']};
                border-radius: 6px;
            }}

            QLabel#udsRoutineStopped {{
                color: {COLORS['muted']};
                font-weight: 600;
                padding: 5px 10px;
                background-color: {COLORS['header']};
                border-radius: 6px;
            }}

            QLabel#udsRoutineIdle {{
                color: {COLORS['muted']};
                font-weight: 600;
                padding: 5px 10px;
                background-color: {COLORS['header']};
                border-radius: 6px;
            }}

            QLabel#udsRoutineUnknown {{
                color: {COLORS['muted']};
                font-weight: 600;
                padding: 5px 10px;
                background-color: {COLORS['header']};
                border-radius: 6px;
            }}

            QLabel#udsStatusEnabled {{
                color: {COLORS['success']};
                font-weight: 700;
                padding: 4px 9px;
                background-color: {COLORS['header']};
                border-radius: 6px;
            }}

            QLabel#udsStatusDisabled {{
                color: {COLORS['muted']};
                font-weight: 600;
                padding: 4px 9px;
                background-color: {COLORS['header']};
                border-radius: 6px;
            }}

            QLabel#udsStatusUnknown {{
                color: {COLORS['warning']};
                font-weight: 600;
                padding: 4px 9px;
                background-color: {COLORS['header']};
                border-radius: 6px;
            }}

            QFrame#udsCard:hover {{
                border-color: {COLORS['panel_header']};
            }}

            QFrame#statCard, QFrame#infoPanel {{
                background-color: {COLORS['header']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 9px;
            }}

            QLabel#statTitle {{
                color: {COLORS['muted']};
                font-size: 12px;
                font-weight: 700;
                padding: 0px;
                background: transparent;
                border: none;
            }}

            QFrame#statCard {{
                border-radius: 12px;
            }}

            QFrame#statCard:hover {{
                border-color: {COLORS['panel_header']};
            }}

            QFrame#statCard[statType="receive"] {{
                border-left: 4px solid #3B82F6;
            }}
            QFrame#statCard[statType="transmit"] {{
                border-left: 4px solid #22C55E;
            }}
            QFrame#statCard[statType="error"] {{
                border-left: 4px solid #F59E0B;
            }}

            QFrame#statIconContainer[statType="receive"] {{
                background-color: rgba(59, 130, 246, 28);
                border: 1px solid rgba(59, 130, 246, 110);
            }}
            QFrame#statIconContainer[statType="transmit"] {{
                background-color: rgba(34, 197, 94, 28);
                border: 1px solid rgba(34, 197, 94, 110);
            }}
            QFrame#statIconContainer[statType="error"] {{
                background-color: rgba(245, 158, 11, 28);
                border: 1px solid rgba(245, 158, 11, 110);
            }}

            QFrame#statIconContainer {{
                background-color: {COLORS['panel_header']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 12px;
            }}

            QLabel#statIcon {{
                background-color: transparent;
                padding: 0px;
            }}

            QTableWidget, QTableView {{
                background-color: {COLORS['header']};
                alternate-background-color: {COLORS['panel']};
                color: {COLORS['text']};
                gridline-color: {COLORS['secondary']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 6px;
                selection-background-color: {COLORS['panel_header']};
                selection-color: {COLORS['text']};
                padding: 2px;
            }}

            QTableWidget::item, QTableView::item {{
                padding: 7px 8px;
                border: none;
                outline: none;
            }}

            QTableWidget::item:focus, QTableView::item:focus {{
                outline: none;
                border: none;
            }}

            QTableWidget::item:selected, QTableView::item:selected {{
                background-color: {COLORS['panel_header']};
                color: {COLORS['text']};
            }}

            QHeaderView::section {{
                background-color: {COLORS['panel_header']};
                color: {COLORS['text']};
                font-size: 13px;
                font-weight: 700;
                padding: 10px 8px;
                border: none;
                border-bottom: 1px solid {COLORS['secondary']};
            }}

            /* CAN Monitor - unified field typography */
            QLineEdit#canMonitorCanIdInput,
            QLineEdit#canMonitorMaskInput,
            QComboBox#canMonitorFrameType {{
                font-family: Menlo, monospace;
                font-size: 14px;
            }}

            /* Remove the opaque background behind the filter checkbox */
            QCheckBox#canMonitorFilterEnabled {{
                background-color: transparent;
                border: none;
            }}

            QCheckBox, QRadioButton {{
                spacing: 8px;
                padding: 4px;
            }}

            QScrollBar:vertical {{
                background-color: {COLORS['background']};
                width: 11px;
                margin: 2px;
                border-radius: 5px;
            }}

            QScrollBar::handle:vertical {{
                background-color: {COLORS['secondary']};
                min-height: 28px;
                border-radius: 5px;
            }}

            QScrollBar::handle:vertical:hover {{
                background-color: {COLORS['panel_header']};
            }}

            QScrollBar:horizontal {{
                background-color: {COLORS['background']};
                height: 11px;
                margin: 2px;
                border-radius: 5px;
            }}

            QScrollBar::handle:horizontal {{
                background-color: {COLORS['secondary']};
                min-width: 28px;
                border-radius: 5px;
            }}

            QScrollBar::handle:horizontal:hover {{
                background-color: {COLORS['panel_header']};
            }}

            QScrollBar::add-line, QScrollBar::sub-line {{
                width: 0px;
                height: 0px;
            }}

            QToolTip {{
                background-color: {COLORS['panel_header']};
                color: {COLORS['text']};
                border: 1px solid {COLORS['secondary']};
                padding: 5px 8px;
            }}
        """)

    # SAFE APPLICATION SHUTDOWN
    # --------------------------------------------------

        for table in self.findChildren(QTableWidget):
            table.setItemDelegate(NoFocusDelegate(table))

    def closeEvent(self, event):
        self._closing = True
        self.connection_timer.stop()
        self.ecu_refresh_timer.stop()

        self._disconnecting = False

        if self.ecu_adapter is not None:
            try:
                self.ecu_adapter.stop()
            except Exception as error:
                self._closing = False
                self.connection_timer.start()
                self.ecu_refresh_timer.start()

                QMessageBox.warning(
                    self,
                    "ECU Simulator",
                    f"Could not stop ECU adapter:\n{error}"
                )

                event.ignore()
                return

            self.ecu_adapter = None

        receiver = self.can_monitor.can_receiver

        if receiver is not None and receiver.isRunning():
            try:
                if not receiver.stop():
                    self._closing = False
                    self.connection_timer.start()
                    self.ecu_refresh_timer.start()

                    QMessageBox.warning(
                        self,
                        "CAN Receiver",
                        "Receiver could not be stopped. "
                        "Application remains open."
                    )

                    event.ignore()
                    return

            except Exception as error:
                self._closing = False
                self.connection_timer.start()
                self.ecu_refresh_timer.start()

                QMessageBox.warning(
                    self,
                    "CAN Receiver",
                    f"Could not stop CAN receiver:\n{error}"
                )

                event.ignore()
                return

        self.can_manager.set_receiver(None)

        if self.can_manager.connected:
            self.can_manager.disconnect()

        self.save_dashboard_preferences()
        event.accept()
