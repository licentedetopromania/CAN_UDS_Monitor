
from PySide6.QtCore import QTimer, Qt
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
)

from gui.can_monitor import CANMonitor
from gui.can_transmit import CANTransmit
from gui.uds_diagnostics import UDSDiagnostics

from can_module.can_manager import CANManager

from ecu.ecu_simulator import ECUSimulator
from ecu.ecu_can_adapter import ECUCANAdapter


class MainWindow(QMainWindow):

    def __init__(self):
        super().__init__()

        self.can_manager = CANManager()
        self.can_transmit = CANTransmit(self.can_manager)

        self.ecu_simulator = ECUSimulator()
        self.ecu_adapter = None

        self.uds_diagnostics = UDSDiagnostics(
            self.can_manager
        )

        self._disconnecting = False
        self._closing = False

        self.setWindowTitle(
            f"{APP_NAME} - v{APP_VERSION}"
        )

        self.resize(WINDOW_WIDTH, WINDOW_HEIGHT)
        self.setMinimumSize(950, 650)

        self.setup_ui()
        self.apply_styles()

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
        self.ecu_refresh_timer.start()

    # --------------------------------------------------
    # USER INTERFACE
    # --------------------------------------------------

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
        header_layout.addWidget(self.connection_status)
        header_layout.addWidget(self.connect_button)
        header_layout.addWidget(self.disconnect_button)

        main_layout.addWidget(header)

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

        self.tabs.addTab(
            self.create_dashboard(),
            "Dashboard"
        )

        self.can_monitor = CANMonitor()

        self.tabs.addTab(
            self.can_monitor,
            "CAN Monitor"
        )

        self.tabs.addTab(
            self.can_transmit,
            "CAN Transmit"
        )

        self.tabs.addTab(
            self.uds_diagnostics,
            "UDS Diagnostics"
        )

        self.tabs.addTab(
            self.create_ecu_simulator_page(),
            "ECU Simulator"
        )

        self.tabs.addTab(
            self.create_placeholder("Logs & Export"),
            "Logs & Export"
        )

        main_layout.addWidget(self.tabs)

        footer = QLabel(
            f"{APP_NAME} | Version {APP_VERSION} | macOS"
        )
        footer.setObjectName("footer")

        main_layout.addWidget(footer)

        self.connect_button.clicked.connect(
            self.connect_can
        )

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
            widget.setMinimumWidth(160)
            widget.setMinimumHeight(38)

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

        self.add_dtc_button = QPushButton("Add DTC")
        self.add_dtc_button.setMinimumWidth(110)
        self.add_dtc_button.setMinimumHeight(36)
        self.add_dtc_button.clicked.connect(self.add_ecu_dtc)

        dtc_input_layout.addWidget(self.dtc_code_input, 1)
        dtc_input_layout.addWidget(self.dtc_status_input)
        dtc_input_layout.addWidget(self.add_dtc_button)

        dtc_layout.addLayout(dtc_input_layout)

        self.dtc_table = QTableWidget(0, 2)
        self.dtc_table.setHorizontalHeaderLabels([
            "DTC Code",
            "Status",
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
    # ECU SIMULATOR ACTIONS
    # --------------------------------------------------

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

        if self.can_manager.connected and adapter_running:
            self.ecu_connection_label.setText(
                "● ECU Connected"
            )
            self.ecu_connection_label.setStyleSheet(
                f"color: {COLORS['success']}; font-weight: bold;"
            )
        else:
            self.ecu_connection_label.setText(
                "● ECU Offline"
            )
            self.ecu_connection_label.setStyleSheet(
                f"color: {COLORS['warning']}; font-weight: bold;"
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

        # Refresh DTC table without losing selection
        selected_codes = set()

        for index in self.dtc_table.selectionModel().selectedRows():
            item = self.dtc_table.item(index.row(), 0)

            if item is not None:
                selected_codes.add(item.text())

        dtcs = self.ecu_simulator.dtc_manager.get_dtcs()

        self.dtc_table.setRowCount(0)

        for dtc in dtcs:
            row = self.dtc_table.rowCount()
            self.dtc_table.insertRow(row)

            code = f"{dtc['code']:06X}"

            code_item = QTableWidgetItem(code)
            status_item = QTableWidgetItem(
                f"0x{dtc['status']:02X}"
            )

            self.dtc_table.setItem(row, 0, code_item)
            self.dtc_table.setItem(row, 1, status_item)

            if code in selected_codes:
                self.dtc_table.selectRow(row)

    # --------------------------------------------------
    # CONNECTION STATE
    # --------------------------------------------------

    def update_connection_ui(self, connected):
        if connected:
            self.connection_status.setText(
                "● Connected"
            )
            self.connection_status.setObjectName(
                "statusConnected"
            )
            self.connection_status.setStyleSheet(
                f"color: {COLORS['success']}; font-weight: bold;"
            )

            self.interface_label.setText(
                "Interface: Virtual"
            )
            self.channel_label.setText(
                "Channel: can_test"
            )
            self.bitrate_label.setText(
                "Bitrate: Virtual"
            )

        else:
            self.connection_status.setText(
                "● Disconnected"
            )
            self.connection_status.setObjectName(
                "statusDisconnected"
            )
            self.connection_status.setStyleSheet(
                f"color: {COLORS['warning']}; font-weight: bold;"
            )

            self.interface_label.setText(
                "Interface: Not configured"
            )
            self.channel_label.setText(
                "Channel: —"
            )
            self.bitrate_label.setText(
                "Bitrate: —"
            )

        self.connect_button.setEnabled(not connected)
        self.disconnect_button.setEnabled(connected)

        self.uds_diagnostics.set_controls_enabled(
            connected
        )

        self.refresh_ecu_page()

    # --------------------------------------------------
    # CAN CONNECTION
    # --------------------------------------------------

    def connect_can(self):
        if self.can_manager.connected:
            return

        success = self.can_manager.connect_virtual(
            channel="can_test"
        )

        if not success:
            QMessageBox.critical(
                self,
                "CAN Connection Error",
                "Could not connect to the virtual CAN bus."
            )
            return

        try:
            self.can_monitor.start_receiver(
                self.can_manager.bus
            )

            receiver = self.can_monitor.can_receiver

            if receiver is None or not receiver.isRunning():
                raise RuntimeError(
                    "CAN Receiver did not start correctly."
                )

            self.can_manager.set_receiver(receiver)

            self.ecu_adapter = ECUCANAdapter(
                simulator=self.ecu_simulator,
                channel="can_test"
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
            self.handle_connection_failure(
                "CAN Receiver stopped unexpectedly."
            )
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

    def create_dashboard(self):
        page = QWidget()

        layout = QVBoxLayout(page)
        layout.setSpacing(12)

        heading = QLabel("System Dashboard")
        heading.setObjectName("sectionTitle")

        layout.addWidget(heading)

        summary_layout = QHBoxLayout()

        self.frames_card = self.create_stat_card(
            "Received Frames",
            "0"
        )

        self.transmitted_card = self.create_stat_card(
            "Transmitted Frames",
            "0"
        )

        self.errors_card = self.create_stat_card(
            "Errors",
            "0"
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

        system_panel = self.create_info_panel(
            "System Status",
            "Application initialized\n"
            "CAN interface: Not connected\n"
            "UDS: Ready",
        )

        ecu_panel = self.create_info_panel(
            "Active ECU",
            "Address: 0x7E0\n"
            "Response ID: 0x7E8\n"
            "Status: Not connected",
        )

        bottom_layout.addWidget(system_panel)
        bottom_layout.addWidget(ecu_panel)

        layout.addLayout(bottom_layout)

        return page

    # --------------------------------------------------
    # DASHBOARD COMPONENTS
    # --------------------------------------------------

    def create_stat_card(self, title, value):
        card = QFrame()
        card.setObjectName("statCard")

        card_layout = QVBoxLayout(card)

        title_label = QLabel(title)
        title_label.setObjectName("statTitle")

        value_label = QLabel(value)
        value_label.setObjectName("statValue")

        card_layout.addWidget(title_label)
        card_layout.addWidget(value_label)

        return card

    def create_info_panel(self, title, content):
        panel = QFrame()
        panel.setObjectName("infoPanel")

        panel_layout = QVBoxLayout(panel)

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

    def apply_styles(self):
        self.setStyleSheet(f"""

            QMainWindow, QWidget {{
                background-color: {COLORS['background']};
                color: {COLORS['text']};
                font-family: Arial;
                font-size: 13px;
            }}

            QFrame {{
                background-color: {COLORS['panel']};
                border-radius: 8px;
            }}

            QLabel#appTitle {{
                font-size: 23px;
                font-weight: bold;
            }}

            QLabel#sectionTitle {{
                font-size: 18px;
                font-weight: bold;
                padding: 6px;
            }}

            QLabel#statusDisconnected {{
                color: {COLORS['warning']};
                font-weight: bold;
            }}

            QLabel#statusConnected {{
                color: {COLORS['success']};
                font-weight: bold;
            }}

            QPushButton {{
                background-color: {COLORS['secondary']};
                color: {COLORS['text']};
                border: none;
                border-radius: 5px;
                padding: 10px 16px;
                min-height: 20px;
                font-family: Arial;
                font-size: 14px;
                font-weight: 600;
            }}

            QPushButton:disabled {{
                color: #8290a3;
                background-color: #263448;
            }}

            QPushButton:hover:!disabled {{
                background-color: {COLORS['primary']};
            }}

            QGroupBox {{
                border: 1px solid {COLORS['secondary']};
                border-radius: 6px;
                margin-top: 10px;
                padding: 12px;
                font-weight: bold;
            }}

            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px;
            }}

            QLineEdit, QSpinBox, QDoubleSpinBox {{
                background-color: {COLORS['header']};
                color: {COLORS['text']};
                border: 1px solid {COLORS['secondary']};
                border-radius: 4px;
                padding: 6px;
            }}

            QTabWidget::pane {{
                border: 1px solid {COLORS['secondary']};
                border-radius: 6px;
            }}

            QTabBar::tab {{
                background-color: {COLORS['header']};
                color: {COLORS['muted']};
                padding: 11px 17px;
                margin-right: 3px;
            }}

            QTabBar::tab:selected {{
                background-color: {COLORS['primary']};
                color: white;
            }}

            QFrame#statCard, QFrame#infoPanel {{
                background-color: {COLORS['header']};
                border: 1px solid {COLORS['secondary']};
                padding: 8px;
            }}

            QLabel#statTitle {{
                color: {COLORS['muted']};
            }}

            QLabel#statValue {{
                font-size: 25px;
                font-weight: bold;
                color: {COLORS['success']};
            }}

            QLabel#panelTitle {{
                font-size: 15px;
                font-weight: bold;
            }}

            QLabel#panelContent {{
                color: {COLORS['muted']};
            }}

            QTableWidget {{
                background-color: {COLORS['header']};
                alternate-background-color: {COLORS['panel']};
                gridline-color: {COLORS['secondary']};
                border: none;
            }}

            QHeaderView::section {{
                background-color: {COLORS['panel_header']};
                color: {COLORS['text']};
                padding: 8px;
                border: none;
            }}

            QLabel#footer {{
                color: {COLORS['muted']};
                padding: 4px;
            }}

        """)

    # --------------------------------------------------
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
