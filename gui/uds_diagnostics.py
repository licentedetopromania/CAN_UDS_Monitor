
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QComboBox,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QPlainTextEdit,
    QMessageBox,
    QScrollArea,
    QFrame,
    QSizePolicy,
    QLineEdit,
)

from uds.uds_manager import UDSManager
from uds.uds_services import UdsServices


class UDSDiagnostics(QWidget):
    """Interfață pentru diagnosticare UDS prin CAN."""

    SECURITY_KEY_MASK = 0xA5C39E71
    TESTER_PRESENT_INTERVAL_MS = 2000
    MONITOR_INTERVAL_MS = 500
    ROE_MONITOR_INTERVAL_MS = 100
    ROE_MAX_NOTIFICATIONS_PER_TICK = 20
    ECU_RESPONSE_TIMEOUT_SECONDS = 5

    ROUTINES = {
        0x0201: "ECU Self-Test",
        0x0202: "Engine System Test",
        0x0203: "Communication Test",
    }

    OUTPUTS = {
        0xF200: "Fuel Pump",
        0xF201: "Cooling Fan",
        0xF202: "Warning Lamp",
    }

    def __init__(self, can_manager, parent=None):
        super().__init__(parent)

        self.can_manager = can_manager
        self.uds = None
        self.security_seed = None

        self.active_session = None
        self.last_ecu_response_at = None

        self.rx_enabled = True
        self.tx_enabled = True
        self.communication_control_type = 0x00
        self.communication_type = 0x01
        self.communication_status_known = False

        self.routine_states = {
            routine_id: "Not started"
            for routine_id in self.ROUTINES
        }

        self.routine_results = {
            routine_id: None
            for routine_id in self.ROUTINES
        }

        self.output_states = {
            did: None
            for did in self.OUTPUTS
        }

        self.tester_present_timer = QTimer(self)
        self.tester_present_timer.setInterval(
            self.TESTER_PRESENT_INTERVAL_MS
        )
        self.tester_present_timer.timeout.connect(
            self.send_automatic_tester_present
        )

        self.monitor_timer = QTimer(self)
        self.monitor_timer.setInterval(
            self.MONITOR_INTERVAL_MS
        )
        self.monitor_timer.timeout.connect(
            self.update_monitor_status
        )

        # Monitorizare notificări Response On Event.
        # Notificările sunt citite din coada CANManager,
        # nu direct de pe magistrala CAN.
        self.roe_monitor_timer = QTimer(self)
        self.roe_monitor_timer.setInterval(
            self.ROE_MONITOR_INTERVAL_MS
        )
        self.roe_monitor_timer.timeout.connect(
            self.poll_roe_notifications
        )

        self.setup_ui()

        self.monitor_timer.start()
        self.roe_monitor_timer.start()

    # --------------------------------------------------
    # USER INTERFACE
    # --------------------------------------------------

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(0)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.scroll_area.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        content = QWidget()
        content.setMinimumWidth(0)

        layout = QVBoxLayout(content)
        layout.setContentsMargins(12, 10, 12, 14)
        layout.setSpacing(12)

        title = QLabel("UDS Diagnostics")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        # DIAGNOSTIC SESSION

        session_layout = QHBoxLayout()
        session_layout.setSpacing(10)
        session_layout.addWidget(QLabel("Diagnostic Session:"))

        self.session_combo = QComboBox()
        self.session_combo.addItem(
            "Default Session (0x01)", 0x01
        )
        self.session_combo.addItem(
            "Programming Session (0x02)", 0x02
        )
        self.session_combo.addItem(
            "Extended Session (0x03)", 0x03
        )

        self.session_button = QPushButton("Start Session")
        self.session_button.clicked.connect(self.change_session)

        session_layout.addWidget(self.session_combo)
        session_layout.addWidget(self.session_button)
        session_layout.addStretch()
        layout.addLayout(session_layout)

        # UDS SESSION MONITOR

        monitor_title = QLabel("UDS Session Monitor")
        monitor_title.setObjectName("sectionTitle")
        layout.addWidget(monitor_title)

        monitor_layout = QGridLayout()
        monitor_layout.setHorizontalSpacing(15)
        monitor_layout.setVerticalSpacing(8)

        monitor_layout.addWidget(QLabel("Active Session:"), 0, 0)

        self.active_session_label = QLabel("Unknown")
        monitor_layout.addWidget(
            self.active_session_label, 0, 1
        )

        monitor_layout.addWidget(
            QLabel("ECU Communication:"), 1, 0
        )

        self.ecu_communication_label = QLabel("Disconnected")
        monitor_layout.addWidget(
            self.ecu_communication_label, 1, 1
        )

        monitor_layout.addWidget(
            QLabel("Last ECU Response:"), 2, 0
        )

        self.last_response_label = QLabel("--")
        monitor_layout.addWidget(
            self.last_response_label, 2, 1
        )

        layout.addLayout(monitor_layout)

        # COMMUNICATION CONTROL

        communication_title = QLabel("Communication Control")
        communication_title.setObjectName("sectionTitle")
        layout.addWidget(communication_title)

        communication_layout = QGridLayout()
        communication_layout.setHorizontalSpacing(10)
        communication_layout.setVerticalSpacing(8)

        communication_layout.addWidget(
            QLabel("Control Type:"), 0, 0
        )

        self.communication_control_combo = QComboBox()
        self.communication_control_combo.addItem(
            "Enable Rx and Tx (0x00)", 0x00
        )
        self.communication_control_combo.addItem(
            "Enable Rx, Disable Tx (0x01)", 0x01
        )
        self.communication_control_combo.addItem(
            "Disable Rx, Enable Tx (0x02)", 0x02
        )
        self.communication_control_combo.addItem(
            "Disable Rx and Tx (0x03)", 0x03
        )

        communication_layout.addWidget(
            self.communication_control_combo, 0, 1
        )

        communication_layout.addWidget(
            QLabel("Communication Type:"), 1, 0
        )

        self.communication_type_combo = QComboBox()
        self.communication_type_combo.addItem(
            "Normal Communication (0x01)", 0x01
        )
        self.communication_type_combo.addItem(
            "Network Management (0x02)", 0x02
        )
        self.communication_type_combo.addItem(
            "Normal + Network Management (0x03)", 0x03
        )

        communication_layout.addWidget(
            self.communication_type_combo, 1, 1
        )

        self.communication_control_button = QPushButton(
            "Send Communication Control"
        )
        self.communication_control_button.clicked.connect(
            self.communication_control
        )

        communication_layout.addWidget(
            self.communication_control_button, 2, 0, 1, 2
        )
        layout.addLayout(communication_layout)

        # ECU COMMUNICATION STATUS

        status_title = QLabel("ECU Communication Status")
        status_title.setObjectName("sectionTitle")
        layout.addWidget(status_title)

        status_layout = QGridLayout()
        status_layout.setHorizontalSpacing(15)
        status_layout.setVerticalSpacing(8)

        status_layout.addWidget(QLabel("Rx Status:"), 0, 0)
        self.rx_status_label = QLabel("Unknown")
        status_layout.addWidget(self.rx_status_label, 0, 1)

        status_layout.addWidget(QLabel("Tx Status:"), 1, 0)
        self.tx_status_label = QLabel("Unknown")
        status_layout.addWidget(self.tx_status_label, 1, 1)

        status_layout.addWidget(QLabel("Control Type:"), 2, 0)
        self.control_type_status_label = QLabel("Unknown")
        status_layout.addWidget(
            self.control_type_status_label, 2, 1
        )

        status_layout.addWidget(
            QLabel("Communication Type:"), 3, 0
        )
        self.communication_type_status_label = QLabel("Unknown")
        status_layout.addWidget(
            self.communication_type_status_label, 3, 1
        )

        layout.addLayout(status_layout)

        # ROUTINE CONTROL

        routine_title = QLabel("Routine Control")
        routine_title.setObjectName("sectionTitle")
        layout.addWidget(routine_title)

        routine_layout = QGridLayout()
        routine_layout.setHorizontalSpacing(10)
        routine_layout.setVerticalSpacing(8)

        routine_layout.addWidget(
            QLabel("Select Routine:"), 0, 0
        )

        self.routine_combo = QComboBox()

        for routine_id, routine_name in self.ROUTINES.items():
            self.routine_combo.addItem(
                f"{routine_name} (0x{routine_id:04X})",
                routine_id
            )

        routine_layout.addWidget(
            self.routine_combo, 0, 1, 1, 2
        )

        self.start_routine_button = QPushButton("Start Routine")
        self.stop_routine_button = QPushButton("Stop Routine")
        self.request_routine_results_button = QPushButton(
            "Request Results"
        )

        self.start_routine_button.clicked.connect(
            lambda: self.routine_control(0x01)
        )
        self.stop_routine_button.clicked.connect(
            lambda: self.routine_control(0x02)
        )
        self.request_routine_results_button.clicked.connect(
            lambda: self.routine_control(0x03)
        )

        routine_layout.addWidget(
            self.start_routine_button, 1, 0
        )
        routine_layout.addWidget(
            self.stop_routine_button, 1, 1
        )
        routine_layout.addWidget(
            self.request_routine_results_button, 1, 2
        )

        routine_layout.addWidget(
            QLabel("Routine Status:"), 2, 0
        )

        self.routine_status_label = QLabel("Not started")
        routine_layout.addWidget(
            self.routine_status_label, 2, 1, 1, 2
        )

        routine_layout.addWidget(
            QLabel("Routine Result:"), 3, 0
        )

        self.routine_result_label = QLabel("--")
        routine_layout.addWidget(
            self.routine_result_label, 3, 1, 1, 2
        )

        self.routine_combo.currentIndexChanged.connect(
            self.update_routine_display
        )
        layout.addLayout(routine_layout)

        # INPUT OUTPUT CONTROL - SERVICE 0x2F

        output_title = QLabel("Input / Output Control")
        output_title.setObjectName("sectionTitle")
        layout.addWidget(output_title)

        output_layout = QGridLayout()
        output_layout.setHorizontalSpacing(10)
        output_layout.setVerticalSpacing(8)

        output_layout.addWidget(
            QLabel("Select Output:"), 0, 0
        )

        self.output_combo = QComboBox()

        for did, name in self.OUTPUTS.items():
            self.output_combo.addItem(
                f"{name} (0x{did:04X})", did
            )

        output_layout.addWidget(
            self.output_combo, 0, 1, 1, 2
        )

        output_layout.addWidget(
            QLabel("Control Value:"), 1, 0
        )

        self.output_value_combo = QComboBox()
        self.output_value_combo.addItem("OFF (0x00)", 0x00)
        self.output_value_combo.addItem("ON (0x01)", 0x01)

        output_layout.addWidget(
            self.output_value_combo, 1, 1, 1, 2
        )

        self.apply_output_button = QPushButton("Apply Control")
        self.return_output_control_button = QPushButton(
            "Return Control to ECU"
        )

        self.apply_output_button.clicked.connect(
            self.apply_output_control
        )
        self.return_output_control_button.clicked.connect(
            self.return_output_control
        )

        output_layout.addWidget(
            self.apply_output_button, 2, 0
        )
        output_layout.addWidget(
            self.return_output_control_button, 2, 1, 1, 2
        )

        output_layout.addWidget(
            QLabel("Current ECU Output State:"), 3, 0
        )

        self.output_status_label = QLabel("Unknown")
        output_layout.addWidget(
            self.output_status_label, 3, 1, 1, 2
        )

        self.output_combo.currentIndexChanged.connect(
            self.update_output_display
        )
        layout.addLayout(output_layout)

        # MEMORY ACCESS - SERVICES 0x23 AND 0x3D

        memory_title = QLabel("Memory Access")
        memory_title.setObjectName("sectionTitle")
        layout.addWidget(memory_title)

        memory_layout = QGridLayout()
        memory_layout.setHorizontalSpacing(10)
        memory_layout.setVerticalSpacing(8)

        memory_layout.addWidget(
            QLabel("Memory Address (hex):"), 0, 0
        )

        self.memory_address_input = QLineEdit("10000010")
        self.memory_address_input.setPlaceholderText(
            "Example: 10000010"
        )
        memory_layout.addWidget(
            self.memory_address_input, 0, 1
        )

        memory_layout.addWidget(
            QLabel("Address Length:"), 1, 0
        )

        self.memory_address_length_input = QComboBox()
        self.memory_address_length_input.addItem("4 bytes", 4)
        self.memory_address_length_input.addItem("3 bytes", 3)
        self.memory_address_length_input.addItem("2 bytes", 2)
        self.memory_address_length_input.addItem("1 byte", 1)
        memory_layout.addWidget(
            self.memory_address_length_input, 1, 1
        )

        memory_layout.addWidget(
            QLabel("Memory Size (decimal):"), 2, 0
        )

        self.memory_size_input = QLineEdit("4")
        self.memory_size_input.setPlaceholderText(
            "Number of bytes"
        )
        memory_layout.addWidget(
            self.memory_size_input, 2, 1
        )

        memory_layout.addWidget(
            QLabel("Size Length:"), 3, 0
        )

        self.memory_size_length_input = QComboBox()
        self.memory_size_length_input.addItem("1 byte", 1)
        self.memory_size_length_input.addItem("2 bytes", 2)
        self.memory_size_length_input.addItem("3 bytes", 3)
        self.memory_size_length_input.addItem("4 bytes", 4)
        memory_layout.addWidget(
            self.memory_size_length_input, 3, 1
        )

        memory_layout.addWidget(
            QLabel("Write Data (hex):"), 4, 0
        )

        self.memory_data_input = QLineEdit("AA BB CC DD")
        self.memory_data_input.setPlaceholderText(
            "Example: AA BB CC DD"
        )
        memory_layout.addWidget(
            self.memory_data_input, 4, 1
        )

        memory_buttons = QHBoxLayout()

        self.read_memory_button = QPushButton(
            "Read Memory (0x23)"
        )
        self.write_memory_button = QPushButton(
            "Write Memory (0x3D)"
        )

        self.read_memory_button.clicked.connect(
            self.read_memory_by_address
        )
        self.write_memory_button.clicked.connect(
            self.write_memory_by_address
        )

        memory_buttons.addWidget(self.read_memory_button)
        memory_buttons.addWidget(self.write_memory_button)

        memory_layout.addLayout(memory_buttons, 5, 0, 1, 2)

        memory_layout.addWidget(
            QLabel("Memory Result:"), 6, 0
        )

        self.memory_result_label = QLabel("--")
        self.memory_result_label.setWordWrap(True)
        memory_layout.addWidget(
            self.memory_result_label, 6, 1
        )

        layout.addLayout(memory_layout)

        # DYNAMIC DATA IDENTIFIER - SERVICE 0x2C

        dynamic_title = QLabel("Dynamic Data Identifier")
        dynamic_title.setObjectName("sectionTitle")
        layout.addWidget(dynamic_title)

        dynamic_layout = QGridLayout()
        dynamic_layout.setHorizontalSpacing(10)
        dynamic_layout.setVerticalSpacing(8)

        dynamic_layout.addWidget(
            QLabel("Dynamic DID (hex):"), 0, 0
        )

        self.dynamic_did_input = QLineEdit("F300")
        self.dynamic_did_input.setPlaceholderText("Example: F300")
        dynamic_layout.addWidget(self.dynamic_did_input, 0, 1)

        dynamic_layout.addWidget(
            QLabel("Source DID (hex):"), 1, 0
        )

        self.dynamic_source_did_input = QLineEdit("F190")
        dynamic_layout.addWidget(
            self.dynamic_source_did_input, 1, 1
        )

        dynamic_layout.addWidget(
            QLabel("Position (decimal):"), 2, 0
        )

        self.dynamic_position_input = QLineEdit("1")
        dynamic_layout.addWidget(
            self.dynamic_position_input, 2, 1
        )

        dynamic_layout.addWidget(
            QLabel("Data Size (bytes):"), 3, 0
        )

        self.dynamic_size_input = QLineEdit("5")
        dynamic_layout.addWidget(
            self.dynamic_size_input, 3, 1
        )

        self.define_dynamic_did_button = QPushButton(
            "Define By Identifier (0x01)"
        )
        self.define_dynamic_did_button.clicked.connect(
            self.define_dynamic_did
        )

        dynamic_layout.addWidget(
            self.define_dynamic_did_button, 4, 0, 1, 2
        )

        dynamic_layout.addWidget(
            QLabel("Memory Address (hex):"), 5, 0
        )

        self.dynamic_memory_address_input = QLineEdit(
            "10000010"
        )
        dynamic_layout.addWidget(
            self.dynamic_memory_address_input, 5, 1
        )

        dynamic_layout.addWidget(
            QLabel("Address Length:"), 6, 0
        )

        self.dynamic_address_length_combo = QComboBox()

        for length in (4, 3, 2, 1):
            self.dynamic_address_length_combo.addItem(
                f"{length} bytes", length
            )

        dynamic_layout.addWidget(
            self.dynamic_address_length_combo, 6, 1
        )

        dynamic_layout.addWidget(
            QLabel("Memory Size (decimal):"), 7, 0
        )

        self.dynamic_memory_size_input = QLineEdit("8")
        dynamic_layout.addWidget(
            self.dynamic_memory_size_input, 7, 1
        )

        dynamic_layout.addWidget(
            QLabel("Size Length:"), 8, 0
        )

        self.dynamic_size_length_combo = QComboBox()

        for length in (1, 2, 3, 4):
            self.dynamic_size_length_combo.addItem(
                f"{length} byte(s)", length
            )

        dynamic_layout.addWidget(
            self.dynamic_size_length_combo, 8, 1
        )

        self.define_dynamic_memory_button = QPushButton(
            "Define By Memory Address (0x02)"
        )
        self.define_dynamic_memory_button.clicked.connect(
            self.define_dynamic_did_by_memory
        )

        dynamic_layout.addWidget(
            self.define_dynamic_memory_button, 9, 0, 1, 2
        )

        self.read_dynamic_did_button = QPushButton(
            "Read Dynamic DID (0x22)"
        )
        self.read_dynamic_did_button.clicked.connect(
            self.read_dynamic_did
        )

        self.clear_dynamic_did_button = QPushButton(
            "Clear Dynamic DID (0x03)"
        )
        self.clear_dynamic_did_button.clicked.connect(
            self.clear_dynamic_did
        )

        dynamic_layout.addWidget(
            self.read_dynamic_did_button, 10, 0
        )
        dynamic_layout.addWidget(
            self.clear_dynamic_did_button, 10, 1
        )

        dynamic_layout.addWidget(
            QLabel("Dynamic DID Result:"), 11, 0
        )

        self.dynamic_result_label = QLabel("--")
        self.dynamic_result_label.setWordWrap(True)

        dynamic_layout.addWidget(
            self.dynamic_result_label, 11, 1
        )

        layout.addLayout(dynamic_layout)

        # SESSION MAINTENANCE - TESTER PRESENT

        tester_title = QLabel("Session Maintenance")
        tester_title.setObjectName("sectionTitle")
        layout.addWidget(tester_title)

        tester_layout = QHBoxLayout()
        tester_layout.setSpacing(10)

        self.tester_present_button = QPushButton(
            "Tester Present"
        )
        self.tester_present_button.clicked.connect(
            self.tester_present
        )

        self.auto_tester_present_button = QPushButton(
            "Start Automatic Tester Present"
        )
        self.auto_tester_present_button.clicked.connect(
            self.toggle_automatic_tester_present
        )

        self.auto_tester_present_status = QLabel(
            "Automatic: Off"
        )

        tester_layout.addWidget(self.tester_present_button)
        tester_layout.addWidget(
            self.auto_tester_present_button
        )
        tester_layout.addWidget(
            self.auto_tester_present_status
        )
        tester_layout.addStretch()

        layout.addLayout(tester_layout)

        # ECU RESET

        reset_title = QLabel("ECU Reset")
        reset_title.setObjectName("sectionTitle")
        layout.addWidget(reset_title)

        reset_layout = QHBoxLayout()

        self.reset_button = QPushButton("Hard Reset ECU")
        self.reset_button.clicked.connect(self.reset_ecu)

        reset_layout.addWidget(self.reset_button)
        reset_layout.addStretch()
        layout.addLayout(reset_layout)

        # ECU DATA

        data_title = QLabel("ECU Data")
        data_title.setObjectName("sectionTitle")
        layout.addWidget(data_title)

        data_layout = QGridLayout()
        data_layout.setHorizontalSpacing(10)
        data_layout.setVerticalSpacing(8)

        self.vin_button = QPushButton("Read VIN")
        self.rpm_button = QPushButton("Read Engine RPM")
        self.temperature_button = QPushButton(
            "Read Coolant Temperature"
        )
        self.speed_button = QPushButton("Read Vehicle Speed")

        self.vin_button.clicked.connect(
            lambda: self.read_did(0xF190, "VIN")
        )
        self.rpm_button.clicked.connect(
            lambda: self.read_did(0xF40C, "Engine RPM")
        )
        self.temperature_button.clicked.connect(
            lambda: self.read_did(0xF405, "Coolant Temperature")
        )
        self.speed_button.clicked.connect(
            lambda: self.read_did(0xF40D, "Vehicle Speed")
        )

        data_layout.addWidget(self.vin_button, 0, 0)
        data_layout.addWidget(self.rpm_button, 0, 1)
        data_layout.addWidget(self.temperature_button, 1, 0)
        data_layout.addWidget(self.speed_button, 1, 1)

        for button in (
            self.vin_button,
            self.rpm_button,
            self.temperature_button,
            self.speed_button,
        ):
            button.setMinimumHeight(36)
            button.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Fixed
            )

        layout.addLayout(data_layout)

        # SECURITY ACCESS

        security_title = QLabel("Security Access")
        security_title.setObjectName("sectionTitle")
        layout.addWidget(security_title)

        security_layout = QHBoxLayout()
        security_layout.setSpacing(10)

        self.request_seed_button = QPushButton("Request Seed")
        self.send_key_button = QPushButton("Send Key")

        self.request_seed_button.clicked.connect(
            self.request_security_seed
        )
        self.send_key_button.clicked.connect(
            self.send_security_key
        )

        security_layout.addWidget(self.request_seed_button)
        security_layout.addWidget(self.send_key_button)

        self.security_status_label = QLabel("Security: Locked")
        security_layout.addWidget(self.security_status_label)
        security_layout.addStretch()

        layout.addLayout(security_layout)

        # DIAGNOSTIC TROUBLE CODES

        dtc_title = QLabel("Diagnostic Trouble Codes")
        dtc_title.setObjectName("sectionTitle")
        layout.addWidget(dtc_title)

        dtc_controls = QHBoxLayout()
        dtc_controls.setSpacing(8)

        self.status_mask_combo = QComboBox()
        self.status_mask_combo.addItem(
            "All statuses (0xFF)", 0xFF
        )
        self.status_mask_combo.addItem(
            "Test failed (0x01)", 0x01
        )
        self.status_mask_combo.addItem(
            "Confirmed (0x08)", 0x08
        )
        self.status_mask_combo.addItem(
            "Warning indicator (0x80)", 0x80
        )

        self.read_dtc_button = QPushButton("Read DTCs")
        self.clear_dtc_button = QPushButton("Clear DTCs")

        self.read_dtc_button.clicked.connect(self.read_dtcs)
        self.clear_dtc_button.clicked.connect(self.clear_dtcs)

        dtc_controls.addWidget(QLabel("Status Filter:"))
        dtc_controls.addWidget(self.status_mask_combo)
        dtc_controls.addWidget(self.read_dtc_button)
        dtc_controls.addWidget(self.clear_dtc_button)
        dtc_controls.addStretch()

        layout.addLayout(dtc_controls)

        self.dtc_table = QTableWidget(0, 2)
        self.dtc_table.setHorizontalHeaderLabels([
            "DTC Code",
            "Status",
        ])

        self.dtc_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.dtc_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.dtc_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.dtc_table.setMinimumHeight(120)
        self.dtc_table.setMaximumHeight(190)

        layout.addWidget(self.dtc_table)

        # RESPONSE ON EVENT - SERVICE 0x86

        roe_title = QLabel("Response On Event (ROE)")
        roe_title.setObjectName("sectionTitle")
        layout.addWidget(roe_title)

        roe_layout = QGridLayout()
        roe_layout.setHorizontalSpacing(10)
        roe_layout.setVerticalSpacing(8)

        roe_layout.addWidget(
            QLabel("Event Type:"), 0, 0
        )

        self.roe_type_combo = QComboBox()
        self.roe_type_combo.addItem(
            "DID Change (0x03)", 0x03
        )
        self.roe_type_combo.addItem(
            "DTC Status Change (0x01)", 0x01
        )
        self.roe_type_combo.addItem(
            "Timer (0x02)", 0x02
        )

        roe_layout.addWidget(
            self.roe_type_combo, 0, 1
        )

        roe_layout.addWidget(
            QLabel("DID (hex):"), 1, 0
        )

        self.roe_did_input = QLineEdit("F40C")
        self.roe_did_input.setPlaceholderText(
            "Example: F40C"
        )
        roe_layout.addWidget(
            self.roe_did_input, 1, 1
        )

        roe_layout.addWidget(
            QLabel("DTC Status Mask (hex):"), 2, 0
        )

        self.roe_dtc_mask_input = QLineEdit("20")
        self.roe_dtc_mask_input.setPlaceholderText(
            "Example: 20"
        )
        roe_layout.addWidget(
            self.roe_dtc_mask_input, 2, 1
        )

        roe_layout.addWidget(
            QLabel("Timer Type:"), 3, 0
        )

        self.roe_timer_combo = QComboBox()
        self.roe_timer_combo.addItem(
            "1 second (0x01)", 0x01
        )
        self.roe_timer_combo.addItem(
            "300 ms (0x02)", 0x02
        )
        self.roe_timer_combo.addItem(
            "25 ms (0x03)", 0x03
        )

        roe_layout.addWidget(
            self.roe_timer_combo, 3, 1
        )

        roe_layout.addWidget(
            QLabel("Event Window Time (hex):"), 4, 0
        )

        self.roe_window_input = QLineEdit("00")
        self.roe_window_input.setPlaceholderText(
            "Example: 00"
        )
        roe_layout.addWidget(
            self.roe_window_input, 4, 1
        )

        roe_layout.addWidget(
            QLabel("Service Record (hex):"), 5, 0
        )

        self.roe_service_input = QLineEdit("22 F4 0C")
        self.roe_service_input.setPlaceholderText(
            "Example: 22 F4 0C"
        )
        roe_layout.addWidget(
            self.roe_service_input, 5, 1
        )

        roe_buttons = QHBoxLayout()

        self.roe_configure_button = QPushButton(
            "Configure Event"
        )
        self.roe_start_button = QPushButton("Start")
        self.roe_stop_button = QPushButton("Stop")
        self.roe_report_button = QPushButton("Report")
        self.roe_clear_button = QPushButton("Clear")

        self.roe_configure_button.clicked.connect(
            self.configure_roe_event
        )
        self.roe_start_button.clicked.connect(
            lambda: self.execute_roe_control(0x05, "Start")
        )
        self.roe_stop_button.clicked.connect(
            lambda: self.execute_roe_control(0x00, "Stop")
        )
        self.roe_report_button.clicked.connect(
            lambda: self.execute_roe_control(0x04, "Report")
        )
        self.roe_clear_button.clicked.connect(
            lambda: self.execute_roe_control(0x06, "Clear")
        )

        roe_buttons.addWidget(self.roe_configure_button)
        roe_buttons.addWidget(self.roe_start_button)
        roe_buttons.addWidget(self.roe_stop_button)
        roe_buttons.addWidget(self.roe_report_button)
        roe_buttons.addWidget(self.roe_clear_button)

        roe_layout.addLayout(
            roe_buttons, 6, 0, 1, 2
        )

        roe_layout.addWidget(
            QLabel("ROE Status:"), 7, 0
        )

        self.roe_status_label = QLabel("Inactive")
        roe_layout.addWidget(
            self.roe_status_label, 7, 1
        )

        roe_layout.addWidget(
            QLabel("Pending Notifications:"), 8, 0
        )

        self.roe_queue_label = QLabel("0")
        roe_layout.addWidget(
            self.roe_queue_label, 8, 1
        )

        layout.addLayout(roe_layout)

        # UDS RESPONSE LOG

        log_title = QLabel("UDS Response Log")
        log_title.setObjectName("sectionTitle")
        layout.addWidget(log_title)

        self.response_log = QPlainTextEdit()
        self.response_log.setReadOnly(True)
        self.response_log.setMaximumBlockCount(500)
        self.response_log.setMinimumHeight(140)
        self.response_log.setMaximumHeight(220)
        self.response_log.setPlaceholderText(
            "UDS requests, ECU responses and ROE notifications "
            "will appear here."
        )

        layout.addWidget(self.response_log)
        layout.addStretch()

        self.scroll_area.setWidget(content)
        main_layout.addWidget(self.scroll_area)

        self.set_controls_enabled(False)
        self.update_communication_status()
        self.update_routine_display()
        self.update_output_display()

    # --------------------------------------------------
    # CONTROL ENABLE / DISABLE
    # --------------------------------------------------

    def set_controls_enabled(self, enabled):
        if not enabled:
            self.stop_automatic_tester_present(log_event=True)

            self.active_session = None
            self.last_ecu_response_at = None

            self.active_session_label.setText("Unknown")
            self.ecu_communication_label.setText("Disconnected")
            self.last_response_label.setText("--")

            self.communication_status_known = False
            self.update_communication_status()
            self.reset_output_display()

            self.roe_status_label.setText("Disconnected")

        else:
            self.active_session = None
            self.last_ecu_response_at = None

            self.active_session_label.setText("Unknown")
            self.ecu_communication_label.setText(
                "Connected - waiting for ECU"
            )
            self.last_response_label.setText("--")

            self.communication_status_known = False
            self.update_communication_status()
            self.reset_output_display()

            self.roe_status_label.setText("Inactive")

        controls = [
            self.session_combo,
            self.session_button,
            self.communication_control_combo,
            self.communication_type_combo,
            self.communication_control_button,
            self.routine_combo,
            self.start_routine_button,
            self.stop_routine_button,
            self.request_routine_results_button,
            self.output_combo,
            self.output_value_combo,
            self.apply_output_button,
            self.return_output_control_button,
            self.memory_address_input,
            self.memory_address_length_input,
            self.memory_size_input,
            self.memory_size_length_input,
            self.memory_data_input,
            self.read_memory_button,
            self.write_memory_button,

            self.dynamic_did_input,
            self.dynamic_source_did_input,
            self.dynamic_position_input,
            self.dynamic_size_input,
            self.define_dynamic_did_button,
            self.dynamic_memory_address_input,
            self.dynamic_address_length_combo,
            self.dynamic_memory_size_input,
            self.dynamic_size_length_combo,
            self.define_dynamic_memory_button,
            self.read_dynamic_did_button,
            self.clear_dynamic_did_button,

            self.tester_present_button,
            self.auto_tester_present_button,
            self.reset_button,
            self.vin_button,
            self.rpm_button,
            self.temperature_button,
            self.speed_button,
            self.request_seed_button,
            self.send_key_button,
            self.status_mask_combo,
            self.read_dtc_button,
            self.clear_dtc_button,

            # ROE controls
            self.roe_type_combo,
            self.roe_did_input,
            self.roe_dtc_mask_input,
            self.roe_timer_combo,
            self.roe_window_input,
            self.roe_service_input,
            self.roe_configure_button,
            self.roe_start_button,
            self.roe_stop_button,
            self.roe_report_button,
            self.roe_clear_button,
        ]

        for control in controls:
            try:
                control.setEnabled(enabled)
            except RuntimeError:
                continue

    # --------------------------------------------------
    # UDS SESSION MONITOR
    # --------------------------------------------------

    def update_monitor_status(self):
        if not self.can_manager.connected:
            self.ecu_communication_label.setText("Disconnected")
            return

        if self.last_ecu_response_at is None:
            if self.tester_present_timer.isActive():
                self.ecu_communication_label.setText(
                    "Waiting for ECU response"
                )
            else:
                self.ecu_communication_label.setText(
                    "Connected - no response yet"
                )

            self.last_response_label.setText("--")
            return

        elapsed = time.monotonic() - self.last_ecu_response_at

        self.last_response_label.setText(
            f"{elapsed:.1f} seconds ago"
        )

        if elapsed <= self.ECU_RESPONSE_TIMEOUT_SECONDS:
            self.ecu_communication_label.setText("Responding")
        else:
            self.ecu_communication_label.setText(
                "Idle - no recent response"
            )

    def update_active_session(self, session):
        sessions = {
            0x01: "Default Session (0x01)",
            0x02: "Programming Session (0x02)",
            0x03: "Extended Session (0x03)",
        }

        self.active_session = session
        self.active_session_label.setText(
            sessions.get(session, f"Unknown (0x{session:02X})")
        )

        self.log(
            f"Active diagnostic session: "
            f"{self.active_session_label.text()}"
        )

    # --------------------------------------------------
    # UDS COMMUNICATION
    # --------------------------------------------------

    def get_uds(self):
        if not self.can_manager.connected:
            QMessageBox.warning(
                self,
                "CAN Disconnected",
                "Connect to CAN before using UDS diagnostics."
            )
            return None

        if self.can_manager.receiver is None:
            QMessageBox.warning(
                self,
                "CAN Receiver",
                "The CAN receiver is not configured."
            )
            return None

        self.uds = UDSManager(
            can_manager=self.can_manager,
            tx_id=0x7E0,
            rx_id=0x7E8
        )

        return self.uds

    def execute_request(
        self,
        payload,
        description,
        log_traffic=True,
        show_error=True
    ):
        uds = self.get_uds()

        if uds is None:
            return None

        try:
            if log_traffic:
                self.log(
                    f"TX {description}: "
                    f"{payload.hex(' ').upper()}"
                )

            response = uds.send_request(payload)

            if not isinstance(response, dict):
                raise RuntimeError("Invalid UDS response.")

            self.last_ecu_response_at = time.monotonic()
            self.ecu_communication_label.setText("Responding")

            if response["positive"]:
                response_payload = response["payload"]

                if log_traffic:
                    formatted_payload = (
                        response_payload.hex(" ").upper()
                        if response_payload
                        else "(empty)"
                    )
                    self.log(
                        f"RX Positive: {formatted_payload}"
                    )
            else:
                if log_traffic:
                    self.log(
                        f"RX Negative: NRC 0x{response['nrc']:02X} - "
                        f"{response['description']}"
                    )

            return response

        except Exception as error:
            self.log(f"ERROR: {error}")

            if show_error:
                QMessageBox.critical(
                    self,
                    "UDS Communication Error",
                    str(error)
                )

            return None

    # --------------------------------------------------
    # RESPONSE ON EVENT - SERVICE 0x86
    # --------------------------------------------------

    @staticmethod
    def parse_roe_hex_input(text, description):
        """Convertește text hexadecimal în bytes."""

        text = text.strip()

        if text.lower().startswith("0x"):
            text = text[2:]

        if not text:
            raise ValueError(
                f"{description} cannot be empty."
            )

        try:
            return bytes.fromhex(text)
        except ValueError:
            raise ValueError(
                f"{description} must contain valid hexadecimal bytes."
            )

    def configure_roe_event(self):
        """Configurează un eveniment ROE pentru DID, DTC sau Timer."""

        event_type = self.roe_type_combo.currentData()

        try:
            window_data = self.parse_roe_hex_input(
                self.roe_window_input.text(),
                "Event Window Time"
            )

            if len(window_data) != 1:
                raise ValueError(
                    "Event Window Time must contain exactly one byte."
                )

            service_record = self.parse_roe_hex_input(
                self.roe_service_input.text(),
                "Service Record"
            )

            if not service_record:
                raise ValueError(
                    "Service Record cannot be empty."
                )

            if service_record[0] in (0x86, 0x00):
                raise ValueError(
                    "ROE control services cannot be used as service records."
                )

            if event_type == 0x03:
                # DID event:
                # 86 03 DID_H DID_L window service_record

                did_data = self.parse_roe_hex_input(
                    self.roe_did_input.text(),
                    "DID"
                )

                if len(did_data) != 2:
                    raise ValueError(
                        "DID must contain exactly two bytes."
                    )

                parameters = (
                    did_data
                    + window_data
                    + service_record
                )

            elif event_type == 0x01:
                # DTC event:
                # 86 01 DTC_mask window service_record

                mask_data = self.parse_roe_hex_input(
                    self.roe_dtc_mask_input.text(),
                    "DTC Status Mask"
                )

                if len(mask_data) != 1:
                    raise ValueError(
                        "DTC mask must contain exactly one byte."
                    )

                parameters = (
                    mask_data
                    + window_data
                    + service_record
                )

            elif event_type == 0x02:
                # Timer event:
                # 86 02 timer_type window service_record

                timer_type = self.roe_timer_combo.currentData()

                parameters = (
                    bytes([timer_type])
                    + window_data
                    + service_record
                )

            else:
                raise ValueError(
                    "Unsupported ROE event type."
                )

            request = UdsServices.response_on_event(
                event_type,
                parameters
            )

        except (ValueError, TypeError) as error:
            QMessageBox.warning(
                self,
                "Invalid ROE Parameters",
                str(error)
            )
            return

        response = self.execute_request(
            request,
            "ROE Configure Event"
        )

        if response is None:
            return

        if not response["positive"]:
            QMessageBox.warning(
                self,
                "ROE Configuration Rejected",
                response["description"]
            )
            return

        payload = response["payload"]

        if not payload or payload[0] != event_type:
            self.log(
                "ERROR: Unexpected ROE configuration response."
            )
            QMessageBox.warning(
                self,
                "ROE Configuration",
                "The ECU returned an unexpected response."
            )
            return

        self.roe_status_label.setText("Event configured")

        self.log(
            f"ROE event configured successfully. "
            f"Type: 0x{event_type:02X}."
        )

        QMessageBox.information(
            self,
            "ROE Configuration",
            "Response On Event configuration accepted.\n\n"
            "Press Start to activate the configured event."
        )

    def execute_roe_control(self, subfunction, description):
        """Execută comenzile Start, Stop, Report și Clear."""

        try:
            request = UdsServices.response_on_event(
                subfunction
            )
        except (ValueError, TypeError) as error:
            QMessageBox.warning(
                self,
                "ROE Control",
                str(error)
            )
            return

        response = self.execute_request(
            request,
            f"ROE {description}"
        )

        if response is None:
            return

        if not response["positive"]:
            QMessageBox.warning(
                self,
                f"ROE {description} Rejected",
                response["description"]
            )
            return

        payload = response["payload"]

        if not payload or payload[0] != subfunction:
            self.log(
                f"ERROR: Unexpected ROE {description} response."
            )
            QMessageBox.warning(
                self,
                "ROE Control",
                "The ECU returned an unexpected response."
            )
            return

        if subfunction == 0x05:
            self.roe_status_label.setText("Active")

        elif subfunction == 0x00:
            self.roe_status_label.setText("Stopped")

        elif subfunction == 0x06:
            self.roe_status_label.setText("Cleared")

        elif subfunction == 0x04:
            self.log(
                "ROE Report response: "
                + payload.hex(" ").upper()
            )

        self.log(
            f"ROE {description} accepted. "
            f"Response: {payload.hex(' ').upper()}"
        )

        if subfunction == 0x06:
            # Ștergem notificările locale numai după confirmarea ECU.
            self.can_manager.clear_roe_notifications()
            self.roe_queue_label.setText("0")

    def poll_roe_notifications(self):
        """
        Extrage notificările ROE din coada CANManager.

        Nu citește direct de pe magistrala CAN și nu creează
        un al doilea receiver.
        """

        if not self.can_manager.connected:
            self.roe_queue_label.setText("0")
            return

        processed = 0

        while processed < self.ROE_MAX_NOTIFICATIONS_PER_TICK:
            notification = (
                self.can_manager.receive_roe_notification(
                    timeout=0
                )
            )

            if notification is None:
                break

            payload = notification.get("payload", b"")
            metadata = notification.get("metadata") or {}
            timestamp = notification.get("timestamp")

            if not isinstance(payload, bytes):
                try:
                    payload = bytes(payload)
                except (TypeError, ValueError):
                    payload = b""

            formatted_payload = (
                payload.hex(" ").upper()
                if payload
                else "(empty)"
            )

            self.log(
                f"ROE NOTIFICATION: {formatted_payload}"
            )

            if timestamp is not None:
                self.log(
                    f"ROE timestamp: {timestamp:.3f}"
                )

            if metadata:
                rx_id = metadata.get("rx_id", "N/A")
                source = metadata.get("source", "N/A")

                self.log(
                    f"ROE metadata: RX ID={rx_id}, "
                    f"source={source}"
                )

            processed += 1

        self.roe_queue_label.setText(
            str(self.can_manager.get_roe_notification_count())
        )

    # --------------------------------------------------
    # DIAGNOSTIC SESSION CONTROL
    # --------------------------------------------------

    def change_session(self):
        session = self.session_combo.currentData()

        response = self.execute_request(
            bytes([0x10, session]),
            "Diagnostic Session Control"
        )

        if response is None:
            return

        if response["positive"]:
            payload = response["payload"]

            if not payload or payload[0] != session:
                self.log(
                    "ERROR: ECU returned an unexpected "
                    "Diagnostic Session response."
                )
                QMessageBox.warning(
                    self,
                    "UDS Session",
                    "The ECU returned an unexpected session response."
                )
                return

            self.update_active_session(session)
            self.log(
                f"Diagnostic session 0x{session:02X} activated."
            )

            QMessageBox.information(
                self,
                "UDS Session",
                f"Diagnostic session 0x{session:02X} activated."
            )
        else:
            QMessageBox.warning(
                self,
                "Session Rejected",
                response["description"]
            )

    # --------------------------------------------------
    # COMMUNICATION CONTROL
    # --------------------------------------------------

    def communication_control(self):
        control_type = self.communication_control_combo.currentData()
        communication_type = self.communication_type_combo.currentData()

        request = UdsServices.communication_control(
            control_type,
            communication_type
        )

        response = self.execute_request(
            request,
            "Communication Control"
        )

        if response is None:
            return

        if not response["positive"]:
            QMessageBox.warning(
                self,
                "Communication Control Rejected",
                response["description"]
            )
            return

        payload = response["payload"]

        if payload != bytes([control_type]):
            self.log(
                "ERROR: Unexpected Communication Control response."
            )
            QMessageBox.warning(
                self,
                "Communication Control",
                "The ECU returned an unexpected response."
            )
            return

        self.rx_enabled = control_type in (0x00, 0x01)
        self.tx_enabled = control_type in (0x00, 0x02)
        self.communication_control_type = control_type
        self.communication_type = communication_type
        self.communication_status_known = True

        self.update_communication_status()

        control_names = {
            0x00: "Rx and Tx enabled",
            0x01: "Rx enabled, Tx disabled",
            0x02: "Rx disabled, Tx enabled",
            0x03: "Rx and Tx disabled",
        }

        message = control_names[control_type]
        self.log(
            f"Communication Control accepted: {message}."
        )

        QMessageBox.information(
            self,
            "Communication Control",
            f"ECU accepted the request.\n\n{message}."
        )

    # --------------------------------------------------
    # ECU COMMUNICATION STATUS
    # --------------------------------------------------

    def update_communication_status(self):
        if not self.communication_status_known:
            self.rx_status_label.setText("Unknown")
            self.tx_status_label.setText("Unknown")
            self.control_type_status_label.setText("Unknown")
            self.communication_type_status_label.setText("Unknown")
            return

        self.rx_status_label.setText(
            "Enabled" if self.rx_enabled else "Disabled"
        )
        self.tx_status_label.setText(
            "Enabled" if self.tx_enabled else "Disabled"
        )
        self.control_type_status_label.setText(
            f"0x{self.communication_control_type:02X}"
        )

        communication_names = {
            0x01: "Normal",
            0x02: "Network Management",
            0x03: "Normal + Network Management",
        }

        self.communication_type_status_label.setText(
            communication_names.get(
                self.communication_type,
                f"Unknown (0x{self.communication_type:02X})"
            )
        )

    # --------------------------------------------------
    # ROUTINE CONTROL
    # --------------------------------------------------

    def update_routine_display(self, index=None):
        routine_id = self.routine_combo.currentData()

        if routine_id is None:
            return

        self.routine_status_label.setText(
            self.routine_states.get(routine_id, "Unknown")
        )

        result = self.routine_results.get(routine_id)

        if result is None:
            self.routine_result_label.setText("--")
        else:
            self.routine_result_label.setText(
                f"0x{result:02X}"
            )

    def reset_routine_status(self):
        for routine_id in self.ROUTINES:
            self.routine_states[routine_id] = "Not started"
            self.routine_results[routine_id] = None

        self.update_routine_display()

    def routine_control(self, control_type):
        routine_id = self.routine_combo.currentData()

        if routine_id is None:
            return

        routine_name = self.ROUTINES[routine_id]

        control_names = {
            0x01: "Start Routine",
            0x02: "Stop Routine",
            0x03: "Request Routine Results",
        }

        description = control_names.get(
            control_type, "Routine Control"
        )

        try:
            request = UdsServices.routine_control(
                control_type,
                routine_id
            )
        except (TypeError, ValueError) as error:
            QMessageBox.warning(
                self,
                "Routine Control",
                str(error)
            )
            return

        response = self.execute_request(
            request,
            f"{description} - {routine_name}"
        )

        if response is None:
            return

        if not response["positive"]:
            self.log(
                f"{description} rejected for {routine_name}: "
                f"{response['description']}"
            )
            QMessageBox.warning(
                self,
                "Routine Control Rejected",
                response["description"]
            )
            return

        payload = response["payload"]

        expected_prefix = bytes([
            control_type,
            (routine_id >> 8) & 0xFF,
            routine_id & 0xFF,
        ])

        if len(payload) < 4 or payload[:3] != expected_prefix:
            self.log(
                "ERROR: ECU returned an unexpected "
                "Routine Control response."
            )
            QMessageBox.warning(
                self,
                "Routine Control",
                "The ECU returned an unexpected response."
            )
            return

        result = payload[3]

        result_names = {
            0x00: "Not started",
            0x01: "Running",
            0x02: "Stopped",
        }

        state = result_names.get(
            result,
            f"Unknown result (0x{result:02X})"
        )

        self.routine_states[routine_id] = state
        self.routine_results[routine_id] = result

        self.update_routine_display()

        self.log(
            f"{description} accepted for {routine_name}. "
            f"Result: 0x{result:02X} ({state})."
        )

        QMessageBox.information(
            self,
            "Routine Control",
            f"{routine_name}\n\n"
            f"Operation: {description}\n"
            f"Status: {state}\n"
            f"Result: 0x{result:02X}"
        )

    # --------------------------------------------------
    # INPUT OUTPUT CONTROL - SERVICE 0x2F
    # --------------------------------------------------

    def update_output_display(self, index=None):
        did = self.output_combo.currentData()

        if did is None:
            return

        value = self.output_states.get(did)

        if value is None:
            self.output_status_label.setText("Unknown")
        elif value == 0x00:
            self.output_status_label.setText("OFF")
        elif value == 0x01:
            self.output_status_label.setText("ON")
        else:
            self.output_status_label.setText(
                f"Unknown value (0x{value:02X})"
            )

    def apply_output_control(self):
        did = self.output_combo.currentData()
        requested_value = self.output_value_combo.currentData()

        if did is None or requested_value not in (0x00, 0x01):
            return

        output_name = self.OUTPUTS[did]

        try:
            request = UdsServices.input_output_control_by_identifier(
                did,
                0x03,
                bytes([requested_value])
            )
        except (TypeError, ValueError) as error:
            QMessageBox.warning(
                self,
                "Input Output Control",
                str(error)
            )
            return

        response = self.execute_request(
            request,
            f"Input Output Control - {output_name}"
        )

        if response is None:
            return

        if not response["positive"]:
            QMessageBox.warning(
                self,
                "Output Control Rejected",
                response["description"]
            )
            return

        payload = response["payload"]

        expected_prefix = bytes([
            (did >> 8) & 0xFF,
            did & 0xFF,
            0x03,
        ])

        if (
            len(payload) != 4
            or payload[:3] != expected_prefix
            or payload[3] not in (0x00, 0x01)
        ):
            self.log(
                "ERROR: Unexpected Input Output Control response."
            )
            QMessageBox.warning(
                self,
                "Input Output Control",
                "The ECU returned an unexpected response."
            )
            return

        actual_value = payload[3]
        self.output_states[did] = actual_value
        self.update_output_display()

        state_name = "ON" if actual_value else "OFF"

        self.log(
            f"{output_name} control accepted. "
            f"ECU state: {state_name}."
        )

        QMessageBox.information(
            self,
            "Input Output Control",
            f"{output_name}\n\n"
            f"Requested: {'ON' if requested_value else 'OFF'}\n"
            f"ECU confirmed: {state_name}"
        )

    def return_output_control(self):
        did = self.output_combo.currentData()

        if did is None:
            return

        output_name = self.OUTPUTS[did]

        try:
            request = UdsServices.input_output_control_by_identifier(
                did,
                0x00
            )
        except (TypeError, ValueError) as error:
            QMessageBox.warning(
                self,
                "Input Output Control",
                str(error)
            )
            return

        response = self.execute_request(
            request,
            f"Return Control to ECU - {output_name}"
        )

        if response is None:
            return

        if not response["positive"]:
            QMessageBox.warning(
                self,
                "Return Control Rejected",
                response["description"]
            )
            return

        payload = response["payload"]

        expected_prefix = bytes([
            (did >> 8) & 0xFF,
            did & 0xFF,
            0x00,
        ])

        if (
            len(payload) != 4
            or payload[:3] != expected_prefix
            or payload[3] not in (0x00, 0x01)
        ):
            self.log(
                "ERROR: Unexpected Return Control response."
            )
            QMessageBox.warning(
                self,
                "Input Output Control",
                "The ECU returned an unexpected response."
            )
            return

        actual_value = payload[3]
        self.output_states[did] = actual_value
        self.update_output_display()

        state_name = "ON" if actual_value else "OFF"

        self.log(
            f"Control returned to ECU for {output_name}. "
            f"Current state: {state_name}."
        )

        QMessageBox.information(
            self,
            "Input Output Control",
            f"Control returned to ECU.\n\n"
            f"{output_name}: {state_name}"
        )

    def reset_output_display(self):
        for did in self.OUTPUTS:
            self.output_states[did] = None

        self.update_output_display()

    # --------------------------------------------------
    # MEMORY ACCESS - HELPERS
    # --------------------------------------------------

    def get_memory_parameters(self):
        address_text = self.memory_address_input.text().strip()

        if not address_text:
            raise ValueError("Memory address cannot be empty.")

        if address_text.lower().startswith("0x"):
            address_text = address_text[2:]

        try:
            address = int(address_text, 16)
        except ValueError:
            raise ValueError(
                "Memory address must be a hexadecimal value."
            )

        address_length = self.memory_address_length_input.currentData()

        try:
            memory_size = int(
                self.memory_size_input.text().strip(),
                10
            )
        except ValueError:
            raise ValueError(
                "Memory size must be a decimal integer."
            )

        memory_size_length = self.memory_size_length_input.currentData()

        if address < 0:
            raise ValueError("Memory address cannot be negative.")

        if address_length not in (1, 2, 3, 4):
            raise ValueError("Invalid address length.")

        if address >= (1 << (8 * address_length)):
            raise ValueError(
                f"Address does not fit in {address_length} bytes."
            )

        if memory_size <= 0:
            raise ValueError(
                "Memory size must be greater than zero."
            )

        if memory_size_length not in (1, 2, 3, 4):
            raise ValueError("Invalid memory size length.")

        if memory_size >= (1 << (8 * memory_size_length)):
            raise ValueError(
                f"Memory size does not fit in "
                f"{memory_size_length} bytes."
            )

        return (
            address,
            address_length,
            memory_size,
            memory_size_length,
        )

    # --------------------------------------------------
    # READ MEMORY BY ADDRESS - SERVICE 0x23
    # --------------------------------------------------

    def read_memory_by_address(self):
        try:
            (
                address,
                address_length,
                memory_size,
                memory_size_length,
            ) = self.get_memory_parameters()

            request = UdsServices.read_memory_by_address(
                address,
                address_length,
                memory_size,
                memory_size_length
            )

        except (ValueError, TypeError) as error:
            QMessageBox.warning(
                self,
                "Invalid Memory Parameters",
                str(error)
            )
            return

        response = self.execute_request(
            request,
            "Read Memory By Address"
        )

        if response is None:
            return

        if not response["positive"]:
            QMessageBox.warning(
                self,
                "Memory Read Rejected",
                response["description"]
            )
            return

        payload = response["payload"]

        if payload and payload[0] == 0x63:
            data = payload[1:]
        else:
            data = payload

        if len(data) != memory_size:
            self.log(
                "ERROR: Read Memory response has an unexpected length. "
                f"Expected {memory_size}, received {len(data)}."
            )
            QMessageBox.warning(
                self,
                "Memory Read",
                "The ECU returned an unexpected amount of data."
            )
            return

        formatted_data = data.hex(" ").upper()

        self.memory_result_label.setText(formatted_data)

        self.log(
            f"Memory read successful. "
            f"Address: 0x{address:08X}, "
            f"Size: {memory_size} bytes, "
            f"Data: {formatted_data}"
        )

        QMessageBox.information(
            self,
            "Memory Read Successful",
            f"Address: 0x{address:08X}\n"
            f"Size: {memory_size} bytes\n\n"
            f"Data: {formatted_data}"
        )

    # --------------------------------------------------
    # WRITE MEMORY BY ADDRESS - SERVICE 0x3D
    # --------------------------------------------------

    def write_memory_by_address(self):
        try:
            (
                address,
                address_length,
                memory_size,
                memory_size_length,
            ) = self.get_memory_parameters()

            data_text = self.memory_data_input.text().strip()

            if not data_text:
                raise ValueError("Memory data cannot be empty.")

            try:
                data = bytes.fromhex(data_text)
            except ValueError:
                raise ValueError(
                    "Memory data must contain valid hexadecimal bytes."
                )

            if len(data) != memory_size:
                raise ValueError(
                    f"Declared memory size is {memory_size} bytes, "
                    f"but entered data contains {len(data)} bytes."
                )

            request = UdsServices.write_memory_by_address(
                address,
                address_length,
                memory_size,
                memory_size_length,
                data
            )

        except (ValueError, TypeError) as error:
            QMessageBox.warning(
                self,
                "Invalid Memory Parameters",
                str(error)
            )
            return

        response = self.execute_request(
            request,
            "Write Memory By Address"
        )

        if response is None:
            return

        if not response["positive"]:
            QMessageBox.warning(
                self,
                "Memory Write Rejected",
                response["description"]
            )
            return

        payload = response["payload"]

        expected_response = (
            bytes([request[1]])
            + address.to_bytes(address_length, byteorder="big")
            + memory_size.to_bytes(
                memory_size_length,
                byteorder="big"
            )
        )

        if payload == bytes([0x7D]) + expected_response:
            payload = payload[1:]

        if payload != expected_response:
            self.log(
                "ERROR: ECU returned an unexpected "
                "Write Memory By Address response."
            )
            self.log(
                f"Expected: {expected_response.hex(' ').upper()}"
            )
            self.log(
                f"Received: {payload.hex(' ').upper()}"
            )

            QMessageBox.warning(
                self,
                "Memory Write",
                "The ECU returned an unexpected response."
            )
            return

        formatted_data = data.hex(" ").upper()

        self.memory_result_label.setText(
            f"Written: {formatted_data}"
        )

        self.log(
            f"Memory write successful. "
            f"Address: 0x{address:08X}, "
            f"Size: {memory_size} bytes, "
            f"Data: {formatted_data}"
        )

        QMessageBox.information(
            self,
            "Memory Write Successful",
            f"ECU memory updated successfully.\n\n"
            f"Address: 0x{address:08X}\n"
            f"Size: {memory_size} bytes\n"
            f"Data: {formatted_data}"
        )

    # --------------------------------------------------
    # DYNAMIC DATA IDENTIFIER - SERVICE 0x2C
    # --------------------------------------------------

    def get_dynamic_did(self):
        text = self.dynamic_did_input.text().strip()

        if text.lower().startswith("0x"):
            text = text[2:]

        try:
            did = int(text, 16)
        except ValueError:
            raise ValueError(
                "Dynamic DID must be a hexadecimal value."
            )

        if not 0 <= did <= 0xFFFF:
            raise ValueError(
                "Dynamic DID must be between 0x0000 and 0xFFFF."
            )

        return did

    def get_dynamic_source_did(self):
        text = self.dynamic_source_did_input.text().strip()

        if text.lower().startswith("0x"):
            text = text[2:]

        try:
            did = int(text, 16)
        except ValueError:
            raise ValueError(
                "Source DID must be a hexadecimal value."
            )

        if not 0 <= did <= 0xFFFF:
            raise ValueError(
                "Source DID must be between 0x0000 and 0xFFFF."
            )

        return did

    def define_dynamic_did(self):
        try:
            dynamic_did = self.get_dynamic_did()
            source_did = self.get_dynamic_source_did()

            position = int(
                self.dynamic_position_input.text().strip(),
                10
            )

            memory_size = int(
                self.dynamic_size_input.text().strip(),
                10
            )

            request = UdsServices.dynamically_define_data_identifier(
                dynamic_did,
                source_did,
                position,
                memory_size
            )

        except (ValueError, TypeError) as error:
            QMessageBox.warning(
                self,
                "Invalid Dynamic DID Parameters",
                str(error)
            )
            return

        response = self.execute_request(
            request,
            "Define Dynamic DID By Identifier"
        )

        if response is None:
            return

        if not response["positive"]:
            QMessageBox.warning(
                self,
                "Dynamic DID Definition Rejected",
                response["description"]
            )
            return

        expected = bytes([
            0x01,
            (dynamic_did >> 8) & 0xFF,
            dynamic_did & 0xFF
        ])

        payload = response["payload"]

        if payload == bytes([0x6C]) + expected:
            payload = payload[1:]

        if payload != expected:
            self.log(
                "ERROR: Unexpected Define Dynamic DID response."
            )
            QMessageBox.warning(
                self,
                "Dynamic DID",
                "The ECU returned an unexpected response."
            )
            return

        self.dynamic_result_label.setText(
            f"0x{dynamic_did:04X} defined from "
            f"0x{source_did:04X}"
        )

        self.log(
            f"Dynamic DID 0x{dynamic_did:04X} defined "
            f"from DID 0x{source_did:04X}."
        )

        QMessageBox.information(
            self,
            "Dynamic DID",
            f"Dynamic DID 0x{dynamic_did:04X} "
            f"defined successfully."
        )

    def define_dynamic_did_by_memory(self):
        try:
            dynamic_did = self.get_dynamic_did()

            address_text = (
                self.dynamic_memory_address_input.text().strip()
            )

            if address_text.lower().startswith("0x"):
                address_text = address_text[2:]

            if not address_text:
                raise ValueError("Memory address cannot be empty.")

            address = int(address_text, 16)

            address_length = (
                self.dynamic_address_length_combo.currentData()
            )

            memory_size = int(
                self.dynamic_memory_size_input.text().strip(),
                10
            )

            memory_size_length = (
                self.dynamic_size_length_combo.currentData()
            )

            request = (
                UdsServices
                .dynamically_define_data_identifier_by_memory_address(
                    dynamic_did,
                    address,
                    address_length,
                    memory_size,
                    memory_size_length
                )
            )

        except (ValueError, TypeError) as error:
            QMessageBox.warning(
                self,
                "Invalid Dynamic DID Parameters",
                str(error)
            )
            return

        response = self.execute_request(
            request,
            "Define Dynamic DID By Memory Address"
        )

        if response is None:
            return

        if not response["positive"]:
            QMessageBox.warning(
                self,
                "Dynamic DID Definition Rejected",
                response["description"]
            )
            return

        expected = bytes([
            0x02,
            (dynamic_did >> 8) & 0xFF,
            dynamic_did & 0xFF
        ])

        payload = response["payload"]

        if payload == bytes([0x6C]) + expected:
            payload = payload[1:]

        if payload != expected:
            self.log(
                "ERROR: Unexpected Define Dynamic DID response."
            )
            QMessageBox.warning(
                self,
                "Dynamic DID",
                "The ECU returned an unexpected response."
            )
            return

        self.dynamic_result_label.setText(
            f"0x{dynamic_did:04X} defined at "
            f"0x{address:X}, {memory_size} bytes"
        )

        self.log(
            f"Dynamic DID 0x{dynamic_did:04X} defined "
            f"from memory address 0x{address:X}."
        )

        QMessageBox.information(
            self,
            "Dynamic DID",
            f"Dynamic DID 0x{dynamic_did:04X} "
            f"defined successfully from memory."
        )

    def read_dynamic_did(self):
        try:
            dynamic_did = self.get_dynamic_did()

            request = UdsServices.read_data_by_identifier(
                dynamic_did
            )

        except (ValueError, TypeError) as error:
            QMessageBox.warning(
                self,
                "Invalid Dynamic DID",
                str(error)
            )
            return

        response = self.execute_request(
            request,
            f"Read Dynamic DID 0x{dynamic_did:04X}"
        )

        if response is None:
            return

        if not response["positive"]:
            QMessageBox.warning(
                self,
                "Dynamic DID Read Rejected",
                response["description"]
            )
            return

        payload = response["payload"]

        expected_did = bytes([
            (dynamic_did >> 8) & 0xFF,
            dynamic_did & 0xFF
        ])

        if payload and payload[0] == 0x62:
            payload = payload[1:]

        if len(payload) < 2 or payload[:2] != expected_did:
            self.log(
                "ERROR: Unexpected Dynamic DID read response."
            )
            QMessageBox.warning(
                self,
                "Dynamic DID",
                "The ECU returned an unexpected DID."
            )
            return

        data = payload[2:]
        formatted_data = data.hex(" ").upper()

        self.dynamic_result_label.setText(
            f"0x{dynamic_did:04X}: {formatted_data}"
        )

        self.log(
            f"Dynamic DID 0x{dynamic_did:04X} read: "
            f"{formatted_data}"
        )

        QMessageBox.information(
            self,
            "Dynamic DID Read",
            f"DID: 0x{dynamic_did:04X}\n"
            f"Data: {formatted_data}"
        )

    def clear_dynamic_did(self):
        try:
            dynamic_did = self.get_dynamic_did()

            request = (
                UdsServices
                .clear_dynamically_defined_data_identifier(
                    dynamic_did
                )
            )

        except (ValueError, TypeError) as error:
            QMessageBox.warning(
                self,
                "Invalid Dynamic DID",
                str(error)
            )
            return

        response = self.execute_request(
            request,
            f"Clear Dynamic DID 0x{dynamic_did:04X}"
        )

        if response is None:
            return

        if not response["positive"]:
            QMessageBox.warning(
                self,
                "Dynamic DID Clear Rejected",
                response["description"]
            )
            return

        expected = bytes([
            0x03,
            (dynamic_did >> 8) & 0xFF,
            dynamic_did & 0xFF
        ])

        payload = response["payload"]

        if payload == bytes([0x6C]) + expected:
            payload = payload[1:]

        if payload != expected:
            self.log(
                "ERROR: Unexpected Clear Dynamic DID response."
            )
            QMessageBox.warning(
                self,
                "Dynamic DID",
                "The ECU returned an unexpected response."
            )
            return

        self.dynamic_result_label.setText(
            f"0x{dynamic_did:04X} cleared"
        )

        self.log(
            f"Dynamic DID 0x{dynamic_did:04X} cleared."
        )

        QMessageBox.information(
            self,
            "Dynamic DID",
            f"Dynamic DID 0x{dynamic_did:04X} cleared successfully."
        )

    # --------------------------------------------------
    # TESTER PRESENT - MANUAL
    # --------------------------------------------------

    def tester_present(self):
        response = self.execute_request(
            bytes([0x3E, 0x00]),
            "Tester Present"
        )

        if response is None:
            return

        if not response["positive"]:
            QMessageBox.warning(
                self,
                "Tester Present Rejected",
                response["description"]
            )
            return

        if response["payload"] != bytes([0x00]):
            self.log("ERROR: Invalid Tester Present response.")
            QMessageBox.warning(
                self,
                "Tester Present",
                "The ECU returned an unexpected response."
            )
            return

        self.log(
            "Tester Present successful. ECU is responding."
        )

        QMessageBox.information(
            self,
            "Tester Present",
            "ECU responded successfully.\n"
            "Diagnostic communication is active."
        )

    # --------------------------------------------------
    # TESTER PRESENT - AUTOMATIC
    # --------------------------------------------------

    def toggle_automatic_tester_present(self):
        if self.tester_present_timer.isActive():
            self.stop_automatic_tester_present(log_event=True)
            return

        if not self.can_manager.connected:
            QMessageBox.warning(
                self,
                "CAN Disconnected",
                "Connect to CAN before starting automatic Tester Present."
            )
            return

        if self.can_manager.receiver is None:
            QMessageBox.warning(
                self,
                "CAN Receiver",
                "The CAN receiver is not configured."
            )
            return

        self.tester_present_timer.start()

        try:
            self.auto_tester_present_button.setText(
                "Stop Automatic Tester Present"
            )
            self.auto_tester_present_status.setText(
                "Automatic: Active (2 s)"
            )
        except RuntimeError:
            self.tester_present_timer.stop()
            return

        self.log(
            "Automatic Tester Present started. Interval: 2000 ms."
        )

    def stop_automatic_tester_present(self, log_event=False):
        was_active = self.tester_present_timer.isActive()
        self.tester_present_timer.stop()

        try:
            self.auto_tester_present_button.setText(
                "Start Automatic Tester Present"
            )
        except (RuntimeError, AttributeError):
            pass

        try:
            self.auto_tester_present_status.setText(
                "Automatic: Off"
            )
        except (RuntimeError, AttributeError):
            pass

        if was_active and log_event:
            self.log("Automatic Tester Present stopped.")

    def send_automatic_tester_present(self):
        if (
            not self.can_manager.connected
            or self.can_manager.receiver is None
        ):
            self.stop_automatic_tester_present(log_event=True)
            self.log(
                "Automatic Tester Present stopped: "
                "CAN connection is unavailable."
            )
            return

        response = self.execute_request(
            bytes([0x3E, 0x00]),
            "Automatic Tester Present",
            log_traffic=False,
            show_error=False
        )

        if response is None:
            self.ecu_communication_label.setText(
                "No ECU response"
            )
            self.stop_automatic_tester_present(log_event=True)
            self.log(
                "Automatic Tester Present stopped: "
                "no valid ECU response."
            )
            return

        if not response["positive"]:
            self.log(
                "Automatic Tester Present rejected: "
                f"{response['description']}"
            )
            self.stop_automatic_tester_present(log_event=True)
            return

        if response["payload"] != bytes([0x00]):
            self.log(
                "Automatic Tester Present stopped: "
                "unexpected ECU response."
            )
            self.stop_automatic_tester_present(log_event=True)
            return

    # --------------------------------------------------
    # ECU RESET
    # --------------------------------------------------

    def reset_ecu(self):
        confirmation = QMessageBox.question(
            self,
            "Confirm ECU Reset",
            "Are you sure you want to perform a Hard Reset?",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if confirmation != QMessageBox.StandardButton.Yes:
            return

        response = self.execute_request(
            bytes([0x11, 0x01]),
            "ECU Reset - Hard Reset"
        )

        if response is None:
            return

        if not response["positive"]:
            QMessageBox.warning(
                self,
                "ECU Reset Rejected",
                response["description"]
            )
            return

        if response["payload"] != bytes([0x01]):
            self.log("ERROR: Invalid ECU Reset response.")
            QMessageBox.warning(
                self,
                "ECU Reset",
                "The ECU returned an unexpected reset response."
            )
            return

        self.stop_automatic_tester_present(log_event=True)

        self.security_seed = None
        self.session_combo.setCurrentIndex(0)

        self.rx_enabled = True
        self.tx_enabled = True
        self.communication_control_type = 0x00
        self.communication_type = 0x01
        self.communication_status_known = True

        self.update_communication_status()
        self.update_active_session(0x01)
        self.reset_routine_status()
        self.reset_output_display()

        self.security_status_label.setText("Security: Locked")
        self.dtc_table.setRowCount(0)

        self.log("ECU Hard Reset accepted.")
        self.log(
            "Diagnostic session returned to Default Session."
        )
        self.log("Security Access returned to Locked.")
        self.log("ECU communication restored: Rx and Tx enabled.")
        self.log("Routine Control states reset.")
        self.log("Input Output Control states reset.")

        QMessageBox.information(
            self,
            "ECU Reset",
            "The ECU accepted the Hard Reset request.\n\n"
            "Diagnostic session: Default (0x01)\n"
            "Security Access: Locked\n"
            "Communication: Rx and Tx enabled\n"
            "Routine Control: Reset\n"
            "Input Output Control: Reset\n"
            "Engine RPM: 0"
        )

    # --------------------------------------------------
    # SECURITY ACCESS
    # --------------------------------------------------

    def request_security_seed(self):
        self.security_seed = None
        self.security_status_label.setText("Security: Locked")

        response = self.execute_request(
            bytes([0x27, 0x01]),
            "Security Access - Request Seed"
        )

        if response is None or not response["positive"]:
            return

        payload = response["payload"]

        if len(payload) != 5 or payload[0] != 0x01:
            self.log(
                "ERROR: Invalid Security Access seed response."
            )
            return

        self.security_seed = payload[1:5]

        self.log(
            f"Security Seed received: "
            f"{self.security_seed.hex(' ').upper()}"
        )

        QMessageBox.information(
            self,
            "Security Access",
            "Seed received successfully.\n"
            f"Seed: {self.security_seed.hex(' ').upper()}\n\n"
            "Press Send Key to calculate and send the key."
        )

    def send_security_key(self):
        if self.security_seed is None:
            QMessageBox.warning(
                self,
                "Security Access",
                "Request a Seed before sending the Key."
            )
            return

        seed_value = int.from_bytes(
            self.security_seed,
            byteorder="big"
        )

        key_value = seed_value ^ self.SECURITY_KEY_MASK
        key = key_value.to_bytes(4, byteorder="big")
        request = bytes([0x27, 0x02]) + key

        response = self.execute_request(
            request,
            "Security Access - Send Key"
        )

        if response is None:
            return

        if response["positive"]:
            if response["payload"] != bytes([0x02]):
                self.log(
                    "ERROR: Invalid Security Access response."
                )
                return

            self.security_seed = None
            self.security_status_label.setText(
                "Security: Unlocked"
            )

            self.log(
                "Security Access successfully unlocked."
            )

            QMessageBox.information(
                self,
                "Security Access",
                "ECU security access unlocked successfully."
            )
        else:
            self.security_seed = None
            self.security_status_label.setText(
                "Security: Locked"
            )

            QMessageBox.warning(
                self,
                "Security Access Rejected",
                response["description"]
            )

    # --------------------------------------------------
    # READ DATA BY IDENTIFIER
    # --------------------------------------------------

    def read_did(self, did, description):
        request = bytes([
            0x22,
            (did >> 8) & 0xFF,
            did & 0xFF,
        ])

        response = self.execute_request(
            request,
            f"Read Data By Identifier 0x{did:04X}"
        )

        if response is None or not response["positive"]:
            return

        payload = response["payload"]

        if len(payload) < 3:
            self.log("ERROR: DID response is too short.")
            return

        response_did = int.from_bytes(payload[:2], "big")

        if response_did != did:
            self.log("ERROR: ECU returned an unexpected DID.")
            return

        data = payload[2:]

        if did == 0xF190:
            value = data.decode("ascii", errors="replace")
        elif did == 0xF40C and len(data) == 2:
            value = f"{int.from_bytes(data, 'big') / 4:.0f} RPM"
        elif did == 0xF405 and len(data) == 1:
            value = f"{data[0] - 40} °C"
        elif did == 0xF40D and len(data) == 1:
            value = f"{data[0]} km/h"
        else:
            value = data.hex(" ").upper()

        self.log(f"{description}: {value}")

        QMessageBox.information(
            self,
            description,
            value
        )

    # --------------------------------------------------
    # READ DIAGNOSTIC TROUBLE CODES
    # --------------------------------------------------

    def read_dtcs(self):
        status_mask = self.status_mask_combo.currentData()

        request = bytes([
            0x19,
            0x02,
            status_mask,
        ])

        response = self.execute_request(
            request,
            "Read DTC Information"
        )

        if response is None or not response["positive"]:
            return

        payload = response["payload"]

        if len(payload) < 2 or payload[0] != 0x02:
            self.log("ERROR: Invalid DTC response format.")
            return

        returned_mask = payload[1]
        dtc_data = payload[2:]

        if len(dtc_data) % 4 != 0:
            self.log("ERROR: Incomplete DTC response.")
            return

        self.dtc_table.setRowCount(0)

        dtc_count = len(dtc_data) // 4
        offset = 0

        for _ in range(dtc_count):
            code = int.from_bytes(
                dtc_data[offset:offset + 3],
                "big"
            )
            status = dtc_data[offset + 3]

            row = self.dtc_table.rowCount()
            self.dtc_table.insertRow(row)

            self.dtc_table.setItem(
                row,
                0,
                QTableWidgetItem(f"0x{code:06X}")
            )
            self.dtc_table.setItem(
                row,
                1,
                QTableWidgetItem(f"0x{status:02X}")
            )

            offset += 4

        self.log(
            f"DTC read completed. Found {dtc_count} code(s), "
            f"status availability mask 0x{returned_mask:02X}."
        )

    # --------------------------------------------------
    # CLEAR DIAGNOSTIC TROUBLE CODES
    # --------------------------------------------------

    def clear_dtcs(self):
        confirmation = QMessageBox.question(
            self,
            "Confirm DTC Clear",
            "Are you sure you want to clear all diagnostic trouble codes?",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if confirmation != QMessageBox.StandardButton.Yes:
            return

        request = bytes([0x14, 0xFF, 0xFF, 0xFF])

        response = self.execute_request(
            request,
            "Clear Diagnostic Information"
        )

        if response is None:
            return

        if response["positive"]:
            self.dtc_table.setRowCount(0)

            QMessageBox.information(
                self,
                "DTC Clear",
                "The ECU accepted the DTC clear request."
            )
        else:
            QMessageBox.warning(
                self,
                "DTC Clear Rejected",
                response["description"]
            )

    # --------------------------------------------------
    # RESPONSE LOG
    # --------------------------------------------------

    def log(self, message):
        try:
            self.response_log.appendPlainText(message)
        except (RuntimeError, AttributeError):
            pass

    # --------------------------------------------------
    # WIDGET LIFECYCLE
    # --------------------------------------------------

    def closeEvent(self, event):
        """Oprește timer-ele când fereastra este închisă."""

        self.tester_present_timer.stop()
        self.monitor_timer.stop()
        self.roe_monitor_timer.stop()

        super().closeEvent(event)
