
from pathlib import Path
import platform
import json
import can

from PySide6.QtCore import QTimer, QTime, QSettings, Qt, QSize
from PySide6.QtGui import QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer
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
        self.errors_count = 0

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

        self.setup_ui()
        self.apply_theme()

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
        can_config_layout = QHBoxLayout(can_config)

        self.can_mode_selector = QComboBox()
        self.can_mode_selector.addItems(["Virtual CAN", "Real CAN"])

        self.hardware_interface_selector = QComboBox()

        interfaces = sorted(
            interface
            for interface in getattr(can, "VALID_INTERFACES", ())
            if interface not in ("virtual", "udp_multicast")
        )

        self.hardware_interface_selector.addItems(interfaces)

        self.detected_adapter_selector = QComboBox()
        self.detected_adapter_selector.addItem("No scan performed")

        self.scan_adapters_button = QPushButton("Scan Adapters")
        self.scan_adapters_button.clicked.connect(
            self.scan_can_adapters
        )

        self.detected_adapter_selector.currentIndexChanged.connect(
            self.select_detected_adapter
        )

        self.channel_input = QLineEdit()
        self.channel_input.setPlaceholderText(
            "Hardware channel (e.g. can0)"
        )

        self.bitrate_spin = QSpinBox()
        self.bitrate_spin.setRange(10000, 1000000)
        self.bitrate_spin.setSingleStep(50000)
        self.bitrate_spin.setValue(500000)

        self.backend_options_input = QLineEdit()
        self.backend_options_input.setPlaceholderText(
            'Backend options JSON (e.g. {"fd": true})'
        )
        self.backend_options_input.setToolTip(
            'Optional python-can backend parameters as JSON. '
            'Examples: {"fd": true} or {"serial": "/dev/ttyUSB0"}'
        )

        can_config_layout.addWidget(QLabel("Mode:"))
        can_config_layout.addWidget(self.can_mode_selector)
        can_config_layout.addWidget(QLabel("Backend:"))
        can_config_layout.addWidget(
            self.hardware_interface_selector
        )
        can_config_layout.addWidget(QLabel("Detected:"))
        can_config_layout.addWidget(self.detected_adapter_selector)
        can_config_layout.addWidget(self.scan_adapters_button)
        can_config_layout.addWidget(QLabel("Channel:"))
        can_config_layout.addWidget(self.channel_input)
        can_config_layout.addWidget(QLabel("Bitrate:"))
        can_config_layout.addWidget(self.bitrate_spin)
        can_config_layout.addWidget(self.backend_options_input)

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

        connection_layout.addWidget(self.interface_label)
        connection_layout.addWidget(self.channel_label)
        connection_layout.addWidget(self.bitrate_label)
        connection_layout.addStretch()

        main_layout.addWidget(connection_bar)

        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideNone)
        self.tabs.setIconSize(QSize(18, 18))

        self.tabs.addTab(
            self.create_dashboard(),
            self.get_icon("dashboard"),
            "Dashboard"
        )

        self.can_monitor = CANMonitor(
            receiver_callback=self.can_manager.set_receiver
        )

        self.can_monitor.counters_updated.connect(
            self.update_dashboard_can_counters
        )
        self.can_monitor.error_reported.connect(
            self.update_dashboard_errors
        )
        self.can_monitor.dashboard_message.connect(
            lambda message: self.add_dashboard_traffic(message, "RX")
        )

        can_monitor_scroll = QScrollArea()
        can_monitor_scroll.setWidgetResizable(True)
        can_monitor_scroll.setFrameShape(QFrame.Shape.NoFrame)

        can_monitor_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        can_monitor_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        can_monitor_scroll.setWidget(self.can_monitor)

        self.tabs.addTab(
            can_monitor_scroll,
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
            self.hardware_interface_selector.setCurrentText(interface)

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

            self.interface_label.setText(
                f"Interface: {interface}"
            )
            self.channel_label.setText(
                f"Channel: {channel}"
            )
            self.bitrate_label.setText(
                "Bitrate: Virtual" if bitrate is None
                else f"Bitrate: {bitrate}"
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

        interface = self.can_manager.interface or "virtual"
        channel = self.can_manager.channel or "can_test"

        can_status = (
            f"CAN interface: Connected ({interface} / {channel})"
            if connected else "CAN interface: Not connected"
        )

        self.system_status_label.setText(
            "Application initialized\n"
            f"{can_status}\n"
            "UDS: Ready"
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
            interface = self.hardware_interface_selector.currentText()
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

            if receiver is None or not receiver.isRunning():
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

    def add_dashboard_traffic(self, message, direction):
        from PySide6.QtWidgets import QTableWidgetItem

        table = self.traffic_table
        if table.rowCount() >= 1000:
            table.removeRow(0)

        row = table.rowCount()
        table.insertRow(row)

        values = [
            f"{message.timestamp:.3f}",
            f"{message.arbitration_id:08X}",
            str(message.dlc),
            message.data.hex(" ").upper(),
            direction,
        ]

        for column, value in enumerate(values):
            table.setItem(row, column, QTableWidgetItem(value))

        table.scrollToBottom()

    def update_dashboard_can_counters(self, received, displayed):
        self.frames_card.value_label.setText(str(received))

    def update_dashboard_transmitted(self, message):
        self.transmitted_count += 1
        self.transmitted_card.value_label.setText(
            str(self.transmitted_count)
        )
        self.add_dashboard_traffic(message, "TX")

    def update_dashboard_errors(self, message):
        self.errors_count += 1
        self.errors_card.value_label.setText(
            str(self.errors_count)
        )

    def create_dashboard(self):
        page = QWidget()

        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        heading = QLabel("System Dashboard")
        heading.setObjectName("sectionTitle")

        layout.addWidget(heading)

        summary_layout = QHBoxLayout()
        summary_layout.setSpacing(14)

        self.frames_card = self.create_stat_card(
            "Received Frames",
            "0",
            "receive"
        )

        self.transmitted_card = self.create_stat_card(
            "Transmitted Frames",
            "0",
            "transmit"
        )

        self.errors_card = self.create_stat_card(
            "Errors",
            "0",
            "error"
        )

        summary_layout.addWidget(self.frames_card)
        summary_layout.addWidget(self.transmitted_card)
        summary_layout.addWidget(self.errors_card)

        layout.addLayout(summary_layout)

        traffic_title = QLabel("Recent CAN Traffic")
        traffic_title.setObjectName("sectionTitle")

        layout.addWidget(traffic_title)

        self.traffic_table = QTableWidget(0, 5)

        self.traffic_table.setHorizontalHeaderLabels([
            "Timestamp",
            "CAN ID",
            "DLC",
            "Data",
            "Direction",
        ])

        self.traffic_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )

        self.traffic_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )

        layout.addWidget(self.traffic_table)

        bottom_layout = QHBoxLayout()
        bottom_layout.setSpacing(14)

        system_panel = self.create_info_panel(
            "System Status",
            "Application initialized\n"
            "CAN interface: Not connected\n"
            "UDS: Ready",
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

        return page

    # --------------------------------------------------
    # DASHBOARD COMPONENTS
    # --------------------------------------------------

    def create_stat_card(self, title, value, icon_name):
        card = QFrame()
        card.setObjectName("statCard")
        card.setMinimumHeight(96)

        card_layout = QHBoxLayout(card)
        card_layout.setContentsMargins(16, 12, 16, 12)
        card_layout.setSpacing(14)

        icon_container = QFrame()
        icon_container.setObjectName("statIconContainer")
        icon_container.setFixedSize(48, 48)

        icon_layout = QVBoxLayout(icon_container)
        icon_layout.setContentsMargins(0, 0, 0, 0)

        icon_label = QLabel()
        icon_label.setObjectName("statIcon")
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setPixmap(self.get_icon(icon_name).pixmap(28, 28))
        icon_layout.addWidget(icon_label)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(4)

        title_label = QLabel(title)
        title_label.setObjectName("statTitle")

        value_label = QLabel(value)
        value_label.setObjectName("statValue")

        text_layout.addWidget(title_label)
        text_layout.addWidget(value_label)

        card_layout.addWidget(icon_container)
        card_layout.addLayout(text_layout)
        card_layout.addStretch()

        card.value_label = value_label

        return card

    def create_info_panel(self, title, content):
        panel = QFrame()
        panel.setObjectName("infoPanel")

        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(8)

        heading = QLabel(title)
        heading.setObjectName("panelTitle")

        text = QLabel(content)
        text.setObjectName("panelContent")

        panel_layout.addWidget(heading)
        panel_layout.addWidget(text)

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

    def apply_styles(self):
        COLORS = self.theme_colors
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

            QPushButton:focus {{
                border: 1px solid {COLORS['panel_header']};
            }}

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
                padding: 11px 16px;
                margin-right: 4px;
                min-width: 105px;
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

        event.accept()
