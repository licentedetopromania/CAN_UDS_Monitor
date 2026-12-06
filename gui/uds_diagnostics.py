
import time
import csv
from html import escape as html_escape
from datetime import datetime

from pathlib import Path
from gui.brand_dialogs import QMessageBox

from can_module.section_icons import render_section_svg, SvgIconLabel
from PySide6.QtCore import Qt, QTimer, QSize, Signal, QRectF, QThread, QSettings
from PySide6.QtGui import QPixmap, QPainter, QIcon, QColor, QBrush, QPen, QPainterPath, QFont
from PySide6.QtSvg import QSvgRenderer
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
    QTextEdit,
    QScrollArea,
    QFrame,
    QSizePolicy,
    QLineEdit,
    QSpinBox,
    QFileDialog,
    QDialog,
    QDialogButtonBox,
    QAbstractItemView,
    QListWidget,
    QListWidgetItem,
)

from uds.uds_manager import UDSManager
from uds.uds_services import UdsServices
from uds.did_database import DIDDatabase
from uds.did_decoder import decode_did_value
from uds.dtc_history import DTCHistoryStore




class _LiveDataPlot(QWidget):
    """Grafic Live Data compact, adaptat paletei Light/Dark."""

    METRICS = {
        0xF40C: ("Engine RPM", "RPM"),
        0xF405: ("Coolant Temperature", "°C"),
        0xF40D: ("Vehicle Speed", "km/h"),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(205)
        self.setMinimumWidth(280)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred
        )
        self._selected_did = 0xF40C
        self._history = {did: [] for did in self.METRICS}
        self._colors = {
            "panel": "#FFFFFF",
            "header": "#EEF2F7",
            "text": "#172033",
            "muted": "#64748B",
            "secondary": "#CBD5E1",
            "success": "#16A34A",
            "primary": "#2563EB",
        }
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    def apply_theme(self, colors):
        """Primește paleta activă a aplicației."""
        if not isinstance(colors, dict):
            return

        for key in self._colors:
            value = colors.get(key)
            if isinstance(value, str) and value:
                self._colors[key] = value

        self.update()

    def clear_history(self):
        for values in self._history.values():
            values.clear()
        self.update()

    def set_metric(self, did):
        try:
            did = int(did)
        except (TypeError, ValueError):
            return

        if did in self.METRICS:
            self._selected_did = did
            self.update()

    def set_metrics(self, metrics):
        if not isinstance(metrics, dict):
            return

        old_history = self._history
        self.METRICS = dict(metrics)
        self._history = {
            did: old_history.get(did, [])
            for did in self.METRICS
        }

        if self._selected_did not in self.METRICS:
            self._selected_did = next(iter(self.METRICS), None)

        self.update()

    def add_value(self, did, value):
        if did not in self._history:
            return

        try:
            numeric_value = float(str(value).strip().split()[0])
        except (ValueError, IndexError, TypeError):
            return

        if not (
            numeric_value == numeric_value
            and abs(numeric_value) != float("inf")
        ):
            return

        values = self._history[did]
        values.append(numeric_value)
        del values[:-60]

        if did == self._selected_did:
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        colors = self._colors
        panel = QColor(colors["panel"])
        header = QColor(colors["header"])
        text = QColor(colors["text"])
        muted = QColor(colors["muted"])
        grid = QColor(colors["secondary"])
        accent = QColor(colors["success"])

        painter.fillRect(self.rect(), panel)

        if (
            self._selected_did not in self.METRICS
            or self._selected_did not in self._history
        ):
            painter.setPen(muted)
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "No Live Data metrics available"
            )
            painter.end()
            return

        title, unit = self.METRICS[self._selected_did]
        values = self._history[self._selected_did]

        # Fonturi compacte, independente de fontul global al aplicației.
        title_font = self.font()
        title_font.setPointSize(9)
        title_font.setBold(True)

        axis_font = self.font()
        axis_font.setPointSize(8)

        painter.setFont(title_font)
        painter.setPen(text)
        painter.drawText(
            QRectF(12, 5, self.width() - 24, 23),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title
        )

        painter.setFont(axis_font)

        left, right, top, bottom = 54, 14, 34, 29
        plot_width = max(1, self.width() - left - right)
        plot_height = max(1, self.height() - top - bottom)

        if values:
            low = min(values)
            high = max(values)
            spread = high - low
            padding = max(spread * 0.12, abs(high) * 0.025, 1.0)
            low -= padding
            high += padding
        else:
            low, high = 0.0, 1.0

        # Grilă și etichete pentru axa Y.
        grid.setAlpha(125)
        painter.setPen(QPen(grid, 1))

        for index in range(5):
            ratio = index / 4
            y = top + plot_height * ratio
            painter.drawLine(
                int(left), int(y),
                int(left + plot_width), int(y)
            )

            label_value = high - (high - low) * ratio
            painter.setPen(muted)
            painter.drawText(
                QRectF(1, y - 8, left - 7, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{label_value:.0f}"
            )
            painter.setPen(QPen(grid, 1))

        if not values:
            painter.setPen(muted)
            painter.drawText(
                QRectF(left, top, plot_width, plot_height),
                Qt.AlignmentFlag.AlignCenter,
                "Waiting for Live Data..."
            )
        else:
            count = len(values)
            path = QPainterPath()

            for index, value in enumerate(values):
                x = (
                    left if count == 1
                    else left + plot_width * index / (count - 1)
                )
                y = top + (high - value) * plot_height / (high - low)

                if index == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)

            painter.setPen(QPen(accent, 2))
            painter.drawPath(path)

            last_value = values[-1]
            last_x = left if count == 1 else left + plot_width
            last_y = top + (high - last_value) * plot_height / (high - low)

            painter.setBrush(QBrush(accent))
            painter.setPen(QPen(panel, 1))
            painter.drawEllipse(
                QRectF(last_x - 4, last_y - 4, 8, 8)
            )

            painter.setPen(text)
            painter.drawText(
                QRectF(left, top + 2, plot_width - 8, 17),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
                f"{last_value:.0f} {unit}"
            )

        # Axa X și informații despre istoricul păstrat.
        painter.setPen(muted)
        painter.drawText(
            QRectF(left, self.height() - 22, plot_width, 16),
            Qt.AlignmentFlag.AlignCenter,
            f"History: {len(values)}/60 samples"
        )


class _LiveDataWorker(QThread):
    value_updated = Signal(int, str)
    status_updated = Signal(str)
    activity_updated = Signal()

    def __init__(
        self, can_manager, interval_ms, p2_timeout,
        definitions, parent=None
    ):
        super().__init__(parent)
        self.can_manager = can_manager
        self.activity_callback = None
        self.interval_ms = interval_ms
        self.p2_timeout = p2_timeout
        self.definitions = [dict(item) for item in definitions]
        self._paused = False

    def set_paused(self, paused):
        self._paused = bool(paused)

    @staticmethod
    def _decode_value(did, definition, data):
        return decode_did_value(did, definition, data)

    def run(self):
        uds = UDSManager(
            can_manager=self.can_manager,
            tx_id=0x7E0,
            rx_id=0x7E8,
            p2_timeout=self.p2_timeout,
            max_response_time=15.0,
        )

        while not self.isInterruptionRequested():
            while self._paused and not self.isInterruptionRequested():
                self.msleep(100)

            if self.isInterruptionRequested():
                break

            if not self.can_manager.connected:
                self.status_updated.emit("CAN disconnected")
                break

            for definition in self.definitions:
                while self._paused and not self.isInterruptionRequested():
                    self.msleep(100)

                if self.isInterruptionRequested():
                    break

                if not self.can_manager.connected:
                    self.status_updated.emit("CAN disconnected")
                    return

                did = int(definition["did"])
                description = str(definition.get("name", f"DID {did:04X}"))

                try:
                    request = bytes([
                        0x22, (did >> 8) & 0xFF, did & 0xFF
                    ])
                    try:
                        response = uds.send_request(
                            request,
                            on_sent=self.activity_updated.emit,
                        )
                    except TypeError as error:
                        if "unexpected keyword argument 'on_sent'" not in str(error):
                            raise
                        # Compatibilitate cu implementări/mock-uri vechi.
                        response = uds.send_request(request)
                        self.activity_updated.emit()
                except RuntimeError as error:
                    if "tranzacție UDS activă" in str(error):
                        self.msleep(100)
                        continue

                    self.status_updated.emit(f"{description}: {error}")
                    break
                except Exception as error:
                    self.status_updated.emit(f"{description}: {error}")
                    break

                if not response or not response.get("positive"):
                    continue

                payload = response.get("payload", b"")
                if len(payload) < 3:
                    continue

                response_did = int.from_bytes(payload[:2], "big")
                if response_did != did:
                    continue

                value = self._decode_value(did, definition, payload[2:])
                if value is not None:
                    self.value_updated.emit(did, value)

            remaining = self.interval_ms
            while remaining > 0 and not self.isInterruptionRequested():
                if self._paused:
                    self.msleep(100)
                    continue

                delay = min(100, remaining)
                self.msleep(delay)
                remaining -= delay


class UDSDiagnostics(QWidget):
    """Interfață pentru diagnosticare UDS prin CAN."""

    uds_transaction_completed = Signal(object)

    SECURITY_KEY_MASK = 0xA5C39E71
    SECURITY_SEED_LEVEL = 0x01
    SECURITY_KEY_LEVEL = 0x02
    TESTER_PRESENT_INTERVAL_MS = 2000
    MONITOR_INTERVAL_MS = 500
    ROE_MONITOR_INTERVAL_MS = 100
    ROE_MAX_NOTIFICATIONS_PER_TICK = 20
    UDS_MAX_UNSOLICITED_PER_TICK = 20
    ECU_RESPONSE_TIMEOUT_SECONDS = 5
    S3_DEFAULT_TIMEOUT_SECONDS = 5
    S3_MIN_TIMEOUT_SECONDS = 2
    S3_MAX_TIMEOUT_SECONDS = 120
    S3_MONITOR_INTERVAL_MS = 250
    S3_WARNING_SECONDS = 1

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

    def __init__(
        self,
        can_manager,
        parent=None,
        dtc_database=None,
        get_dtc_manufacturer=None,
        get_dtc_vin=None,
        security_key_provider=None,
        security_seed_level=0x01,
        security_key_level=0x02,
    ):
        super().__init__(parent)

        self.can_manager = can_manager
        self.did_database = DIDDatabase()
        self.dtc_database = dtc_database
        self.dtc_history_store = DTCHistoryStore()
        self.get_dtc_manufacturer = get_dtc_manufacturer
        self.get_dtc_vin = get_dtc_vin
        self.icon_dir = Path(__file__).resolve().parent.parent / "assets" / "icons"
        self.uds = None
        self._live_data_worker = None
        self._live_data_active = False
        self._live_data_tester_was_active = False
        self._roe_operation_active = False
        self._response_log_theme = {
            "panel": "#FFFFFF", "text": "#172033",
            "muted": "#64748B", "primary": "#2563EB",
            "success": "#16A34A", "warning": "#B96B12",
            "danger": "#DC2626",
        }
        self.security_seed = None
        self.security_unlocked = False
        self.security_seed_received_at = None
        self.security_status_unknown = False
        self.security_last_operation = "None"
        self.security_last_result = "Not performed"
        self.security_seed_status = "Not requested"
        self.security_key_provider = security_key_provider
        self.security_seed_level = int(security_seed_level)
        self.security_key_level = int(security_key_level)

        if not 1 <= self.security_seed_level <= 0x7F:
            raise ValueError('Security Seed level invalid.')
        if not 1 <= self.security_key_level <= 0x7F:
            raise ValueError('Security Key level invalid.')
        if self.security_seed_level == self.security_key_level:
            raise ValueError('Seed level și Key level trebuie să fie diferite.')
        if security_key_provider is not None and not callable(security_key_provider):
            raise TypeError('security_key_provider trebuie să fie callable.')

        self.active_session = None
        self.last_ecu_response_at = None
        self.s3_timeout_seconds = self.S3_DEFAULT_TIMEOUT_SECONDS
        self.last_session_activity_at = None
        self._s3_warning_shown = False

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
        self.routine_status_records = {
            routine_id: b""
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
        self._tester_present_consecutive_failures = 0
        self.TESTER_PRESENT_MAX_FAILURES = 3

        self.security_seed_timer = QTimer(self)
        self.security_seed_timer.setInterval(1000)
        self.security_seed_timer.timeout.connect(
            self.update_security_seed_age
        )

        self.s3_session_timer = QTimer(self)
        self.s3_session_timer.setInterval(self.S3_MONITOR_INTERVAL_MS)
        self.s3_session_timer.timeout.connect(self.update_s3_session_status)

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
        self.roe_monitor_timer.timeout.connect(
            self.poll_unsolicited_uds_responses
        )

        self.setup_ui()

        self.monitor_timer.start()
        self.roe_monitor_timer.start()

    # --------------------------------------------------
    # USER INTERFACE
    # --------------------------------------------------


    def load_svg_icon(self, name, size=QSize(20, 20)):
        """Încarcă o pictogramă SVG și o transformă în QIcon."""
        icon_path = self.icon_dir / f"{name}.svg"

        if not icon_path.exists():
            return QIcon()

        renderer = QSvgRenderer(str(icon_path))
        if not renderer.isValid():
            return QIcon()

        pixmap = QPixmap(size)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        renderer.render(painter, QRectF(pixmap.rect()))
        painter.end()

        return QIcon(pixmap)

    def add_section_header(self, layout, text, icon_name):
        """Adaugă un antet vizual cu pictogramă SVG."""
        header = QFrame()
        header.setObjectName("udsSectionHeader")
        header.setMinimumHeight(46)

        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(12, 7, 12, 7)
        header_layout.setSpacing(1.5)

        icon_label = SvgIconLabel(

            self.icon_dir / f"{icon_name}.svg", (24, 24)

        )

        title_label = QLabel(text)
        title_label.setObjectName("sectionTitle")

        header_layout.addWidget(icon_label)
        header_layout.addWidget(title_label)
        header_layout.addStretch()

        layout.addWidget(header)

    def create_section_card(self, parent_layout, title, icon_name):
        """Creează un card vizual pentru o secțiune UDS."""
        card = QFrame()
        card.setObjectName("udsCard")

        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 12, 14, 14)
        card_layout.setSpacing(10)

        self.add_section_header(card_layout, title, icon_name)
        parent_layout.addWidget(card)

        return card_layout

    def setup_ui(self):
        from PySide6.QtWidgets import QTabWidget, QTabBar, QStackedWidget
        from PySide6.QtGui import QFont

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(8)

        self.add_section_header(
            main_layout, "UDS Diagnostics", "diagnostics"
        )

        self.diagnostics_tabs = QTabWidget()
        self.diagnostics_tabs.setDocumentMode(True)
        main_layout.addWidget(self.diagnostics_tabs)

        self._uds_tab_layouts = {}

        tab_definitions = [
            ("sessions", "SESSIONS", "diagnostics"),
            ("communication", "COMMUNICATION", "transmit"),
            ("ecu_control", "ECU CONTROL", "ecu"),
            ("data_memory", "DATA MEMORY", "dashboard"),
            ("security_dtc", "SECURITY DTC", "error"),
            ("advanced_logs", "ADVANCED LOGS", "logs"),
        ]

        for key, title, icon_name in tab_definitions:
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(18, 18, 18, 20)
            page_layout.setSpacing(10)

            if key == "data_memory":
                # Bara de navigare rămâne fixă, în afara zonelor derulabile.
                subtab_bar = QTabBar()
                subtab_bar.setObjectName("dataMemorySubTabs")
                subtab_bar.setShape(QTabBar.Shape.RoundedNorth)
                subtab_bar.setDrawBase(False)
                subtab_bar.setExpanding(False)
                subtab_bar.setIconSize(QSize(18, 18))

                page_layout.addWidget(subtab_bar)

                subtab_stack = QStackedWidget()
                page_layout.addWidget(subtab_stack)

                memory_subtabs = (
                    ("READ LIVE", "read_live", "data_memory_read_live"),
                    ("DID OPERATIONS", "did_operations", "data_memory_did_ops"),
                    ("MEMORY", "memory_access", "data_memory_access"),
                )

                for subtab_title, icon_name, layout_key in memory_subtabs:
                    subtab_page = QWidget()
                    subtab_page_layout = QVBoxLayout(subtab_page)
                    subtab_page_layout.setContentsMargins(0, 0, 0, 0)
                    subtab_page_layout.setSpacing(0)

                    subtab_scroll = QScrollArea()
                    subtab_scroll.setWidgetResizable(True)
                    subtab_scroll.setFrameShape(QFrame.Shape.NoFrame)
                    subtab_scroll.setHorizontalScrollBarPolicy(
                        Qt.ScrollBarPolicy.ScrollBarAsNeeded
                    )
                    subtab_scroll.setVerticalScrollBarPolicy(
                        Qt.ScrollBarPolicy.ScrollBarAsNeeded
                    )

                    subtab_content = QWidget()
                    subtab_content.setMinimumWidth(0)
                    subtab_layout = QVBoxLayout(subtab_content)
                    subtab_layout.setContentsMargins(0, 0, 0, 0)
                    subtab_layout.setSpacing(16)

                    subtab_scroll.setWidget(subtab_content)
                    subtab_page_layout.addWidget(subtab_scroll)
                    subtab_stack.addWidget(subtab_page)

                    self._uds_tab_layouts[layout_key] = subtab_layout
                    subtab_bar.addTab(
                        self.load_svg_icon(icon_name, QSize(20, 20)),
                        subtab_title,
                    )

                subtab_bar.currentChanged.connect(
                    subtab_stack.setCurrentIndex
                )

                # Compatibilitate pentru eventuale referințe vechi.
                self._uds_tab_layouts[key] = self._uds_tab_layouts[
                    "data_memory_read_live"
                ]

            else:
                scroll = QScrollArea()
                scroll.setWidgetResizable(True)
                scroll.setFrameShape(QFrame.Shape.NoFrame)
                scroll.setHorizontalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAsNeeded
                )
                scroll.setVerticalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAsNeeded
                )

                content = QWidget()
                content.setMinimumWidth(0)
                content_layout = QVBoxLayout(content)
                content_layout.setContentsMargins(0, 0, 0, 0)
                content_layout.setSpacing(16)

                scroll.setWidget(content)
                page_layout.addWidget(scroll)

                self._uds_tab_layouts[key] = content_layout

            self.diagnostics_tabs.addTab(
                page, self.load_svg_icon(icon_name, QSize(20, 20)), title
            )

        layout = self._uds_tab_layouts["sessions"]

        # DIAGNOSTIC SESSION

        session_card_layout = self.create_section_card(
            self._uds_tab_layouts["sessions"], "Diagnostic Session", "diagnostics"
        )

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
        session_card_layout.addLayout(session_layout)

        # UDS SESSION MONITOR

        monitor_card_layout = self.create_section_card(
            self._uds_tab_layouts["sessions"], "UDS Session Monitor", "monitor"
        )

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

        monitor_layout.addWidget(QLabel("S3 Server Timeout:"), 3, 0)
        self.s3_timeout_spin = QSpinBox()
        self.s3_timeout_spin.setRange(
            self.S3_MIN_TIMEOUT_SECONDS,
            self.S3_MAX_TIMEOUT_SECONDS
        )
        self.s3_timeout_spin.setValue(self.S3_DEFAULT_TIMEOUT_SECONDS)
        self.s3_timeout_spin.setSuffix(" s")
        self.s3_timeout_spin.setToolTip(
            "Local S3 timeout estimate. Configure according to ECU documentation."
        )
        self.s3_timeout_spin.valueChanged.connect(
            self._on_s3_timeout_changed
        )
        monitor_layout.addWidget(self.s3_timeout_spin, 3, 1)

        monitor_layout.addWidget(
            QLabel("Session Time Remaining:"), 4, 0
        )
        self.session_remaining_label = QLabel("--")
        monitor_layout.addWidget(
            self.session_remaining_label, 4, 1
        )

        monitor_card_layout.addLayout(monitor_layout)

        # COMMUNICATION CONTROL

        communication_card_layout = self.create_section_card(
            self._uds_tab_layouts["communication"], "Communication Control", "transmit"
        )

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
        communication_card_layout.addLayout(communication_layout)

        # ECU COMMUNICATION STATUS

        status_card_layout = self.create_section_card(
            self._uds_tab_layouts["communication"], "ECU Communication Status", "ecu"
        )

        status_layout = QGridLayout()
        status_layout.setHorizontalSpacing(15)
        status_layout.setVerticalSpacing(8)

        status_layout.addWidget(QLabel("Rx Status:"), 0, 0)
        self.rx_status_label = QLabel("Unknown")
        self.rx_status_label.setObjectName("udsStatusUnknown")
        status_layout.addWidget(self.rx_status_label, 0, 1)

        status_layout.addWidget(QLabel("Tx Status:"), 1, 0)
        self.tx_status_label = QLabel("Unknown")
        self.tx_status_label.setObjectName("udsStatusUnknown")
        status_layout.addWidget(self.tx_status_label, 1, 1)

        status_layout.addWidget(QLabel("Control Type:"), 2, 0)
        self.control_type_status_label = QLabel("Unknown")
        self.control_type_status_label.setObjectName("udsInfoValue")
        status_layout.addWidget(
            self.control_type_status_label, 2, 1
        )

        status_layout.addWidget(
            QLabel("Communication Type:"), 3, 0
        )
        self.communication_type_status_label = QLabel("Unknown")
        self.communication_type_status_label.setObjectName("udsInfoValue")
        status_layout.addWidget(
            self.communication_type_status_label, 3, 1
        )

        status_card_layout.addLayout(status_layout)

        # ROUTINE CONTROL

        routine_card_layout = self.create_section_card(
            self._uds_tab_layouts["ecu_control"], "Routine Control", "diagnostics"
        )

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

        routine_layout.addWidget(
            QLabel("Routine ID (HEX):"), 4, 0
        )
        self.routine_id_input = QLineEdit()
        self.routine_id_input.setMaxLength(4)
        self.routine_id_input.setPlaceholderText("0000 - FFFF")
        initial_routine_id = self.routine_combo.currentData()
        if initial_routine_id is not None:
            self.routine_id_input.setText(f"{initial_routine_id:04X}")
        routine_layout.addWidget(
            self.routine_id_input, 4, 1, 1, 2
        )

        routine_layout.addWidget(
            QLabel("Routine Parameters (HEX):"), 5, 0
        )
        self.routine_parameters_input = QLineEdit()
        self.routine_parameters_input.setPlaceholderText(
            "Optional, e.g. 01 02 FF"
        )
        routine_layout.addWidget(
            self.routine_parameters_input, 5, 1, 1, 2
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
        self.routine_status_label.setObjectName("udsRoutineIdle")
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
            self._on_routine_selected
        )
        self.routine_id_input.textChanged.connect(
            self.update_routine_display
        )
        routine_card_layout.addLayout(routine_layout)

        # INPUT OUTPUT CONTROL - SERVICE 0x2F

        output_card_layout = self.create_section_card(
            self._uds_tab_layouts["ecu_control"], "Input / Output Control", "ecu"
        )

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
        output_card_layout.addLayout(output_layout)

        # MEMORY ACCESS - SERVICES 0x23 AND 0x3D

        memory_card_layout = self.create_section_card(
            self._uds_tab_layouts["data_memory_access"], "Memory Access", "dashboard"
        )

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
        memory_buttons.setSpacing(12)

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
        self.memory_result_label.setObjectName("udsMemoryResult")
        self.memory_result_label.setWordWrap(True)
        memory_layout.addWidget(
            self.memory_result_label, 6, 1
        )

        memory_card_layout.addLayout(memory_layout)

        # DYNAMIC DATA IDENTIFIER - SERVICE 0x2C

        dynamic_card_layout = self.create_section_card(
            self._uds_tab_layouts["data_memory_access"], "Dynamic Data Identifier", "dashboard"
        )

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
        self.dynamic_result_label.setObjectName("udsDynamicResult")
        self.dynamic_result_label.setWordWrap(True)

        dynamic_layout.addWidget(
            self.dynamic_result_label, 11, 1
        )

        dynamic_card_layout.addLayout(dynamic_layout)

        # SESSION MAINTENANCE - TESTER PRESENT

        tester_card_layout = self.create_section_card(
            self._uds_tab_layouts["sessions"], "Session Maintenance", "monitor"
        )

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
        self.auto_tester_present_status.setObjectName(
            "udsTesterOff"
        )

        tester_layout.addWidget(self.tester_present_button)
        tester_layout.addWidget(
            self.auto_tester_present_button
        )
        tester_layout.addWidget(
            self.auto_tester_present_status
        )
        tester_layout.addStretch()

        tester_card_layout.addLayout(tester_layout)

        # ECU RESET

        reset_card_layout = self.create_section_card(
            self._uds_tab_layouts["ecu_control"], "ECU Reset", "error"
        )

        reset_layout = QHBoxLayout()

        reset_layout.addWidget(QLabel("Reset Type:"))

        self.reset_type_combo = QComboBox()
        self.reset_type_combo.addItem("Hard Reset (0x01)", 0x01)
        self.reset_type_combo.addItem("Key Off / On Reset (0x02)", 0x02)
        self.reset_type_combo.addItem("Soft Reset (0x03)", 0x03)

        self.reset_button = QPushButton("Reset ECU")
        self.reset_button.setObjectName("udsResetButton")
        self.reset_button.clicked.connect(self.reset_ecu)

        reset_layout.addWidget(self.reset_type_combo)
        reset_layout.addWidget(self.reset_button)
        reset_layout.addStretch()
        reset_card_layout.addLayout(reset_layout)

        # ECU DATA

        data_card_layout = self.create_section_card(
            self._uds_tab_layouts["data_memory_read_live"], "ECU Data", "receive"
        )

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

        data_card_layout.addLayout(data_layout)

        # ECU DATA VALUES
        self.ecu_vin_value_label = QLabel("VIN: --")
        self.ecu_rpm_value_label = QLabel("Engine RPM: --")
        self.ecu_temperature_value_label = QLabel("Coolant Temperature: --")
        self.ecu_speed_value_label = QLabel("Vehicle Speed: --")

        for value_label in (
            self.ecu_vin_value_label,
            self.ecu_rpm_value_label,
            self.ecu_temperature_value_label,
            self.ecu_speed_value_label,
        ):
            value_label.setObjectName("udsEcuDataValue")
            value_label.setMinimumHeight(38)
            value_label.setWordWrap(True)

        data_card_layout.addWidget(self.ecu_vin_value_label)

        ecu_values_layout = QGridLayout()
        ecu_values_layout.setHorizontalSpacing(10)
        ecu_values_layout.setVerticalSpacing(8)
        ecu_values_layout.addWidget(self.ecu_rpm_value_label, 0, 0)
        ecu_values_layout.addWidget(self.ecu_temperature_value_label, 0, 1)
        ecu_values_layout.addWidget(self.ecu_speed_value_label, 1, 0, 1, 2)
        data_card_layout.addLayout(ecu_values_layout)

        # LIVE DATA CONTROLS
        live_data_layout = QHBoxLayout()
        live_data_layout.setSpacing(8)

        self.live_data_start_button = QPushButton("Start Live Data")
        self.live_data_stop_button = QPushButton("Stop Live Data")
        self.live_data_stop_button.setEnabled(False)

        # LIVE_DATA_INDIVIDUAL_BUTTON_STYLES
        # Stiluri locale: afectează exclusiv aceste două butoane.
        self.live_data_start_button.setStyleSheet("""
            QPushButton {
                background-color: #16A34A;
                color: white;
                font-weight: 700;
                border: 1px solid #15803D;
                border-radius: 6px;
                padding: 8px 14px;
            }
            QPushButton:hover {
                background-color: #15803D;
            }
            QPushButton:pressed {
                background-color: #166534;
            }
            QPushButton:disabled {
                background-color: #166534;
                color: #E5E7EB;
                border: 1px solid #14532D;
            }
        """)

        self.live_data_stop_button.setStyleSheet("""
            QPushButton {
                background-color: #DC2626;
                color: white;
                font-weight: 700;
                border: 1px solid #B91C1C;
                border-radius: 6px;
                padding: 8px 14px;
            }
            QPushButton:hover {
                background-color: #B91C1C;
            }
            QPushButton:pressed {
                background-color: #991B1B;
            }
            QPushButton:disabled {
                background-color: #991B1B;
                color: #E5E7EB;
                border: 1px solid #7F1D1D;
            }
        """)

        self.live_data_interval_input = QSpinBox()
        self.live_data_interval_input.setRange(500, 10000)
        self.live_data_interval_input.setSingleStep(500)
        self.live_data_interval_input.setValue(2000)
        self.live_data_interval_input.setSuffix(" ms")

        # LIVE_DATA_HEX_TYPOGRAPHY
        # Match CAN Transmit HEX Data: Menlo, 14pt.
        self.live_data_interval_input.setStyleSheet("""
            QSpinBox {
                font-family: Menlo, monospace;
                font-size: 14pt;
                padding-left: 7px;
                padding-right: 24px;
                padding-top: 6px;
                padding-bottom: 6px;
                min-height: 42px;
            }
        """)

        self.live_data_status_label = QLabel("Live Data: Stopped")

        self.live_data_pause_button = QPushButton("Pause")
        self.live_data_pause_button.setEnabled(False)
        self.live_data_pause_button.setStyleSheet("""

            QPushButton {
                background-color: #D97706;
                color: white;
                border: 1px solid #B45309;
                border-radius: 6px;
                padding: 8px 14px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #B45309; }
            QPushButton:pressed { background-color: #92400E; }
            QPushButton:disabled { background-color: #64748B; }
        
        """)
        self.live_data_pause_button.clicked.connect(
            self.toggle_live_data_pause
        )

        self.live_data_clear_button = QPushButton("Clear History")
        self.live_data_clear_button.setStyleSheet("""

            QPushButton {
                background-color: #64748B;
                color: white;
                border: 1px solid #475569;
                border-radius: 6px;
                padding: 8px 14px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #475569; }
            QPushButton:pressed { background-color: #334155; }
            QPushButton:disabled { background-color: #94A3B8; }
        
        """)
        self.live_data_clear_button.clicked.connect(
            self.clear_live_data_history
        )

        self.live_data_start_button.clicked.connect(self.start_live_data)
        self.live_data_stop_button.clicked.connect(self.stop_live_data)

        live_data_layout.addWidget(self.live_data_start_button)
        live_data_layout.addWidget(self.live_data_stop_button)
        live_data_layout.addWidget(self.live_data_interval_input)
        live_data_layout.addWidget(self.live_data_pause_button)
        live_data_layout.addWidget(self.live_data_clear_button)

        self.live_data_export_button = QPushButton("Export CSV")
        self.live_data_export_button.clicked.connect(
            self.export_live_data_csv
        )
        live_data_layout.addWidget(self.live_data_export_button)
        live_data_layout.addWidget(self.live_data_status_label)

        data_card_layout.addLayout(live_data_layout)

        # LIVE DATA DID SELECTION AND VALUES
        live_data_database_layout = QHBoxLayout()
        live_data_database_layout.setSpacing(10)

        live_data_did_column = QVBoxLayout()
        live_data_did_column.addWidget(QLabel("DIDs to monitor:"))

        self.live_data_did_list = QListWidget()
        self.live_data_did_list.setMaximumHeight(125)
        self.live_data_did_list.setMinimumWidth(230)
        live_data_did_column.addWidget(self.live_data_did_list)

        live_data_values_column = QVBoxLayout()
        live_data_values_column.addWidget(QLabel("Live values:"))

        self.live_data_values_table = QTableWidget(0, 5)
        self.live_data_values_table.setHorizontalHeaderLabels(
            ["DID", "Name", "Value", "Last update", "State"]
        )
        self.live_data_values_table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignCenter
        )
        self.live_data_values_table.verticalHeader().setVisible(False)
        self.live_data_values_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.live_data_values_table.setSelectionMode(
            QAbstractItemView.SelectionMode.NoSelection
        )
        self.live_data_values_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.live_data_values_table.setMinimumHeight(90)
        self.live_data_values_table.setMaximumHeight(180)
        self.live_data_values_table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.live_data_values_table.setSizeAdjustPolicy(
            QAbstractItemView.SizeAdjustPolicy.AdjustToContents
        )
        live_data_values_column.addWidget(self.live_data_values_table)

        live_data_database_layout.addLayout(live_data_did_column, 1)
        live_data_database_layout.addLayout(live_data_values_column, 2)
        data_card_layout.addLayout(live_data_database_layout)

        self._live_data_value_rows = {}
        self._live_data_last_seen = {}
        self._live_data_paused = False
        self._live_data_csv_history = []

        self._live_data_state_timer = QTimer(self)
        self._live_data_state_timer.setInterval(1000)
        self._live_data_state_timer.timeout.connect(
            self._refresh_live_data_stale_states
        )
        self._live_data_state_timer.start()

        # LIVE DATA HISTORY GRAPH
        live_data_graph_controls = QHBoxLayout()
        live_data_graph_controls.addWidget(QLabel("Graph parameter:"))

        self.live_data_graph_combo = QComboBox()

        self.live_data_plot = _LiveDataPlot()
        self.live_data_graph_combo.currentIndexChanged.connect(
            lambda _index: self.live_data_plot.set_metric(
                self.live_data_graph_combo.currentData()
            )
        )

        live_data_graph_controls.addWidget(
            self.live_data_graph_combo
        )
        live_data_graph_controls.addStretch()
        data_card_layout.addLayout(live_data_graph_controls)
        data_card_layout.addWidget(self.live_data_plot)


        # WRITE DATA BY IDENTIFIER - SERVICE 0x2E

        write_did_card_layout = self.create_section_card(
            self._uds_tab_layouts["data_memory_did_ops"], "Write Data By Identifier", "transmit"
        )

        write_did_layout = QHBoxLayout()
        write_did_layout.setSpacing(10)

        self.write_did_combo = QComboBox()
        self.write_did_combo.setObjectName("udsWriteDidCombo")
        self.write_did_combo.setMinimumHeight(40)
        self.write_did_combo.addItem("Engine RPM (F40C)", 0xF40C)
        self.write_did_combo.addItem(
            "Coolant Temperature (F405)", 0xF405
        )
        self.write_did_combo.addItem(
            "Vehicle Speed (F40D)", 0xF40D
        )
        self.write_did_combo.addItem("Voltage (F40F)", 0xF40F)

        self.write_did_input = QLineEdit()
        self.write_did_input.setObjectName("udsWriteDidInput")
        self.write_did_input.setMinimumHeight(40)
        self.write_did_input.setPlaceholderText(
            "Enter value to write"
        )

        self.write_did_button = QPushButton("Write DID")
        self.write_did_button.setObjectName("udsWriteDidButton")
        self.write_did_button.setMinimumHeight(40)
        self.write_did_button.clicked.connect(self.write_did)

        write_did_layout.addWidget(self.write_did_combo)
        write_did_layout.addWidget(self.write_did_input)
        write_did_layout.addWidget(self.write_did_button)

        write_did_card_layout.addLayout(write_did_layout)

        # LOCAL DID DATABASE AND EDITOR
        did_db_layout = self.create_section_card(
            self._uds_tab_layouts["data_memory_did_ops"],
            "DID Database & Editor",
            "dashboard",
        )

        self.did_database_table = QTableWidget(0, 6)
        self.did_database_table.setHorizontalHeaderLabels([
            "DID", "Name", "Length", "Format", "Access", "Origin"
        ])
        self.did_database_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.did_database_table.setSelectionMode(
            QTableWidget.SelectionMode.SingleSelection
        )
        self.did_database_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.did_database_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.did_database_table.horizontalHeader().setStretchLastSection(True)
        self.did_database_table.setMinimumHeight(190)
        self.did_database_table.itemSelectionChanged.connect(
            self._did_editor_selection_changed
        )
        did_db_layout.addWidget(self.did_database_table)

        did_editor_grid = QGridLayout()
        did_editor_grid.addWidget(QLabel("DID (HEX):"), 0, 0)
        self.did_editor_id = QLineEdit()
        self.did_editor_id.setPlaceholderText("F123")
        did_editor_grid.addWidget(self.did_editor_id, 0, 1)

        did_editor_grid.addWidget(QLabel("Name:"), 0, 2)
        self.did_editor_name = QLineEdit()
        self.did_editor_name.setPlaceholderText("Custom parameter")
        did_editor_grid.addWidget(self.did_editor_name, 0, 3)

        did_editor_grid.addWidget(QLabel("Length (bytes):"), 1, 0)
        self.did_editor_length = QSpinBox()
        self.did_editor_length.setRange(1, 4095)
        self.did_editor_length.setValue(1)
        did_editor_grid.addWidget(self.did_editor_length, 1, 1)

        did_editor_grid.addWidget(QLabel("Format:"), 1, 2)
        self.did_editor_format = QComboBox()
        self.did_editor_format.addItems(DIDDatabase.FORMATS)
        did_editor_grid.addWidget(self.did_editor_format, 1, 3)

        did_editor_grid.addWidget(QLabel("Access:"), 2, 0)
        self.did_editor_access = QComboBox()
        self.did_editor_access.addItems(DIDDatabase.ACCESS)
        did_editor_grid.addWidget(self.did_editor_access, 2, 1)

        did_db_layout.addLayout(did_editor_grid)

        did_editor_buttons = QHBoxLayout()
        self.did_editor_add_button = QPushButton("Add")
        self.did_editor_edit_button = QPushButton("Save Changes")
        self.did_editor_delete_button = QPushButton("Delete")
        self.did_editor_clear_button = QPushButton("Clear Fields")
        self.did_editor_read_button = QPushButton("Read Selected DID")

        did_button_styles = {
            "add": """
                QPushButton { background-color: #16A34A; color: white; border: 1px solid #15803D; border-radius: 6px; padding: 8px 14px; font-weight: bold; }
                QPushButton:hover { background-color: #15803D; }
                QPushButton:pressed { background-color: #166534; }
                QPushButton:disabled { background-color: #64748B; }
            """,
            "edit": """
                QPushButton { background-color: #2563EB; color: white; border: 1px solid #1D4ED8; border-radius: 6px; padding: 8px 14px; font-weight: bold; }
                QPushButton:hover { background-color: #1D4ED8; }
                QPushButton:pressed { background-color: #1E40AF; }
                QPushButton:disabled { background-color: #64748B; }
            """,
            "delete": """
                QPushButton { background-color: #DC2626; color: white; border: 1px solid #B91C1C; border-radius: 6px; padding: 8px 14px; font-weight: bold; }
                QPushButton:hover { background-color: #B91C1C; }
                QPushButton:pressed { background-color: #991B1B; }
                QPushButton:disabled { background-color: #64748B; }
            """,
            "clear": """
                QPushButton { background-color: #64748B; color: white; border: 1px solid #475569; border-radius: 6px; padding: 8px 14px; font-weight: bold; }
                QPushButton:hover { background-color: #475569; }
                QPushButton:pressed { background-color: #334155; }
                QPushButton:disabled { background-color: #94A3B8; }
            """,
            "read": """
                QPushButton { background-color: #0891B2; color: white; border: 1px solid #0E7490; border-radius: 6px; padding: 8px 14px; font-weight: bold; }
                QPushButton:hover { background-color: #0E7490; }
                QPushButton:pressed { background-color: #155E75; }
                QPushButton:disabled { background-color: #64748B; }
            """,
        }

        self.did_editor_add_button.setStyleSheet(did_button_styles["add"])
        self.did_editor_edit_button.setStyleSheet(did_button_styles["edit"])
        self.did_editor_delete_button.setStyleSheet(did_button_styles["delete"])
        self.did_editor_clear_button.setStyleSheet(did_button_styles["clear"])
        self.did_editor_read_button.setStyleSheet(did_button_styles["read"])

        self.did_editor_add_button.clicked.connect(self.add_did_definition)
        self.did_editor_edit_button.clicked.connect(self.edit_did_definition)
        self.did_editor_delete_button.clicked.connect(self.delete_did_definition)
        self.did_editor_clear_button.clicked.connect(self.clear_did_editor)
        self.did_editor_read_button.clicked.connect(self.read_selected_did)

        for button in (
            self.did_editor_add_button,
            self.did_editor_edit_button,
            self.did_editor_delete_button,
            self.did_editor_clear_button,
            self.did_editor_read_button,
        ):
            did_editor_buttons.addWidget(button)

        did_db_layout.addLayout(did_editor_buttons)
        self.refresh_did_database_table()


        # SECURITY ACCESS

        security_card_layout = self.create_section_card(
            self._uds_tab_layouts["security_dtc"], "Security Access", "diagnostics"
        )

        security_layout = QHBoxLayout()
        security_layout.setSpacing(10)

        self.security_algorithm_combo = QComboBox()
        self.security_algorithm_combo.setObjectName("udsSecurityAlgorithmCombo")
        self.security_algorithm_combo.addItem("No provider", "none")
        self.security_algorithm_combo.addItem("Legacy XOR (demo)", "legacy_xor")
        self.security_algorithm_combo.addItem("Custom provider", "custom")

        self.configure_security_provider_button = QPushButton(
            "Configure Provider"
        )
        self.configure_security_provider_button.setObjectName(
            "udsConfigureSecurityProviderButton"
        )
        self.configure_security_provider_button.setMinimumWidth(155)
        self.configure_security_provider_button.setVisible(False)
        self.configure_security_provider_button.clicked.connect(
            self.configure_security_provider
        )

        self.request_seed_button = QPushButton("Request Seed")
        self.request_seed_button.setObjectName("udsRequestSeedButton")
        self.request_seed_button.setMinimumHeight(40)
        self.send_key_button = QPushButton("Send Key")
        self.send_key_button.setObjectName("udsSendKeyButton")
        self.send_key_button.setMinimumHeight(40)
        self.send_key_button.setEnabled(False)
        self.send_key_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.send_key_button.setAutoDefault(False)
        self.send_key_button.setDefault(False)

        self.request_seed_button.clicked.connect(
            self.request_security_seed
        )
        self.send_key_button.clicked.connect(
            self.send_security_key
        )
        self.security_algorithm_combo.currentIndexChanged.connect(
            self._update_security_controls
        )

        security_layout.addWidget(self.security_algorithm_combo)
        security_layout.addWidget(self.configure_security_provider_button)
        security_layout.addWidget(self.request_seed_button)
        security_layout.addWidget(self.send_key_button)

        self.security_status_label = QLabel("Security: Locked")
        self.security_status_label.setObjectName("udsSecurityLocked")
        self.security_status_label.setMinimumHeight(36)
        security_layout.addWidget(self.security_status_label)
        security_layout.addStretch()

        security_card_layout.addLayout(security_layout)

        security_details_layout = QGridLayout()
        security_details_layout.setHorizontalSpacing(15)
        security_details_layout.setVerticalSpacing(8)

        security_details_layout.addWidget(
            QLabel("Security Level:"), 0, 0
        )
        self.security_level_detail_label = QLabel(
            f"Locked (required: 0x{self.security_key_level:02X})"
        )
        security_details_layout.addWidget(
            self.security_level_detail_label, 0, 1
        )

        security_details_layout.addWidget(
            QLabel("Seed Status:"), 1, 0
        )
        self.security_seed_detail_label = QLabel("Not requested")
        security_details_layout.addWidget(
            self.security_seed_detail_label, 1, 1
        )

        security_details_layout.addWidget(
            QLabel("Last Operation:"), 2, 0
        )
        self.security_operation_detail_label = QLabel("None")
        security_details_layout.addWidget(
            self.security_operation_detail_label, 2, 1
        )

        security_details_layout.addWidget(
            QLabel("Last Result:"), 3, 0
        )
        self.security_result_detail_label = QLabel("Not performed")
        security_details_layout.addWidget(
            self.security_result_detail_label, 3, 1
        )

        security_card_layout.addLayout(security_details_layout)

        security_details_layout.addWidget(QLabel("Seed Age:"), 4, 0)
        self.security_seed_age_label = QLabel("--:--")
        security_details_layout.addWidget(self.security_seed_age_label, 4, 1)
        self._update_security_controls()

        # DIAGNOSTIC TROUBLE CODES

        dtc_card_layout = self.create_section_card(
            self._uds_tab_layouts["security_dtc"], "Diagnostic Trouble Codes", "error"
        )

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
        self.dtc_history_button = QPushButton("DTC History")
        self.dtc_history_button.setObjectName("dtcHistoryButton")
        self.dtc_history_button.setStyleSheet("""
            QPushButton {
                background-color: #2563EB;
                color: white;
                border: 1px solid #1D4ED8;
                border-radius: 6px;
                padding: 7px 13px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #1D4ED8;
            }
            QPushButton:pressed {
                background-color: #1E40AF;
            }
        """)
        self.dtc_history_button.clicked.connect(self.show_dtc_history)

        self.export_dtc_report_button = QPushButton("Export Report")
        self.export_dtc_report_button.setObjectName("exportDtcReportButton")
        self.export_dtc_report_button.setStyleSheet("""
            QPushButton {
                background-color: #15803D;
                color: white;
                border: 1px solid #166534;
                border-radius: 6px;
                padding: 7px 13px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #166534;
            }
            QPushButton:pressed {
                background-color: #14532D;
            }
        """)
        self.export_dtc_report_button.clicked.connect(self.export_dtc_history_report)

        self.freeze_frame_record_spin = QSpinBox()
        self.freeze_frame_record_spin.setObjectName(
            "udsFreezeFrameRecordNumber"
        )
        self.freeze_frame_record_spin.setRange(0, 255)
        self.freeze_frame_record_spin.setValue(1)
        self.freeze_frame_record_spin.setToolTip(
            "UDS Snapshot record number (0-255)"
        )
        self.freeze_frame_record_spin.setFont(QFont("Menlo", 14))
        self.freeze_frame_record_spin.setStyleSheet("""
            QSpinBox {
                font-family: Menlo, monospace;
                font-size: 14pt;
                padding-left: 7px;
                padding-right: 24px;
                padding-top: 6px;
                padding-bottom: 6px;
                min-height: 42px;
            }
        """)

        self.read_dtc_freeze_frame_button = QPushButton(
            "Read Freeze Frame"
        )
        self.read_dtc_freeze_frame_button.setObjectName(
            "udsReadDtcFreezeFrameButton"
        )
        self.read_dtc_freeze_frame_button.setStyleSheet("""
            QPushButton {
                background-color: #16A34A;
                color: white;
                font-weight: 700;
                border: 1px solid #15803D;
                border-radius: 6px;
                padding: 8px 14px;
            }
            QPushButton:hover {
                background-color: #15803D;
            }
            QPushButton:pressed {
                background-color: #166534;
            }
            QPushButton:disabled {
                background-color: #166534;
                color: #E5E7EB;
                border: 1px solid #14532D;
            }
        """)
        self.read_dtc_freeze_frame_button.clicked.connect(
            self.read_dtc_freeze_frame
        )

        self.read_dtc_button.clicked.connect(self.read_dtcs)
        self.clear_dtc_button.clicked.connect(self.clear_dtcs)

                # DTC_CONTROLS_TWO_ROWS_V6

        # ROW 1: DTC filtering, history and report actions.
        dtc_controls.setSpacing(8)
        dtc_controls.addWidget(QLabel("Status Filter:"))
        dtc_controls.addWidget(self.status_mask_combo)
        dtc_controls.addWidget(self.read_dtc_button)
        dtc_controls.addWidget(self.clear_dtc_button)
        dtc_controls.addWidget(self.dtc_history_button)
        dtc_controls.addWidget(self.export_dtc_report_button)
        dtc_controls.addStretch()

        # ROW 2: Snapshot / Freeze Frame.
        freeze_frame_controls = QHBoxLayout()
        freeze_frame_controls.setSpacing(8)
        freeze_frame_controls.addWidget(QLabel("Snapshot Record:"))
        freeze_frame_controls.addWidget(self.freeze_frame_record_spin)
        freeze_frame_controls.addWidget(self.read_dtc_freeze_frame_button)
        freeze_frame_controls.addStretch()

        dtc_card_layout.addLayout(dtc_controls)
        dtc_card_layout.addLayout(freeze_frame_controls)

        self.dtc_table = QTableWidget(0, 8)
        self.dtc_table.setObjectName("udsDtcTable")
        self.dtc_table.verticalHeader().setVisible(False)
        self.dtc_table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        self.dtc_table.setHorizontalHeaderLabels([
            "DTC Code",
            "Status",
            "Condition",
            "Details",
            "Description",
            "System",
            "Component",
            "Severity",
        ])

        dtc_header = self.dtc_table.horizontalHeader()
        dtc_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        dtc_header.setMinimumSectionSize(42)

        # Coloane compacte; ultima se adaptează automat la spațiul disponibil.
        dtc_column_widths = (70, 50, 72, 82, 72, 62, 72, 58)
        for column, width in enumerate(dtc_column_widths):
            dtc_header.resizeSection(column, width)

        dtc_header.setStretchLastSection(True)

        self.dtc_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.dtc_table.setWordWrap(True)
        self.dtc_table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.dtc_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.dtc_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.dtc_table.setMinimumHeight(160)
        self.dtc_table.setMaximumHeight(260)
        self.dtc_table.setAlternatingRowColors(True)

        dtc_card_layout.addWidget(self.dtc_table)

        # RESPONSE ON EVENT - SERVICE 0x86

        roe_card_layout = self.create_section_card(
            self._uds_tab_layouts["advanced_logs"], "Response On Event (ROE)", "monitor"
        )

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
        roe_buttons.setContentsMargins(4, 6, 4, 6)
        roe_buttons.setSpacing(10)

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

        for button in (
            self.roe_configure_button,
            self.roe_start_button,
            self.roe_stop_button,
            self.roe_report_button,
            self.roe_clear_button,
        ):
            button.setMinimumHeight(38)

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

        roe_card_layout.addLayout(roe_layout)

        # UDS RESPONSE LOG

        log_card_layout = self.create_section_card(
            self._uds_tab_layouts["advanced_logs"], "UDS Response Log", "logs"
        )

        self._response_log_entries = []
        self._response_log_current_service = ""

        self.response_log_service_filter = QComboBox()
        self.response_log_service_filter.addItem(
            "All services", ""
        )

        self.response_log_type_filter = QComboBox()
        for label, value in (
            ("All types", ""),
            ("TX", "TX"),
            ("Positive", "Positive"),
            ("Negative", "Negative"),
            ("Error", "Error"),
            ("Other", "Other"),
        ):
            self.response_log_type_filter.addItem(label, value)

        self.response_log_search = QLineEdit()
        self.response_log_search.setPlaceholderText(
            "Search message or service..."
        )

        self.response_log_export_button = QPushButton("Export CSV")
        self.response_log_export_button.clicked.connect(
            self.export_response_log_csv
        )

        log_filter_layout = QHBoxLayout()
        log_filter_layout.addWidget(self.response_log_service_filter)
        log_filter_layout.addWidget(self.response_log_type_filter)
        log_filter_layout.addWidget(self.response_log_search, 1)
        log_filter_layout.addWidget(self.response_log_export_button)

        log_card_layout.addLayout(log_filter_layout)

        self.response_log = QTextEdit()
        self.response_log.setReadOnly(True)
        self.response_log.setAcceptRichText(False)
        self.response_log.setMinimumHeight(180)
        self.response_log.setMaximumHeight(280)
        self.response_log.setLineWrapMode(
            QTextEdit.LineWrapMode.WidgetWidth
        )
        # Mesajul pentru starea goală este afișat prin HTML.
        self.response_log.setPlaceholderText("")

        log_card_layout.addWidget(self.response_log)

        self.response_log_service_filter.currentIndexChanged.connect(
            self._refresh_response_log
        )
        self.response_log_type_filter.currentIndexChanged.connect(
            self._refresh_response_log
        )
        self.response_log_search.textChanged.connect(
            self._refresh_response_log
        )
        # Apply semantic colors to UDS action buttons.
        # Existing custom styles and canRole assignments are preserved.
        role_assignments = (
            (self.session_button, "success"),
            (self.start_routine_button, "success"),
            (self.stop_routine_button, "warning"),
            (self.request_routine_results_button, "primary"),
            (self.read_memory_button, "primary"),
            (self.write_memory_button, "warning"),
            (self.define_dynamic_did_button, "primary"),
            (self.define_dynamic_memory_button, "primary"),
            (self.read_dynamic_did_button, "primary"),
            (self.clear_dynamic_did_button, "danger"),
            (self.tester_present_button, "primary"),
            (self.vin_button, "primary"),
            (self.rpm_button, "primary"),
            (self.temperature_button, "primary"),
            (self.speed_button, "primary"),
            (self.read_dtc_button, "primary"),
            (self.clear_dtc_button, "danger"),
            (self.roe_configure_button, "primary"),
            (self.roe_start_button, "success"),
            (self.roe_stop_button, "warning"),
            (self.roe_report_button, "primary"),
            (self.roe_clear_button, "danger"),
        )

        for button, role in role_assignments:
            if (
                button.property("canRole") is None
                and not button.styleSheet().strip()
                and not button.objectName()
            ):
                button.setProperty("canRole", role)
                button_style = button.style()
                button_style.unpolish(button)
                button_style.polish(button)
                button.update()

        for tab_layout in self._uds_tab_layouts.values():
            tab_layout.addStretch()

        self.set_controls_enabled(False)
        self.update_communication_status()
        self.update_routine_display()
        self.update_output_display()

        hex_font = QFont("Menlo", 14)
        technical_style = (
            "font-family: Menlo, monospace;"
            "font-size: 14pt;"
        )

        self.diagnostics_tabs.tabBar().setFont(hex_font)

        for label in self.findChildren(QLabel):
            label.setFont(hex_font)
            label.setStyleSheet(technical_style)

        for widget_type in (QComboBox, QLineEdit, QTextEdit, QTableWidget):
            for widget in self.findChildren(widget_type):
                widget.setFont(hex_font)
                widget.setStyleSheet(technical_style)

        for combo in self.findChildren(QComboBox):
            combo.view().setFont(hex_font)
            combo.view().setStyleSheet(technical_style)

        # Log: același font ca Hex Data, inclusiv textul adăugat ulterior.
        self.response_log.setFont(hex_font)
        self.response_log.setStyleSheet(technical_style)

        filter_font = QFont("Menlo", 10)
        for widget in (
            self.response_log_service_filter,
            self.response_log_type_filter,
            self.response_log_search,
            self.response_log_export_button,
        ):
            widget.setFont(filter_font)

        self.response_log_service_filter.view().setFont(filter_font)
        self.response_log_type_filter.view().setFont(filter_font)

        # DTC_TABLE_LAYOUT_PATCH_V2
        # Tabel DTC: coloane lizibile si scroll orizontal.
        self.dtc_table.setFont(hex_font)
        self.dtc_table.setWordWrap(True)
        self.dtc_table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.dtc_table.setMinimumHeight(190)
        self.dtc_table.setMaximumHeight(360)

        self.dtc_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.dtc_table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.dtc_table.setHorizontalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )

        header = self.dtc_table.horizontalHeader()
        header.setFont(hex_font)

        # Distribuie automat toate cele 8 coloane.
        header.setMinimumSectionSize(28)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setStretchLastSection(False)

        self.dtc_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.dtc_table.setWordWrap(True)
        self.dtc_table.setTextElideMode(Qt.TextElideMode.ElideNone)

        self.dtc_table.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )



    # --------------------------------------------------
    # CONTROL ENABLE / DISABLE
    # --------------------------------------------------

    def set_controls_enabled(self, enabled):
        if not enabled:
            # Opreste monitorizarea cand CAN este deconectat.
            self.monitor_timer.stop()
            self.roe_monitor_timer.stop()

            self.stop_live_data()
            self.stop_automatic_tester_present(log_event=True)

            self.security_seed_timer.stop()
            self.security_seed = None
            self.security_seed_received_at = None
            self.security_unlocked = False
            self.set_security_status(False)

            self.active_session = None
            self.last_ecu_response_at = None
            self.last_session_activity_at = None
            self._s3_warning_shown = False
            self.s3_session_timer.stop()
            self.session_remaining_label.setText("--")

            self._set_status_label(self.active_session_label, "Unknown")
            self._set_status_label(self.ecu_communication_label, "Disconnected")
            self.last_response_label.setText("--")

            self.communication_status_known = False
            self.update_communication_status()
            self.reset_output_display()

            self._set_status_label(self.roe_status_label, "Disconnected")

        else:
            # Reactiveaza monitorizarea dupa reconectarea CAN.
            if not self.monitor_timer.isActive():
                self.monitor_timer.start()

            if not self.roe_monitor_timer.isActive():
                self.roe_monitor_timer.start()

            self.active_session = None
            self.last_ecu_response_at = None
            self.last_session_activity_at = None
            self._s3_warning_shown = False
            self.s3_session_timer.stop()
            self.session_remaining_label.setText("--")

            self._set_status_label(self.active_session_label, "Unknown")
            self._set_status_label(self.ecu_communication_label, 
                "Connected - waiting for ECU"
            )
            self.last_response_label.setText("--")

            self.communication_status_known = False
            self.update_communication_status()
            self.reset_output_display()

            self._set_status_label(self.roe_status_label, "Inactive")

        self.security_unlocked = False
        controls = [
            self.session_combo,
            self.session_button,
            self.s3_timeout_spin,
            self.communication_control_combo,
            self.communication_type_combo,
            self.communication_control_button,
            self.routine_combo,
            self.routine_id_input,
            self.routine_parameters_input,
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
            self.reset_type_combo,
            self.reset_button,
            self.vin_button,
            self.rpm_button,
            self.temperature_button,
            self.speed_button,
            self.did_database_table,
            self.did_editor_id,
            self.did_editor_name,
            self.did_editor_length,
            self.did_editor_format,
            self.did_editor_access,
            self.did_editor_add_button,
            self.did_editor_edit_button,
            self.did_editor_delete_button,
            self.did_editor_clear_button,
            self.did_editor_read_button,
            self.write_did_combo,
            self.write_did_input,
            self.write_did_button,
            self.request_seed_button,
            self.send_key_button,
            self.status_mask_combo,
            self.read_dtc_button,
            self.clear_dtc_button,
            self.freeze_frame_record_spin,
            self.read_dtc_freeze_frame_button,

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

    def _set_status_label(self, label, text):
        """Actualizează textul și culoarea unei etichete de stare UDS."""
        value = str(text)
        color = "#9CA3AF"

        if label is self.active_session_label:
            if "Default Session" in value:
                color = "#60A5FA"
            elif "Programming Session" in value:
                color = "#C084FC"
            elif "Extended Session" in value:
                color = "#22D3EE"
            else:
                color = "#9CA3AF"

        elif label is self.ecu_communication_label:
            lower = value.lower()
            if "responding" in lower:
                color = "#22C55E"
            elif "disconnected" in lower or "no recent response" in lower:
                color = "#EF4444"
            elif "waiting" in lower or "no response yet" in lower:
                color = "#F59E0B"
            else:
                color = "#9CA3AF"

        elif label is self.routine_status_label:
            lower = value.lower()
            if lower == "running":
                color = "#F59E0B"
            elif lower == "stopped":
                color = "#9CA3AF"
            elif lower == "not started":
                color = "#9CA3AF"
            elif "success" in lower or "complete" in lower:
                color = "#22C55E"
            elif "fail" in lower or "error" in lower:
                color = "#EF4444"

        elif label is self.routine_result_label:
            color = "#22C55E" if value != "--" else "#9CA3AF"

        elif label is self.output_status_label:
            if value == "ON":
                color = "#22C55E"
            elif value == "OFF":
                color = "#EF4444"
            else:
                color = "#9CA3AF"

        elif label is self.roe_status_label:
            lower = value.lower()
            if lower == "active":
                color = "#22C55E"
            elif "configured" in lower:
                color = "#F59E0B"
            elif "disconnected" in lower:
                color = "#EF4444"
            else:
                color = "#9CA3AF"

        label.setText(value)
        label.setStyleSheet(
            f"font-family: Menlo, monospace; font-size: 14pt; color: {color};"
        )

    def update_monitor_status(self):
        if not self.can_manager.connected:
            self._set_status_label(self.ecu_communication_label, "Disconnected")
            return

        if self.last_ecu_response_at is None:
            if self.tester_present_timer.isActive():
                self._set_status_label(self.ecu_communication_label, 
                    "Waiting for ECU response"
                )
            else:
                self._set_status_label(self.ecu_communication_label, 
                    "Connected - no response yet"
                )

            self.last_response_label.setText("--")
            return

        elapsed = time.monotonic() - self.last_ecu_response_at

        self.last_response_label.setText(
            f"{elapsed:.1f} seconds ago"
        )

        if elapsed <= self.ECU_RESPONSE_TIMEOUT_SECONDS:
            self._set_status_label(self.ecu_communication_label, "Responding")
        else:
            self._set_status_label(self.ecu_communication_label, 
                "Idle - no recent response"
            )

    def _on_s3_timeout_changed(self, value):
        self.s3_timeout_seconds = int(value)
        self.log(
            f"S3 timeout configured locally: {self.s3_timeout_seconds} seconds."
        )
        self.update_s3_session_status()

    def _mark_session_activity(self, timestamp=None):
        if self.active_session in (None, 0x01):
            return

        self.last_session_activity_at = (
            time.monotonic() if timestamp is None else timestamp
        )
        self._s3_warning_shown = False

    def update_s3_session_status(self):
        if (
            not self.can_manager.connected
            or self.active_session in (None, 0x01)
            or self.last_session_activity_at is None
        ):
            self.session_remaining_label.setText("--")
            if self.active_session in (None, 0x01):
                self.s3_session_timer.stop()
            return

        elapsed = time.monotonic() - self.last_session_activity_at
        remaining = self.s3_timeout_seconds - elapsed

        if remaining <= 0:
            expired_session = self.active_session
            self.s3_session_timer.stop()
            self.active_session = None
            self.last_session_activity_at = None
            self._s3_warning_shown = False
            self.stop_automatic_tester_present(log_event=True)
            self._set_status_label(
                self.active_session_label,
                "Session status unknown (S3 estimate elapsed)"
            )
            self.session_remaining_label.setText("Expired (unverified)")
            self.log(
                f"Local S3 estimate elapsed for session "
                f"0x{expired_session:02X}. ECU session state is unknown; "
                "Default Session has not been assumed."
            )
            return

        self.session_remaining_label.setText(f"{remaining:.1f} s")

        if (
            remaining <= self.S3_WARNING_SECONDS
            and not self._s3_warning_shown
        ):
            self._s3_warning_shown = True
            self.log(
                f"WARNING: UDS session 0x{self.active_session:02X} "
                f"may expire in {remaining:.1f} seconds. "
                "Send a diagnostic request or Tester Present."
            )

    def update_active_session(self, session):
        sessions = {
            0x01: "Default Session (0x01)",
            0x02: "Programming Session (0x02)",
            0x03: "Extended Session (0x03)",
        }

        self.active_session = session
        self.last_session_activity_at = None
        self._s3_warning_shown = False

        if session == 0x01:
            self.s3_session_timer.stop()
            self.session_remaining_label.setText("--")
            self.stop_automatic_tester_present(log_event=True)
        else:
            self.last_session_activity_at = time.monotonic()
            self.s3_session_timer.start()
            self.update_s3_session_status()

            if (
                self.can_manager.connected
                and self.can_manager.receiver is not None
                and not self.tester_present_timer.isActive()
            ):
                self.toggle_automatic_tester_present()

        self._set_status_label(
            self.active_session_label,
            sessions.get(session, f"Unknown (0x{session:02X})")
        )
        self.log(
            f"Active diagnostic session: {self.active_session_label.text()}"
        )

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
            rx_id=0x7E8,
            p2_timeout=self.ECU_RESPONSE_TIMEOUT_SECONDS
        )

        return self.uds

    def execute_request(
        self,
        payload,
        description,
        log_traffic=True,
        show_error=True
    ):
        if self._live_data_active:
            self.log(
                "UDS command skipped: stop Live Data before "
                "sending another diagnostic request."
            )
            return None

        uds = self.get_uds()

        if uds is None:
            return None

        started_at = None
        request_bytes = bytes(payload)

        try:
            if log_traffic:
                self.log(
                    f"TX {description}: "
                    f"{request_bytes.hex(' ').upper()}"
                )

            started_at = time.monotonic()
            response = uds.send_request(request_bytes)
            response_time_ms = (time.monotonic() - started_at) * 1000

            if not isinstance(response, dict):
                raise RuntimeError("Invalid UDS response.")

            self._mark_session_activity(time.monotonic())
            self.last_ecu_response_at = time.monotonic()
            self._set_status_label(self.ecu_communication_label, "Responding")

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

            self.uds_transaction_completed.emit({
                "request": request_bytes,
                "response": response,
                "response_time_ms": response_time_ms,
                "description": description,
                "error": None,
            })

            return response

        except Exception as error:
            if started_at is not None:
                response_time_ms = (time.monotonic() - started_at) * 1000
                self.uds_transaction_completed.emit({
                    "request": request_bytes,
                    "response": None,
                    "response_time_ms": response_time_ms,
                    "description": description,
                    "error": str(error),
                })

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

    def _run_roe_with_live_data_paused(self, operation):
        """Suspendă Live Data și Tester Present pe durata operației ROE."""
        was_live_data = self._live_data_active
        restore_tester_present = (
            self.tester_present_timer.isActive()
            or (
                was_live_data
                and self._live_data_tester_was_active
            )
        )

        self._roe_operation_active = True
        stopped_successfully = True

        try:
            if was_live_data:
                self.log("ROE: pausing Live Data before diagnostic operation.")
                self.stop_live_data()
                if self._live_data_active:
                    stopped_successfully = False
                    self.log(
                        "ERROR: Live Data worker did not stop; ROE cancelled."
                    )

            elif self.tester_present_timer.isActive():
                self.stop_automatic_tester_present(log_event=True)

            if stopped_successfully:
                operation()

        finally:
            self._roe_operation_active = False

            if self.can_manager.connected:
                if was_live_data and not self._live_data_active:
                    self.log("ROE: restoring Live Data.")
                    self.start_live_data()
                    self._live_data_tester_was_active = (
                        restore_tester_present
                    )
                elif (
                    not was_live_data
                    and restore_tester_present
                    and not self.tester_present_timer.isActive()
                ):
                    self.toggle_automatic_tester_present()

    def configure_roe_event(self):
        """Configurează ROE cu suspendarea temporară a Live Data."""
        return self._run_roe_with_live_data_paused(
            self._configure_roe_event_impl
        )

    def _configure_roe_event_impl(self):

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

        # ROE Configure necesită Extended Diagnostic Session (0x03).
        # Activăm sesiunea numai dacă nu este deja activă.
        if self.active_session != 0x03:
            self.log(
                "ROE Configure: activating Extended Diagnostic Session (0x03)."
            )

            session_response = self.execute_request(
                bytes([0x10, 0x03]),
                "Diagnostic Session Control (automatic for ROE Configure)"
            )

            if session_response is None:
                return

            if not session_response.get("positive", False):
                QMessageBox.warning(
                    self,
                    "ROE Configuration",
                    "Could not activate Extended Diagnostic Session. "
                    + session_response.get("description", "Unknown error")
                )
                return

            session_payload = session_response.get("payload", b"")

            if not session_payload or session_payload[0] != 0x03:
                self.log(
                    "ERROR: ECU returned an unexpected session response."
                )
                QMessageBox.warning(
                    self,
                    "ROE Configuration",
                    "ECU did not confirm Extended Diagnostic Session (0x03)."
                )
                return

            self.update_active_session(0x03)
            self.log("Extended Diagnostic Session activated for ROE Configure.")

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

        self._set_status_label(self.roe_status_label, "Event configured")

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
        """Execută controlul ROE cu suspendarea temporară a Live Data."""
        return self._run_roe_with_live_data_paused(
            lambda: self._execute_roe_control_impl(
                subfunction, description
            )
        )

    def _execute_roe_control_impl(self, subfunction, description):

        """Execută comenzile Start, Stop, Report și Clear."""

        # ROE Start necesită Extended Diagnostic Session (0x03).
        # Activăm sesiunea numai dacă nu este deja activă.
        if subfunction == 0x05 and self.active_session != 0x03:
            self.log(
                "ROE Start: activating Extended Diagnostic Session (0x03)."
            )

            session_response = self.execute_request(
                bytes([0x10, 0x03]),
                "Diagnostic Session Control (automatic for ROE Start)"
            )

            if session_response is None:
                return

            if not session_response.get("positive", False):
                QMessageBox.warning(
                    self,
                    "ROE Start",
                    "Could not activate Extended Diagnostic Session. "
                    + session_response.get("description", "Unknown error")
                )
                return

            session_payload = session_response.get("payload", b"")

            if not session_payload or session_payload[0] != 0x03:
                self.log(
                    "ERROR: ECU returned an unexpected session response."
                )
                QMessageBox.warning(
                    self,
                    "ROE Start",
                    "ECU did not confirm Extended Diagnostic Session (0x03)."
                )
                return

            self.update_active_session(0x03)
            self.log("Extended Diagnostic Session activated for ROE Start.")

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
            self._set_status_label(self.roe_status_label, "Active")

        elif subfunction == 0x00:
            self._set_status_label(self.roe_status_label, "Stopped")

        elif subfunction == 0x06:
            self._set_status_label(self.roe_status_label, "Cleared")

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
            self.s3_session_timer.stop()
            self.active_session = None
            self.last_session_activity_at = None
            self._s3_warning_shown = False
            self.stop_automatic_tester_present(log_event=True)
            self._set_status_label(
                self.active_session_label,
                "Session status unknown (session change timeout)"
            )
            self.session_remaining_label.setText("Unknown")
            self.log(
                "Session change received no response. "
                "ECU session state is now unknown."
            )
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

        control_name = self.communication_control_combo.currentText()
        communication_name = self.communication_type_combo.currentText()

        warning = (
            "This may interrupt diagnostic or vehicle communication."
            if control_type == 0x03
            else "This changes the ECU communication configuration."
        )

        confirmation = QMessageBox.question(
            self,
            "Confirm Communication Control",
            f"You are about to change ECU communication.\n\n"
            f"Control Type: {control_name}\n"
            f"Communication Type: {communication_name}\n\n"
            f"{warning}\n\n"
            "Make sure this operation is safe for the current vehicle "
            "and diagnostic setup.\n\n"
            "Continue?",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if confirmation != QMessageBox.StandardButton.Yes:
            self.log(
                f"Communication Control cancelled by user: "
                f"{control_name}, {communication_name}."
            )
            return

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


    # --------------------------------------------------
    # ECU COMMUNICATION STATUS
    # --------------------------------------------------

    def update_communication_status(self):
        if not self.communication_status_known:
            self.rx_status_label.setText("Unknown")
            self.tx_status_label.setText("Unknown")
            self.rx_status_label.setObjectName("udsStatusUnknown")
            self.tx_status_label.setObjectName("udsStatusUnknown")
            self.rx_status_label.style().unpolish(self.rx_status_label)
            self.rx_status_label.style().polish(self.rx_status_label)
            self.tx_status_label.style().unpolish(self.tx_status_label)
            self.tx_status_label.style().polish(self.tx_status_label)
            self.control_type_status_label.setText("Unknown")
            self.communication_type_status_label.setText("Unknown")
            return

        self.rx_status_label.setText(
            "Enabled" if self.rx_enabled else "Disabled"
        )
        self.tx_status_label.setText(
            "Enabled" if self.tx_enabled else "Disabled"
        )

        for label, enabled in (
            (self.rx_status_label, self.rx_enabled),
            (self.tx_status_label, self.tx_enabled),
        ):
            label.setObjectName(
                "udsStatusEnabled" if enabled else "udsStatusDisabled"
            )
            label.style().unpolish(label)
            label.style().polish(label)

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

    def _on_routine_selected(self, index=None):
        routine_id = self.routine_combo.currentData()
        if routine_id is not None:
            self.routine_id_input.setText(f"{routine_id:04X}")
        self.update_routine_display()

    def update_routine_display(self, index=None):
        try:
            routine_id = int(self.routine_id_input.text().strip(), 16)
        except (ValueError, AttributeError):
            self._set_status_label(self.routine_status_label, "Unknown")
            self._set_status_label(self.routine_result_label, "--")
            return

        if not 0 <= routine_id <= 0xFFFF:
            self._set_status_label(self.routine_status_label, "Unknown")
            self._set_status_label(self.routine_result_label, "--")
            return

        state = self.routine_states.get(routine_id, "Unknown")
        self._set_status_label(self.routine_status_label, state)

        state_styles = {
            "Running": "udsRoutineRunning",
            "Stopped": "udsRoutineStopped",
            "Not started": "udsRoutineIdle",
        }
        self.routine_status_label.setObjectName(
            state_styles.get(state, "udsRoutineUnknown")
        )
        self.routine_status_label.style().unpolish(
            self.routine_status_label
        )
        self.routine_status_label.style().polish(
            self.routine_status_label
        )

        record = self.routine_status_records.get(routine_id, b"")
        self._set_status_label(
            self.routine_result_label,
            record.hex(" ").upper() if record else "--"
        )

    def reset_routine_status(self):
        for routine_id in self.ROUTINES:
            self.routine_states[routine_id] = "Not started"
            self.routine_results[routine_id] = None
            self.routine_status_records[routine_id] = b""

        self.update_routine_display()

    def routine_control(self, control_type):
        control_names = {
            0x01: "Start Routine",
            0x02: "Stop Routine",
            0x03: "Request Routine Results",
        }
        description = control_names.get(control_type)

        if description is None:
            QMessageBox.warning(
                self, "Routine Control", "Invalid control type."
            )
            return

        try:
            routine_id_text = self.routine_id_input.text().strip()
            if not routine_id_text:
                raise ValueError("Introdu Routine ID în HEX.")

            if len(routine_id_text) > 4:
                raise ValueError("Routine ID poate avea maximum 4 cifre HEX.")

            routine_id = int(routine_id_text, 16)
            if not 0 <= routine_id <= 0xFFFF:
                raise ValueError("Routine ID trebuie să fie între 0000 și FFFF.")

            parameters_text = self.routine_parameters_input.text().strip()
            compact_parameters = "".join(parameters_text.split())

            if len(compact_parameters) % 2:
                raise ValueError(
                    "Parametrii HEX trebuie să conțină perechi complete."
                )

            try:
                parameters = bytes.fromhex(compact_parameters)
            except ValueError as error:
                raise ValueError(
                    "Parametrii conțin caractere HEX invalide."
                ) from error

            request = UdsServices.routine_control(
                control_type,
                routine_id,
                data=parameters
            )

        except (TypeError, ValueError) as error:
            QMessageBox.warning(self, "Routine Control", str(error))
            return

        routine_name = self.ROUTINES.get(
            routine_id, f"Custom Routine 0x{routine_id:04X}"
        )

        if control_type == 0x01:
            parameters_display = (
                parameters.hex(" ").upper() if parameters else "(none)"
            )
            confirmation = QMessageBox.question(
                self,
                "Confirm Start Routine",
                f"You are about to start an ECU routine.\n\n"
                f"Routine: {routine_name}\n"
                f"Routine ID: 0x{routine_id:04X}\n"
                f"Parameters: {parameters_display}\n\n"
                "This operation may change ECU state or perform "
                "a potentially irreversible action.\n\n"
                "Continue?",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )

            if confirmation != QMessageBox.StandardButton.Yes:
                self.log(
                    f"Start Routine cancelled by user: "
                    f"{routine_name} (0x{routine_id:04X})."
                )
                return

        response = self.execute_request(
            request, f"{description} - {routine_name}"
        )

        if response is None:
            return

        if not response.get("positive"):
            self.log(
                f"{description} rejected for {routine_name}: "
                f"{response.get('description', 'Negative response')}"
            )
            QMessageBox.warning(
                self,
                "Routine Control Rejected",
                response.get("description", "ECU rejected the request.")
            )
            return

        if response.get("service_id") != 0x31:
            self.log("ERROR: Unexpected Routine Control response service.")
            QMessageBox.warning(
                self, "Routine Control",
                "Unexpected positive response service ID."
            )
            return

        payload = response.get("payload", b"")
        expected_prefix = bytes([
            control_type,
            (routine_id >> 8) & 0xFF,
            routine_id & 0xFF,
        ])

        if len(payload) < 3 or payload[:3] != expected_prefix:
            self.log("ERROR: Unexpected Routine Control response payload.")
            QMessageBox.warning(
                self,
                "Routine Control",
                "ECU response does not match the requested operation "
                "and Routine ID."
            )
            return

        # Restul payload-ului este Routine Status Record.
        # Interpretarea suplimentară poate depinde de OEM.
        status_record = bytes(payload[3:])

        self.routine_states.setdefault(routine_id, "Unknown")
        self.routine_results.setdefault(routine_id, None)
        self.routine_status_records[routine_id] = status_record

        if routine_id in self.ROUTINES and status_record:
            result = status_record[0]
            result_names = {
                0x00: "Not started",
                0x01: "Running",
                0x02: "Stopped",
            }
            state = result_names.get(
                result, f"Unknown result (0x{result:02X})"
            )
            self.routine_states[routine_id] = state
            self.routine_results[routine_id] = result
        else:
            state = "Accepted"
            self.routine_states[routine_id] = state
            self.routine_results[routine_id] = (
                status_record[0] if status_record else None
            )

        self.update_routine_display()

        record_hex = status_record.hex(" ").upper() or "(empty)"
        self.log(
            f"{description} accepted for {routine_name}. "
            f"Routine Status Record: {record_hex}"
        )

        QMessageBox.information(
            self,
            "Routine Control",
            f"{routine_name}\\n\\n"
            f"Operation: {description}\\n"
            f"Status: {state}\\n"
            f"Routine Status Record: {record_hex}"
        )

    def update_output_display(self, index=None):
        did = self.output_combo.currentData()

        if did is None:
            return

        value = self.output_states.get(did)

        if value is None:
            self._set_status_label(self.output_status_label, "Unknown")
        elif value == 0x00:
            self._set_status_label(self.output_status_label, "OFF")
        elif value == 0x01:
            self._set_status_label(self.output_status_label, "ON")
        else:
            self._set_status_label(self.output_status_label, 
                f"Unknown value (0x{value:02X})"
            )

    def apply_output_control(self):
        did = self.output_combo.currentData()
        requested_value = self.output_value_combo.currentData()

        if did is None or requested_value not in (0x00, 0x01):
            return

        output_name = self.OUTPUTS[did]
        requested_state = "ON" if requested_value == 0x01 else "OFF"

        confirmation = QMessageBox.question(
            self,
            "Confirm Output Control",
            f"You are about to change an ECU output.\n\n"
            f"Output: {output_name}\n"
            f"DID: 0x{did:04X}\n"
            f"Requested state: {requested_state}\n\n"
            "This command may affect connected actuators or "
            "vehicle functions. Make sure the environment is safe.\n\n"
            "Continue?",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if confirmation != QMessageBox.StandardButton.Yes:
            self.log(
                f"Output Control cancelled by user: "
                f"{output_name} -> {requested_state}."
            )
            return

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

        if response.get("service_id") != 0x23:
            self.log("ERROR: Unexpected service ID in Memory Read response.")
            QMessageBox.warning(
                self,
                "Memory Read",
                "The ECU returned an unexpected service response."
            )
            return

        # UdsResponses.parse_response() has already removed the 0x63 SID.
        # Every remaining byte belongs to the requested memory data.
        data = response["payload"]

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

        formatted_data = data.hex(" ").upper()

        confirmation = QMessageBox.question(
            self,
            "Confirm Memory Write",
            f"You are about to write data directly to ECU memory.\n\n"
            f"Address: 0x{address:08X}\n"
            f"Size: {memory_size} bytes\n"
            f"Data: {formatted_data}\n\n"
            "This operation may permanently alter ECU memory "
            "and affect vehicle operation.\n\n"
            "Make sure the address and data are correct.\n\n"
            "Do you want to continue?",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if confirmation != QMessageBox.StandardButton.Yes:
            self.log(
                f"Memory Write cancelled by user. "
                f"Address: 0x{address:08X}, "
                f"Size: {memory_size} bytes."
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

        expected_response = request[1:]

        if (
            response.get("service_id") != 0x3D
            or payload != expected_response
        ):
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

        if self.active_session in (None, 0x01):
            QMessageBox.warning(
                self,
                "Automatic Tester Present",
                "Activate and confirm a non-default diagnostic session "
                "before starting automatic Tester Present."
            )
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

        self._tester_present_consecutive_failures = 0
        self.tester_present_timer.start()

        try:
            self.auto_tester_present_button.setText(
                "Stop Automatic Tester Present"
            )
            self.auto_tester_present_status.setText(
                "Automatic: Active (2 s)"
            )
            self.auto_tester_present_status.setObjectName(
                "udsTesterActive"
            )
            self.auto_tester_present_status.style().unpolish(
                self.auto_tester_present_status
            )
            self.auto_tester_present_status.style().polish(
                self.auto_tester_present_status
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
        self._tester_present_consecutive_failures = 0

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
            self.auto_tester_present_status.setObjectName(
                "udsTesterOff"
            )
            self.auto_tester_present_status.style().unpolish(
                self.auto_tester_present_status
            )
            self.auto_tester_present_status.style().polish(
                self.auto_tester_present_status
            )
        except (RuntimeError, AttributeError):
            pass

        if was_active and log_event:
            self.log("Automatic Tester Present stopped.")

    def send_automatic_tester_present(self):
        # Live Data trimite deja cereri UDS. Nu suprapunem Tester Present
        # și nu numărăm intervalele suspendate drept eșecuri.
        if self._live_data_active:
            return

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
            self._tester_present_consecutive_failures += 1
            failures = self._tester_present_consecutive_failures
            maximum = self.TESTER_PRESENT_MAX_FAILURES

            self.log(
                f"Automatic Tester Present: no response "
                f"({failures}/{maximum} consecutive failures)."
            )

            if failures >= maximum:
                self._set_status_label(
                    self.ecu_communication_label,
                    "No ECU response"
                )
                self.stop_automatic_tester_present(log_event=True)

                self.s3_session_timer.stop()
                self.active_session = None
                self.last_session_activity_at = None
                self._s3_warning_shown = False
                self._set_status_label(
                    self.active_session_label,
                    "Session status unknown (Tester Present timeout)"
                )
                self.session_remaining_label.setText("Unknown")

                self.log(
                    "Automatic Tester Present stopped after "
                    f"{maximum} consecutive failures. "
                    "ECU session state is now unknown."
                )
            return

        self._tester_present_consecutive_failures = 0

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
        if self._live_data_active:
            QMessageBox.warning(
                self,
                "ECU Reset",
                "Stop Live Data before resetting the ECU."
            )
            return

        reset_type = self.reset_type_combo.currentData()

        reset_names = {
            0x01: "Hard Reset",
            0x02: "Key Off / On Reset",
            0x03: "Soft Reset",
        }
        reset_name = reset_names.get(reset_type)

        if reset_name is None:
            QMessageBox.warning(
                self,
                "ECU Reset",
                "Invalid reset type selected."
            )
            return

        confirmation = QMessageBox.question(
            self,
            "Confirm ECU Reset",
            f"Are you sure you want to perform {reset_name}?\n\n"
            "This operation may interrupt ECU communication.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if confirmation != QMessageBox.StandardButton.Yes:
            return

        try:
            request = UdsServices.ecu_reset(reset_type)
        except (ValueError, TypeError) as exc:
            self.log(f"ERROR: Invalid ECU Reset request: {exc}")
            QMessageBox.warning(
                self,
                "ECU Reset",
                str(exc)
            )
            return

        response = self.execute_request(
            request,
            f"ECU Reset - {reset_name}"
        )

        if response is None:
            self.log(
                f"ECU {reset_name} outcome unknown: no valid response received."
            )
            return

        if not response.get("positive"):
            QMessageBox.warning(
                self,
                "ECU Reset Rejected",
                response.get("description", "ECU rejected the reset request.")
            )
            return

        if (
            response.get("service_id") != 0x11
            or response.get("payload") != bytes([reset_type])
        ):
            self.log("ERROR: Invalid ECU Reset positive response.")
            QMessageBox.warning(
                self,
                "ECU Reset",
                "The ECU returned an unexpected positive response."
            )
            return

        # Oprim activitățile periodice înainte de resetarea stării locale.
        self.stop_automatic_tester_present(log_event=True)

        self.security_seed = None
        self.security_unlocked = False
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

        self.set_security_status(False)
        self.dtc_table.setRowCount(0)

        self.log(f"ECU {reset_name} request accepted by ECU.")
        self.log("Local diagnostic session state reset to Default.")
        self.log("Security Access state reset to Locked.")
        self.log("Local Communication Control state reset.")
        self.log("Local Routine Control display reset.")
        self.log(
            "ECU reboot/reinitialization is not confirmed by the positive response."
        )

        QMessageBox.information(
            self,
            "ECU Reset Accepted",
            f"The ECU accepted the {reset_name} request.\n\n"
            "Local diagnostic state: Default Session\n"
            "Security Access: Locked\n"
            "Communication Control: Rx and Tx enabled\n"
            "Routine Control display: Reset\n\n"
            "The positive response confirms request acceptance, "
            "not completion of a physical ECU reboot."
        )

    # --------------------------------------------------
    # SECURITY ACCESS
    # --------------------------------------------------

    def update_security_detail_labels(self):
        if self.security_unlocked:
            level_text = (
                f"Unlocked (level: 0x{self.security_key_level:02X})"
            )
        else:
            level_text = (
                f"Locked (required: 0x{self.security_key_level:02X})"
            )

        self.security_level_detail_label.setText(level_text)
        self.security_seed_detail_label.setText(
            self.security_seed_status
        )
        self.security_operation_detail_label.setText(
            self.security_last_operation
        )
        self.security_result_detail_label.setText(
            self.security_last_result
        )

    def _update_security_controls(self, *_args):
        if not hasattr(self, "send_key_button"):
            return

        has_seed = self.security_seed is not None
        algorithm = self.security_algorithm_combo.currentData()
        has_provider = algorithm in ("legacy_xor", "custom")

        if hasattr(self, "configure_security_provider_button"):
            self.configure_security_provider_button.setVisible(
                algorithm == "custom"
            )

        self.send_key_button.setEnabled(has_seed and has_provider)

    def configure_security_provider(self):
        from PySide6.QtWidgets import QCheckBox

        dialog = QDialog(self)
        dialog.setWindowTitle("Configure OEM Security Provider")
        dialog.setMinimumWidth(520)

        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(
            "Select a trusted Python file containing your OEM key algorithm."
        ))

        file_row = QHBoxLayout()
        path_edit = QLineEdit()
        path_edit.setPlaceholderText("Path to provider .py file")
        browse_button = QPushButton("Browse...")
        file_row.addWidget(path_edit, 1)
        file_row.addWidget(browse_button)
        layout.addLayout(file_row)

        function_edit = QLineEdit("calculate_key")
        layout.addWidget(QLabel("Function name:"))
        layout.addWidget(function_edit)

        trust_check = QCheckBox(
            "I trust this file. Loading it executes its Python code."
        )
        layout.addWidget(trust_check)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        layout.addWidget(buttons)

        def browse_for_provider():
            selected, _ = QFileDialog.getOpenFileName(
                dialog,
                "Select Security Key Provider",
                str(Path.home()),
                "Python files (*.py)"
            )
            if selected:
                path_edit.setText(selected)

        browse_button.clicked.connect(browse_for_provider)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        provider_path = Path(path_edit.text().strip()).expanduser()
        function_name = function_edit.text().strip()

        if not provider_path.is_file() or provider_path.suffix.lower() != ".py":
            QMessageBox.warning(
                self, "Security Provider",
                "Select an existing Python (.py) file."
            )
            return

        if not function_name.isidentifier():
            QMessageBox.warning(
                self, "Security Provider",
                "Enter a valid Python function name."
            )
            return

        if not trust_check.isChecked():
            QMessageBox.warning(
                self, "Security Provider",
                "You must confirm that you trust the selected Python file."
            )
            return

        try:
            import importlib.util
            import sys

            module_name = "_can_uds_custom_security_provider"
            spec = importlib.util.spec_from_file_location(
                module_name, str(provider_path)
            )
            if spec is None or spec.loader is None:
                raise ImportError("Could not load the selected Python file.")

            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)

            provider = getattr(module, function_name, None)
            if not callable(provider):
                raise TypeError(
                    f"'{function_name}' does not exist or is not callable."
                )

        except Exception as exc:
            QMessageBox.warning(
                self, "Security Provider",
                f"Provider validation failed:\\n{exc}"
            )
            return

        settings = QSettings("CAN_UDS_Monitor", "CAN_UDS_Monitor")
        settings.setValue("uds_security/provider_path", str(provider_path))
        settings.setValue("uds_security/function_name", function_name)
        settings.sync()

        self.security_key_provider = provider
        if self.security_algorithm_combo.findData("custom") < 0:
            self.security_algorithm_combo.addItem("Custom provider", "custom")

        self.security_algorithm_combo.setCurrentIndex(
            self.security_algorithm_combo.findData("custom")
        )
        self._update_security_controls()

        QMessageBox.information(
            self, "Security Provider",
            f"Custom provider configured successfully.\\n"
            f"Function: {function_name}"
        )

    def update_security_seed_age(self):
        if not hasattr(self, "security_seed_age_label"):
            return

        if self.security_seed is None or self.security_seed_received_at is None:
            self.security_seed_timer.stop()
            self.security_seed_age_label.setText("--:--")
            self.security_seed_age_label.setStyleSheet(
                "color: #9299A5; font-weight: 600;"
            )
            return

        elapsed = max(0, int(time.monotonic() - self.security_seed_received_at))
        hours, remainder = divmod(elapsed, 3600)
        minutes, seconds = divmod(remainder, 60)

        if hours:
            age_text = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        else:
            age_text = f"{minutes:02d}:{seconds:02d}"

        self.security_seed_age_label.setText(age_text)
        self.security_seed_age_label.setStyleSheet(
            "color: #35B779; font-weight: 600;"
        )

    def _refresh_security_details(self):
        green = "#35B779"
        red = "#EF6464"
        amber = "#D9A441"
        blue = "#65A9E8"
        muted = "#9299A5"

        def apply_color(label, color):
            label.setStyleSheet(
                f"color: {color}; font-weight: 600;"
            )

        if self.security_unlocked:
            level_text = f"Unlocked: 0x{self.security_key_level:02X}"
        elif self.security_status_unknown:
            level_text = f"Unknown (required: 0x{self.security_key_level:02X})"
        else:
            level_text = f"Locked (required: 0x{self.security_key_level:02X})"
        self.security_level_detail_label.setText(level_text)
        apply_color(
            self.security_level_detail_label,
            green if self.security_unlocked
            else amber if self.security_status_unknown
            else red
        )

        self.security_seed_detail_label.setText(self.security_seed_status)
        seed_color = (
            green if self.security_seed_status == "Received"
            else amber if self.security_seed_status == "Requesting"
            else muted
        )
        apply_color(self.security_seed_detail_label, seed_color)

        self.security_operation_detail_label.setText(
            self.security_last_operation
        )
        apply_color(self.security_operation_detail_label, blue)

        self.security_result_detail_label.setText(
            self.security_last_result
        )

        result = self.security_last_result.lower()
        if any(word in result for word in ("accepted", "received")):
            result_color = green
        elif any(word in result for word in ("rejected", "failed", "invalid")):
            result_color = red
        elif any(word in result for word in ("pending", "no response")):
            result_color = amber
        else:
            result_color = muted

        apply_color(self.security_result_detail_label, result_color)
        self.update_security_seed_age()

        apply_color(
            self.security_status_label,
            green if self.security_unlocked
            else amber if self.security_status_unknown
            else red
        )
    def set_security_status(self, unlocked, unknown=False):
        self.security_status_unknown = bool(unknown and not unlocked)
        if unlocked:
            self.security_status_label.setText("Security: Unlocked")
            self.security_status_label.setObjectName("udsSecurityUnlocked")
        elif self.security_status_unknown:
            self.security_status_label.setText("Security: Unknown")
            self.security_status_label.setObjectName("udsSecurityUnknown")
        else:
            self.security_status_label.setText("Security: Locked")
            self.security_status_label.setObjectName("udsSecurityLocked")

        self.security_status_label.style().unpolish(
            self.security_status_label
        )
        self.security_status_label.style().polish(
            self.security_status_label
        )
        self._refresh_security_details()
        self._update_security_controls()
    def request_security_seed(self):
        self.security_seed = None
        self.security_unlocked = False
        self.security_seed_status = "Requesting"
        self.security_last_operation = "Request Seed (0x27)"
        self.security_last_result = "Pending"
        self.set_security_status(False)

        request = bytes([0x27, self.security_seed_level])
        response = self.execute_request(
            request,
            "Security Access - Request Seed"
        )

        if response is None:
            self.security_seed_status = "Not received"
            self.security_last_result = "No response"
            self._refresh_security_details()
            return

        if not response.get("positive"):
            self.security_seed_status = "Not received"
            self.security_last_result = (
                f"Rejected: {response.get('description', 'ECU rejected request.')}"
            )
            self._refresh_security_details()
            return

        payload = response.get("payload", b"")
        if (
            response.get("service_id") != 0x27
            or len(payload) < 2
            or payload[0] != self.security_seed_level
        ):
            self.security_seed_status = "Invalid response"
            self.security_last_result = "Invalid response"
            self._refresh_security_details()
            self.log("ERROR: Invalid Security Access seed response.")
            return

        self.security_seed = bytes(payload[1:])
        self.security_seed_received_at = time.monotonic()
        self.security_seed_timer.start()
        self.security_seed_status = "Received"
        self.security_last_result = "Seed received"
        self._refresh_security_details()
        self._update_security_controls()

        self.log(
            f"Security Seed received: "
            f"{self.security_seed.hex(' ').upper()}"
        )

        seed_hex = self.security_seed.hex(" ").upper()
        QMessageBox.information(
            self,
            "Security Access — Seed Received",
            "<div style='min-width: 250px; padding: 6px;'>"
            "<div style='font-size: 12px; color: #888;'>SEED RECEIVED</div>"
            f"<div style='font-size: 17px; font-weight: bold; "
            f"letter-spacing: 1px; white-space: nowrap; "
            f"padding: 8px 0;'>{seed_hex}</div>"
            "<div style='font-size: 12px;'>"
            "Select the Key Provider, then press <b>Send Key</b>."
            "</div></div>"
        )
    def send_security_key(self):
        if self.security_seed is None:
            QMessageBox.warning(
                self,
                "Security Access",
                "Request a Seed before sending the Key."
            )
            return

        algorithm = self.security_algorithm_combo.currentData()

        if algorithm == "none":
            QMessageBox.warning(
                self,
                "Security Access",
                "No key provider is selected.\\n"
                "Choose Legacy XOR (demo) or configure a custom provider."
            )
            return

        try:
            if algorithm == "legacy_xor":
                if len(self.security_seed) != 4:
                    raise ValueError(
                        "Legacy XOR (demo) requires a 4-byte Seed."
                    )
                seed_value = int.from_bytes(self.security_seed, "big")
                key_value = seed_value ^ self.SECURITY_KEY_MASK
                key = key_value.to_bytes(4, "big")

            elif algorithm == "custom":
                if self.security_key_provider is None:
                    raise ValueError("Custom key provider is not configured.")

                key = self.security_key_provider(
                    bytes(self.security_seed),
                    self.security_key_level
                )

                if not isinstance(key, (bytes, bytearray, memoryview)):
                    raise TypeError("Custom provider must return bytes.")

                key = bytes(key)
                if not key or len(key) > 255:
                    raise ValueError(
                        "Custom provider must return between 1 and 255 bytes."
                    )
            else:
                raise ValueError("Unknown Security Access key provider.")

        except Exception as exc:
            self.security_last_operation = "Generate Key"
            self.security_last_result = f"Failed: {exc}"
            self._refresh_security_details()
            self.log(f"ERROR: Security key generation failed: {exc}")
            QMessageBox.warning(
                self,
                "Security Access",
                f"Could not generate the security key:\\n{exc}"
            )
            return

        self.security_last_operation = "Send Key (0x27)"
        self.security_last_result = "Pending"
        self._refresh_security_details()

        request = bytes([0x27, self.security_key_level]) + key

        # Consume the Seed before transmission; never reuse it after an attempt.
        self.security_seed = None
        self.security_seed_received_at = None
        self.security_seed_status = "Consumed"
        self.security_seed_timer.stop()
        self._update_security_controls()
        self.update_security_seed_age()

        response = self.execute_request(
            request,
            "Security Access - Send Key"
        )

        if response is None:
            self.security_unlocked = False
            self.security_last_result = "No response"
            self.set_security_status(False, unknown=True)
            return

        if response.get("positive"):
            if (
                response.get("service_id") != 0x27
                or response.get("payload") != bytes([self.security_key_level])
            ):
                self.security_seed = None
                self.security_seed_status = "Consumed"
                self.security_unlocked = False
                self.security_last_result = "Invalid response"
                self.set_security_status(False)
                self.log("ERROR: Invalid Security Access positive response.")
                return

            self.security_seed = None
            self.security_seed_status = "Consumed"
            self.security_unlocked = True
            self.security_last_result = "Key accepted"
            self.set_security_status(True)
            self.log("Security Access successfully unlocked.")

            QMessageBox.information(
                self,
                "Security Access",
                "ECU security access unlocked successfully."
            )
        else:
            self.security_seed = None
            self.security_seed_status = "Consumed"
            self.security_unlocked = False
            self.security_last_result = (
                f"Rejected: {response.get('description', 'ECU rejected the security key.')}"
            )
            self.set_security_status(False)

            QMessageBox.warning(
                self,
                "Security Access Rejected",
                response.get("description", "ECU rejected the security key.")
            )
    # READ DATA BY IDENTIFIER
    # --------------------------------------------------



    # --------------------------------------------------
    # LIVE DATA - PERIODIC DID READING
    # --------------------------------------------------

    def apply_theme(self, colors):
        """Aplică tema principală și componentelor Live Data."""
        if not isinstance(colors, dict):
            return

        if hasattr(self, "live_data_plot"):
            self.live_data_plot.apply_theme(colors)

        if hasattr(self, "live_data_graph_combo"):
            panel = colors.get("panel", "#FFFFFF")
            text = colors.get("text", "#172033")
            secondary = colors.get("secondary", "#CBD5E1")
            primary = colors.get("primary", "#2563EB")

            # Același font tehnic folosit de Hex Data.
            hex_font = QFont("Menlo", 14)
            self.live_data_graph_combo.setFont(hex_font)
            self.live_data_graph_combo.view().setFont(hex_font)

            self.live_data_graph_combo.setStyleSheet(f"""
                QComboBox {{
                    background-color: {panel};
                    color: {text};
                    border: 1px solid {secondary};
                    border-radius: 5px;
                    padding: 3px 8px;
                    min-height: 25px;
                }}
                QComboBox QAbstractItemView {{
                    background-color: {panel};
                    color: {text};
                    selection-background-color: {primary};
                    selection-color: white;
                }}
            """)

        if hasattr(self, "response_log"):
            for key in self._response_log_theme:
                if key in colors:
                    self._response_log_theme[key] = colors[key]
            self._refresh_response_log()

    def start_live_data(self):
        if not self.can_manager.connected or self.can_manager.receiver is None:
            QMessageBox.warning(
                self, "Live Data", "Connect CAN before starting Live Data."
            )
            return

        if self._live_data_worker is not None and self._live_data_worker.isRunning():
            return

        definitions = self._selected_live_data_definitions()
        if not definitions:
            QMessageBox.warning(
                self, "Live Data", "Select at least one DID to monitor."
            )
            return

        self._live_data_tester_was_active = (
            self.tester_present_timer.isActive()
        )
        self.stop_automatic_tester_present(log_event=True)

        interval = self.live_data_interval_input.value()
        self._live_data_paused = False
        self.live_data_pause_button.setText("Pause")
        self.live_data_pause_button.setEnabled(True)
        self.live_data_plot.clear_history()
        self._live_data_csv_history.clear()
        self._live_data_last_seen.clear()

        worker = _LiveDataWorker(
            self.can_manager,
            interval,
            self.ECU_RESPONSE_TIMEOUT_SECONDS,
            definitions,
            self,
        )
        worker.value_updated.connect(self._update_live_data_value)
        worker.status_updated.connect(self._update_live_data_status)
        worker.activity_updated.connect(self._mark_session_activity)
        worker.finished.connect(
            lambda worker=worker: self._on_live_data_finished(worker)
        )

        self._live_data_worker = worker
        self._live_data_active = True

        self.live_data_start_button.setEnabled(False)
        self.live_data_stop_button.setEnabled(True)
        self.live_data_interval_input.setEnabled(False)
        self.live_data_did_list.setEnabled(False)
        self._set_live_data_status("Live Data: Active", "active")

        self.log(
            f"Live Data started; interval: {interval} ms."
        )
        worker.start()

    def stop_live_data(self):
        worker = self._live_data_worker

        if worker is None:
            return

        if worker.isRunning():
            worker.requestInterruption()
            if not worker.wait(6500):
                self.live_data_status_label.setText(
                    "Live Data: Waiting for UDS transaction"
                )
                return

        self._on_live_data_finished(worker)

    def _on_live_data_finished(self, finished_worker=None):
        # Ignorăm semnalele întârziate ale worker-urilor anterioare.
        if finished_worker is not None and finished_worker is not self._live_data_worker:
            return

        if not self._live_data_active:
            return

        worker = self._live_data_worker
        self._live_data_active = False
        self._live_data_worker = None

        self.live_data_start_button.setEnabled(
            self.can_manager.connected
        )
        self.live_data_stop_button.setEnabled(False)
        self.live_data_interval_input.setEnabled(True)
        self.live_data_did_list.setEnabled(True)
        self.live_data_pause_button.setEnabled(False)
        self.live_data_pause_button.setText("Pause")
        self._live_data_paused = False
        self._set_live_data_status("Live Data: Stopped", "stopped")

        self.log("Live Data stopped.")

        if (
            self._live_data_tester_was_active
            and self.can_manager.connected
            and not self._roe_operation_active
        ):
            self._live_data_tester_was_active = False
            self.toggle_automatic_tester_present()

    def toggle_live_data_pause(self):
        worker = self._live_data_worker
        if (
            worker is None
            or not worker.isRunning()
            or not self._live_data_active
        ):
            return

        self._live_data_paused = not self._live_data_paused
        worker.set_paused(self._live_data_paused)

        if self._live_data_paused:
            self.live_data_pause_button.setText("Resume")
            self.live_data_pause_button.setStyleSheet("""

            QPushButton {
                background-color: #2563EB;
                color: white;
                border: 1px solid #1D4ED8;
                border-radius: 6px;
                padding: 8px 14px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #1D4ED8; }
            QPushButton:pressed { background-color: #1E40AF; }
            QPushButton:disabled { background-color: #64748B; }
        
            """)
            self._set_live_data_status(
                "Live Data: Paused", "waiting"
            )
            self.log("Live Data paused.")
        else:
            self.live_data_pause_button.setText("Pause")
            self.live_data_pause_button.setStyleSheet("""

            QPushButton {
                background-color: #D97706;
                color: white;
                border: 1px solid #B45309;
                border-radius: 6px;
                padding: 8px 14px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #B45309; }
            QPushButton:pressed { background-color: #92400E; }
            QPushButton:disabled { background-color: #64748B; }
        
            """)
            self._set_live_data_status(
                "Live Data: Active", "active"
            )
            self.log("Live Data resumed.")

    def clear_live_data_history(self):
        self.live_data_values_table.setRowCount(0)
        self._live_data_value_rows.clear()
        self._live_data_last_seen.clear()
        self._live_data_csv_history.clear()
        self.live_data_plot.clear_history()
        self.log("Live Data history cleared.")

    def _update_live_data_value(self, did, value):
        self._mark_session_activity()

        if did == 0xF40C:
            self.ecu_rpm_value_label.setText(f"Engine RPM: {value}")
        elif did == 0xF405:
            self.ecu_temperature_value_label.setText(
                f"Coolant Temperature: {value}"
            )
        elif did == 0xF40D:
            self.ecu_speed_value_label.setText(f"Vehicle Speed: {value}")

        definition = self.did_database.get(did)
        name = definition.get("name", f"DID {did:04X}") if definition else f"DID {did:04X}"

        row = self._live_data_value_rows.get(did)
        if row is None:
            row = self.live_data_values_table.rowCount()
            self.live_data_values_table.insertRow(row)
            self._live_data_value_rows[did] = row
            for column, text in ((0, f"{did:04X}"), (1, name)):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.live_data_values_table.setItem(row, column, item)

        value_item = QTableWidgetItem(str(value))
        value_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.live_data_values_table.setItem(row, 2, value_item)

        now = time.time()
        self._live_data_last_seen[did] = now
        timestamp = datetime.fromtimestamp(now).strftime("%H:%M:%S")

        timestamp_item = QTableWidgetItem(timestamp)
        timestamp_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.live_data_values_table.setItem(row, 3, timestamp_item)

        state_item = QTableWidgetItem("OK")
        state_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        state_item.setForeground(QColor("#16A34A"))
        self.live_data_values_table.setItem(row, 4, state_item)

        self._live_data_csv_history.append({
            "DID": f"{did:04X}",
            "Name": name,
            "Value": str(value),
            "Timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "State": "OK",
        })

        self.live_data_plot.add_value(did, value)

    def _refresh_live_data_stale_states(self):
        if not self._live_data_active or self._live_data_paused:
            return

        interval_ms = self.live_data_interval_input.value()
        stale_after = max(5.0, (interval_ms * 3) / 1000.0)
        now = time.time()

        for did, last_seen in self._live_data_last_seen.items():
            row = self._live_data_value_rows.get(did)
            if row is None:
                continue

            state_item = self.live_data_values_table.item(row, 4)
            if state_item is None:
                state_item = QTableWidgetItem()
                state_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.live_data_values_table.setItem(row, 4, state_item)

            if now - last_seen >= stale_after:
                if state_item.text() != "STALE":
                    value_item = self.live_data_values_table.item(row, 2)
                    name_item = self.live_data_values_table.item(row, 1)
                    self._live_data_csv_history.append({
                        "DID": f"{did:04X}",
                        "Name": name_item.text() if name_item else "",
                        "Value": value_item.text() if value_item else "",
                        "Timestamp": datetime.now().strftime(
                            "%Y-%m-%d %H:%M:%S"
                        ),
                        "State": "STALE",
                    })
                state_item.setText("STALE")
                state_item.setForeground(QColor("#DC2626"))
            else:
                state_item.setText("OK")
                state_item.setForeground(QColor("#16A34A"))

    def export_live_data_csv(self):
        if not self._live_data_csv_history:
            QMessageBox.information(
                self,
                "Export Live Data",
                "There is no Live Data history to export yet."
            )
            return

        default_name = (
            f"live_data_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        )
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Live Data CSV",
            default_name,
            "CSV Files (*.csv)"
        )

        if not file_path:
            return

        if not file_path.lower().endswith(".csv"):
            file_path += ".csv"

        columns = ["DID", "Name", "Value", "Timestamp", "State"]

        try:
            with open(
                file_path, "w", newline="", encoding="utf-8-sig"
            ) as csv_file:
                writer = csv.DictWriter(
                    csv_file, fieldnames=columns
                )
                writer.writeheader()
                writer.writerows(self._live_data_csv_history)
        except OSError as error:
            QMessageBox.critical(
                self,
                "Export Live Data",
                f"Could not save CSV file:\\n{error}"
            )
            return

        self.log(
            f"Live Data CSV exported: {file_path} "
            f"({len(self._live_data_csv_history)} records)"
        )
        QMessageBox.information(
            self,
            "Export Live Data",
            f"Export completed successfully.\\n"
            f"Records: {len(self._live_data_csv_history)}"
        )

    def _set_live_data_status(self, message, state="info"):
        colors = {
            "active": "#16A34A",
            "stopped": "#6B7280",
            "waiting": "#D97706",
            "error": "#DC2626",
            "info": "#2563EB",
        }
        color = colors.get(state, colors["info"])
        self.live_data_status_label.setText(message)
        self.live_data_status_label.setStyleSheet(
            f"QLabel {{ color: {color}; font-weight: 700; }}"
        )

    def _update_live_data_status(self, message):
        text = str(message).lower()

        if any(word in text for word in ("disconnect", "error", "failed")):
            state = "error"
        else:
            state = "waiting"

        self._set_live_data_status(message, state)
        self.log(f"Live Data: {message}")

    # --------------------------------------------------
    # LOCAL DID DATABASE & EDITOR
    # --------------------------------------------------

    def refresh_did_database_table(self):
        table = self.did_database_table
        table.setRowCount(0)

        for definition in self.did_database.definitions():
            row = table.rowCount()
            table.insertRow(row)
            values = (
                f"{definition['did']:04X}",
                definition["name"],
                str(definition["length"]),
                definition["format"],
                definition["access"],
                definition["origin"],
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, definition["did"])
                table.setItem(row, column, item)

        self.did_editor_edit_button.setEnabled(False)
        self.did_editor_delete_button.setEnabled(False)
        self._refresh_live_data_did_list()

    def _selected_live_data_definitions(self):
        selected = []
        for index in range(self.live_data_did_list.count()):
            item = self.live_data_did_list.item(index)
            if item.checkState() == Qt.CheckState.Checked:
                did = item.data(Qt.ItemDataRole.UserRole)
                definition = self.did_database.get(did)
                if definition:
                    selected.append(definition)
        return selected

    def _refresh_live_data_did_list(self):
        if not hasattr(self, "live_data_did_list"):
            return

        previous = {
            self.live_data_did_list.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(self.live_data_did_list.count())
            if self.live_data_did_list.item(index).checkState()
            == Qt.CheckState.Checked
        }

        first_population = self.live_data_did_list.count() == 0
        if first_population:
            previous = {0xF40C, 0xF405, 0xF40D}

        self.live_data_did_list.clear()
        definitions = self.did_database.definitions()
        metrics = {}

        units = {
            0xF40C: "RPM",
            0xF405: "°C",
            0xF40D: "km/h",
        }

        for definition in definitions:
            did = int(definition["did"])
            name = str(definition["name"])
            item = QListWidgetItem(
                f"{did:04X} — {name} ({definition['format']}, {definition['length']} B)"
            )
            item.setData(Qt.ItemDataRole.UserRole, did)
            item.setFlags(
                item.flags()
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsEnabled
            )
            item.setCheckState(
                Qt.CheckState.Checked if did in previous
                else Qt.CheckState.Unchecked
            )
            self.live_data_did_list.addItem(item)

            if definition.get("format") in ("UINT8", "UINT16", "UINT32"):
                metrics[did] = (name, units.get(did, ""))

        previous_graph_did = self.live_data_graph_combo.currentData()
        self.live_data_plot.set_metrics(metrics)

        self.live_data_graph_combo.blockSignals(True)
        self.live_data_graph_combo.clear()
        for did, (name, unit) in metrics.items():
            suffix = f" ({unit})" if unit else ""
            self.live_data_graph_combo.addItem(
                f"{name}{suffix} [{did:04X}]", did
            )

        graph_index = self.live_data_graph_combo.findData(previous_graph_did)
        if graph_index < 0 and metrics:
            graph_index = self.live_data_graph_combo.findData(0xF40C)
        if graph_index < 0 and metrics:
            graph_index = 0

        if graph_index >= 0:
            self.live_data_graph_combo.setCurrentIndex(graph_index)
            self.live_data_plot.set_metric(
                self.live_data_graph_combo.currentData()
            )

        self.live_data_graph_combo.setEnabled(bool(metrics))
        self.live_data_graph_combo.blockSignals(False)

    def _did_editor_selection_changed(self):
        row = self.did_database_table.currentRow()
        if row < 0:
            self.did_editor_edit_button.setEnabled(False)
            self.did_editor_delete_button.setEnabled(False)
            return

        item = self.did_database_table.item(row, 0)
        did = item.data(Qt.ItemDataRole.UserRole) if item else None
        definition = self.did_database.get(did) if did is not None else None
        if not definition:
            return

        self.did_editor_id.setText(f"{did:04X}")
        self.did_editor_name.setText(definition["name"])
        self.did_editor_length.setValue(definition["length"])
        self.did_editor_format.setCurrentText(definition["format"])
        self.did_editor_access.setCurrentText(definition["access"])

        is_custom = definition.get("origin") != "Standard"
        self.did_editor_edit_button.setEnabled(is_custom)
        self.did_editor_delete_button.setEnabled(is_custom)

    def clear_did_editor(self):
        self.did_database_table.clearSelection()
        self.did_editor_id.clear()
        self.did_editor_name.clear()
        self.did_editor_length.setValue(1)
        self.did_editor_format.setCurrentText("HEX")
        self.did_editor_access.setCurrentText("Read only")
        self.did_editor_edit_button.setEnabled(False)
        self.did_editor_delete_button.setEnabled(False)

    def _did_editor_definition(self):
        raw_did = self.did_editor_id.text().strip()
        if raw_did.lower().startswith("0x"):
            raw_did = raw_did[2:]

        if not raw_did or len(raw_did) > 4:
            raise ValueError("DID trebuie să conțină 1–4 cifre HEX.")

        try:
            did = int(raw_did, 16)
        except ValueError:
            raise ValueError("DID invalid. Folosește numai cifre HEX.")

        return {
            "did": did,
            "name": self.did_editor_name.text().strip(),
            "length": self.did_editor_length.value(),
            "format": self.did_editor_format.currentText(),
            "access": self.did_editor_access.currentText(),
        }

    def add_did_definition(self):
        try:
            self.did_database.add_or_update(self._did_editor_definition())
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "DID Database", str(error))
            return

        self.refresh_did_database_table()
        self.clear_did_editor()
        self.log("Custom DID definition added to local database.")

    def edit_did_definition(self):
        row = self.did_database_table.currentRow()
        if row < 0:
            return

        item = self.did_database_table.item(row, 0)
        original_did = item.data(Qt.ItemDataRole.UserRole) if item else None

        try:
            self.did_database.add_or_update(
                self._did_editor_definition(),
                original_did=original_did,
            )
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "DID Database", str(error))
            return

        self.refresh_did_database_table()
        self.clear_did_editor()
        self.log("Custom DID definition updated.")

    def delete_did_definition(self):
        row = self.did_database_table.currentRow()
        if row < 0:
            return

        item = self.did_database_table.item(row, 0)
        did = item.data(Qt.ItemDataRole.UserRole) if item else None
        definition = self.did_database.get(did) if did is not None else None

        if not definition or definition.get("origin") == "Standard":
            QMessageBox.warning(
                self, "DID Database",
                "Standard DID definitions are protected."
            )
            return

        answer = QMessageBox.question(
            self,
            "Delete DID",
            f"Delete local definition 0x{did:04X} ({definition['name']})?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            self.did_database.delete(did)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "DID Database", str(error))
            return

        self.refresh_did_database_table()
        self.clear_did_editor()
        self.log(f"Custom DID 0x{did:04X} removed from local database.")

    def read_selected_did(self):
        row = self.did_database_table.currentRow()
        if row < 0:
            QMessageBox.information(
                self, "Read DID", "Select a DID from the database first."
            )
            return

        item = self.did_database_table.item(row, 0)
        did = item.data(Qt.ItemDataRole.UserRole) if item else None
        definition = self.did_database.get(did) if did is not None else None
        if definition:
            self.read_did(did, definition["name"])

    def read_did(self, did, description):
        try:
            request = UdsServices.read_data_by_identifier(did)
        except (ValueError, TypeError) as error:
            QMessageBox.warning(
                self,
                "Read DID",
                str(error)
            )
            return

        response = self.execute_request(
            request,
            f"Read Data By Identifier 0x{did:04X}"
        )

        if response is None or not response["positive"]:
            return

        if response.get("service_id") != 0x22:
            self.log("ERROR: Unexpected service ID in Read DID response.")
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
        definition = self.did_database.get(did)

        if definition and len(data) != definition["length"]:
            self.log(
                f"ERROR: DID 0x{did:04X} length mismatch: "
                f"expected {definition['length']}, received {len(data)}."
            )
            return

        value = decode_did_value(did, definition, data)
        if value is None:
            self.log(f"ERROR: Unable to decode DID 0x{did:04X}.")
            return

        if did == 0xF190:
            self.ecu_vin_value_label.setText(f"VIN: {value}")
        elif did == 0xF40C:
            self.ecu_rpm_value_label.setText(f"Engine RPM: {value}")
        elif did == 0xF405:
            self.ecu_temperature_value_label.setText(
                f"Coolant Temperature: {value}"
            )
        elif did == 0xF40D:
            self.ecu_speed_value_label.setText(f"Vehicle Speed: {value}")

        self.log(f"{description}: {value}")


    # --------------------------------------------------
    # WRITE DATA BY IDENTIFIER - SERVICE 0x2E
    # --------------------------------------------------

    def write_did(self):
        if self.active_session != 0x03:
            QMessageBox.warning(
                self,
                "Write DID",
                "Select and activate Extended Session (0x03) first."
            )
            return

        if not self.security_unlocked:
            QMessageBox.warning(
                self,
                "Write DID",
                "Security Access must be unlocked first."
            )
            return

        did = self.write_did_combo.currentData()
        text = self.write_did_input.text().strip()

        if not text:
            QMessageBox.warning(
                self,
                "Write DID",
                "Enter a value before writing."
            )
            return

        try:
            if did == 0xF40C:
                value = int(text)

                if not 0 <= value <= 10000:
                    raise ValueError("RPM must be between 0 and 10000.")

                data = (value * 4).to_bytes(2, "big")
                description = f"{value} RPM"

            elif did == 0xF405:
                value = int(text)

                if not -40 <= value <= 215:
                    raise ValueError(
                        "Temperature must be between -40 and 215 °C."
                    )

                data = bytes([value + 40])
                description = f"{value} °C"

            elif did == 0xF40D:
                value = int(text)

                if not 0 <= value <= 255:
                    raise ValueError(
                        "Vehicle speed must be between 0 and 255 km/h."
                    )

                data = bytes([value])
                description = f"{value} km/h"

            elif did == 0xF40F:
                value = float(text)

                if not 0 <= value <= 20:
                    raise ValueError(
                        "Voltage must be between 0 and 20 V."
                    )

                millivolts = round(value * 1000)

                if millivolts > 20000:
                    raise ValueError("Voltage exceeds 20 V.")

                data = millivolts.to_bytes(2, "big")
                description = f"{value:g} V"

            else:
                raise ValueError("Unsupported writable DID.")

        except (ValueError, OverflowError) as error:
            QMessageBox.warning(
                self,
                "Invalid DID Value",
                str(error)
            )
            return

        confirmation = QMessageBox.question(
            self,
            "Confirm Write DID",
            (
                f"Confirmi scrierea în ECU?\n\n"
                f"DID: 0x{did:04X}\n"
                f"Data: {data.hex(' ').upper()}\n\n"
                "Operația poate modifica permanent datele ECU."
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if confirmation != QMessageBox.StandardButton.Yes:
            return

        request = UdsServices.write_data_by_identifier(did, data)

        response = self.execute_request(
            request,
            f"Write Data By Identifier 0x{did:04X}"
        )

        if response is None or not response["positive"]:
            return

        expected_did = did.to_bytes(2, "big")

        if (
            response.get("service_id") != 0x2E
            or response.get("payload") != expected_did
        ):
            self.log(
                "ERROR: ECU returned an unexpected "
                "Write Data By Identifier response."
            )

            QMessageBox.warning(
                self,
                "Write DID",
                "The ECU response did not confirm the requested DID."
            )
            return

        self.log(
            f"DID 0x{did:04X} successfully written: {description}"
        )

        QMessageBox.information(
            self,
            "Write DID Successful",
            f"DID: 0x{did:04X}\n"
            f"Value: {description}\n"
            "ECU confirmed the write operation."
        )

    # --------------------------------------------------
    # READ DIAGNOSTIC TROUBLE CODES
    # --------------------------------------------------

    def describe_dtc_status(self, status):
        flags = [
            (0x01, "Test Failed"),
            (0x02, "Failed This Operation Cycle"),
            (0x04, "Pending DTC"),
            (0x08, "Confirmed DTC"),
            (0x10, "Not Completed Since Clear"),
            (0x20, "Failed Since Clear"),
            (0x40, "Not Completed This Cycle"),
            (0x80, "Warning Indicator Requested"),
        ]

        details = [
            name for bit, name in flags
            if status & bit
        ]

        if status & 0x01:
            condition = "Active"
            background = "#991b1b"
        elif status & 0x04:
            condition = "Pending"
            background = "#854d0e"
        elif status & 0x08:
            condition = "Confirmed"
            background = "#9a3412"
        else:
            condition = "No failure flag"
            background = "#166534"

        if not details:
            details = ["No status flags set"]

        return condition, ", ".join(details), background


    def _save_dtc_history_scan(self, status_mask):
        records = []
        for row in range(self.dtc_table.rowCount()):
            values = [
                self.dtc_table.item(row, column)
                for column in range(8)
            ]
            if not values[0] or not values[1]:
                continue
            try:
                status = int(values[1].text(), 16)
            except (TypeError, ValueError):
                continue

            records.append({
                "code": values[0].text(),
                "status": status,
                "condition": values[2].text() if values[2] else "",
                "details": values[3].text() if values[3] else "",
                "description": values[4].text() if values[4] else "",
                "system": values[5].text() if values[5] else "",
                "component": values[6].text() if values[6] else "",
                "severity": values[7].text() if values[7] else "",
            })

        manufacturer = (
            self.get_dtc_manufacturer()
            if callable(self.get_dtc_manufacturer) else None
        )
        vin = (
            self.get_dtc_vin()
            if callable(self.get_dtc_vin) else None
        )

        try:
            transport = getattr(
                getattr(self, "uds", None), "transport", None
            )
            tx_id = getattr(transport, "tx_id", None)
            rx_id = getattr(transport, "rx_id", None)

            changes = self.dtc_history_store.record_scan(
                records,
                vin=vin,
                manufacturer=manufacturer,
                status_mask=status_mask,
                tx_id=tx_id,
                rx_id=rx_id,
            )
            self.log(
                f"DTC history saved: {len(records)} code(s), "
                f"{len(changes)} change(s)."
            )
        except Exception as error:
            self.log(f"WARNING: Could not save DTC history: {error}")

    def show_dtc_history(self):
        """Afișează istoricul DTC într-o fereastră dedicată."""

        try:
            entries = self.dtc_history_store.history(50)
        except Exception as error:
            QMessageBox.warning(self, "DTC History", str(error))
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("DTC History — Diagnostic Records")
        dialog.resize(1050, 680)
        dialog.setMinimumSize(780, 500)

        # Culori preluate din tema activă a aplicației.
        theme = getattr(self, "_response_log_theme", {}) or {}
        window_bg = theme.get("background", theme.get("panel", "#F3F6FA"))
        panel_bg = theme.get("panel", "#FFFFFF")
        text_color = theme.get("text", "#172033")
        muted_color = theme.get("muted", "#64748B")
        border_color = theme.get("secondary", "#CBD5E1")
        primary_color = theme.get("primary", "#2563EB")

        dialog.setStyleSheet(f"""
            QDialog {{
                background-color: {window_bg};
                color: {text_color};
            }}
            QLabel {{
                color: {text_color};
            }}
            QLabel#historyTitle {{
                color: {text_color};
                font-size: 21px;
                font-weight: 700;
            }}
            QLabel#historySubtitle {{
                color: {muted_color};
                font-size: 11px;
            }}
            QFrame#summaryCard {{
                background-color: {panel_bg};
                border: 1px solid {border_color};
                border-radius: 9px;
            }}
            QLabel#summaryValue {{
                color: {text_color};
                font-size: 22px;
                font-weight: 700;
            }}
            QLabel#summaryCaption {{
                color: {muted_color};
                font-size: 10px;
            }}
            QTableWidget {{
                background-color: {panel_bg};
                alternate-background-color: {window_bg};
                color: {text_color};
                border: 1px solid {border_color};
                gridline-color: {border_color};
                selection-background-color: {primary_color};
                selection-color: white;
            }}
            QHeaderView::section {{
                background-color: {window_bg};
                color: {text_color};
                border: none;
                border-bottom: 1px solid {border_color};
                padding: 9px 6px;
                font-weight: 600;
            }}
            QTextEdit {{
                background-color: {panel_bg};
                color: {text_color};
                border: 1px solid {border_color};
                border-radius: 7px;
                padding: 9px;
                font-size: 12px;
            }}
            QPushButton {{
                background-color: {primary_color};
                color: white;
                border: none;
                border-radius: 6px;
                padding: 8px 18px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {primary_color};
            }}
        """)

        root = QVBoxLayout(dialog)
        root.setContentsMargins(22, 18, 22, 16)
        root.setSpacing(13)

        title = QLabel("DTC Diagnostic History")
        title.setObjectName("historyTitle")
        root.addWidget(title)

        subtitle = QLabel(
            "Istoric persistent al scanărilor și modificărilor detectate"
        )
        subtitle.setObjectName("historySubtitle")
        root.addWidget(subtitle)

        total_scans = len(entries)
        latest_total = entries[0]["total"] if entries else 0
        new_changes = sum(
            1 for entry in entries
            for change in entry["changes"]
            if change.get("type") == "NEW"
        )
        status_changes = sum(
            1 for entry in entries
            for change in entry["changes"]
            if change.get("type") == "STATUS_CHANGED"
        )

        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)

        def add_card(value, caption):
            card = QFrame()
            card.setObjectName("summaryCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(14, 10, 14, 10)

            value_label = QLabel(str(value))
            value_label.setObjectName("summaryValue")
            caption_label = QLabel(caption)
            caption_label.setObjectName("summaryCaption")

            card_layout.addWidget(value_label)
            card_layout.addWidget(caption_label)
            cards_layout.addWidget(card)

        add_card(total_scans, "SAVED SCANS")
        add_card(latest_total, "LATEST DTC COUNT")
        add_card(new_changes, "NEW DTC EVENTS")
        add_card(status_changes, "STATUS CHANGES")

        root.addLayout(cards_layout)

        section_label = QLabel("SCAN RECORDS")
        section_label.setStyleSheet(
            "font-size: 11px; font-weight: 700; color: #475569;"
        )
        root.addWidget(section_label)

        table = QTableWidget(0, 6)
        table.setHorizontalHeaderLabels([
            "Scan",
            "Date / Time",
            "VIN",
            "ECU",
            "DTCs",
            "Changes",
        ])
        table.setAlternatingRowColors(True)
        table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        table.setWordWrap(False)
        table.setTextElideMode(Qt.TextElideMode.ElideRight)
        table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        table.verticalHeader().setVisible(False)
        table.setShowGrid(True)

        header = table.horizontalHeader()

        # Coloane compacte: toate rămân vizibile fără scroll orizontal.
        for column in range(5):
            header.setSectionResizeMode(
                column, QHeaderView.ResizeMode.Fixed
            )

        header.setSectionResizeMode(
            5, QHeaderView.ResizeMode.Stretch
        )

        table.setColumnWidth(0, 58)   # Scan ID
        table.setColumnWidth(1, 145)  # Date / Time
        table.setColumnWidth(2, 165)  # VIN
        table.setColumnWidth(3, 115)  # ECU
        table.setColumnWidth(4, 55)   # DTC count

        details = QTextEdit()
        details.setReadOnly(True)
        details.setMinimumHeight(125)
        details.setPlaceholderText(
            "Selectează o scanare pentru a vedea detaliile."
        )

        def describe_changes(changes):
            if not changes:
                return "No changes"

            counts = {
                "NEW": 0,
                "STATUS_CHANGED": 0,
                "CLEARED_OR_ABSENT": 0,
            }
            for change in changes:
                kind = change.get("type")
                if kind in counts:
                    counts[kind] += 1

            parts = []
            if counts["NEW"]:
                parts.append(f"New: {counts['NEW']}")
            if counts["STATUS_CHANGED"]:
                parts.append(f"Changed: {counts['STATUS_CHANGED']}")
            if counts["CLEARED_OR_ABSENT"]:
                parts.append(f"Absent: {counts['CLEARED_OR_ABSENT']}")
            return "  |  ".join(parts) if parts else "No changes"

        def show_details(row, column=0):
            if row < 0 or row >= len(entries):
                return

            entry = entries[row]
            lines = [
                f"SCAN #{entry['id']}",
                f"Date: {entry['scanned_at']}",
                f"VIN: {entry['vin'] or 'Not available'}",
                f"ECU: {entry['manufacturer'] or 'Not identified (AUTO)'}",
                f"DTC count: {entry['total']}",
                "",
                "DETECTED CHANGES",
                "------------------------------",
            ]

            changes = entry["changes"]
            if not changes:
                lines.append("No changes detected compared with previous scan.")
            else:
                for change in changes:
                    kind = change.get("type", "UNKNOWN")
                    code = change.get("code", "")
                    if kind == "NEW":
                        lines.append(f"[NEW] {code}")
                    elif kind == "STATUS_CHANGED":
                        old = change.get("old", 0)
                        new = change.get("new", 0)
                        lines.append(
                            f"[STATUS CHANGED] {code}: "
                            f"0x{old:02X} -> 0x{new:02X}"
                        )
                    elif kind == "CLEARED_OR_ABSENT":
                        lines.append(f"[ABSENT FROM SCAN] {code}")
                    else:
                        lines.append(f"[{kind}] {code}")

                lines.extend([
                    "",
                    "Note: An absent DTC is not proof that the ECU "
                    "has cleared it. It may also be absent because "
                    "of the selected status mask.",
                ])

            details.setPlainText("\n".join(lines))

        for entry in entries:
            row = table.rowCount()
            table.insertRow(row)

            changes_text = describe_changes(entry["changes"])
            values = [
                str(entry["id"]),
                str(entry["scanned_at"]),
                entry["vin"] or "—",
                entry["manufacturer"] or "—",
                str(entry["total"]),
                changes_text,
            ]

            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column in (0, 4):
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignCenter
                    )
                table.setItem(row, column, item)

            table.setRowHeight(row, 31)

        table.cellClicked.connect(show_details)

        root.addWidget(table, 3)

        details_title = QLabel("SCAN DETAILS")
        details_title.setStyleSheet(
            "font-size: 11px; font-weight: 700; color: #475569;"
        )
        root.addWidget(details_title)
        root.addWidget(details, 1)

        if entries:
            table.selectRow(0)
            show_details(0)
        else:
            details.setPlainText(
                "No DTC scans have been saved yet.\n"
                "Run Read DTCs to create the first history record."
            )

        footer = QHBoxLayout()
        footer.addStretch()

        close_button = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Close
        )
        close_button.rejected.connect(dialog.reject)
        close_button.accepted.connect(dialog.accept)
        footer.addWidget(close_button)

        root.addLayout(footer)
        dialog.exec()


    def export_dtc_history_report(self):
        destination, _ = QFileDialog.getSaveFileName(
            self,
            "Export DTC Diagnostic Report",
            "dtc_diagnostic_report.html",
            "HTML files (*.html)",
        )
        if not destination:
            return
        if not destination.lower().endswith(".html"):
            destination += ".html"

        try:
            count = self.dtc_history_store.export_html(destination)
            QMessageBox.information(
                self,
                "DTC Report Export",
                f"Export completed.\nScans: {count}\nFile: {destination}",
            )
        except Exception as error:
            QMessageBox.warning(self, "DTC Report Export", str(error))

    def read_dtcs(self):
        status_mask = self.status_mask_combo.currentData()

        request = bytes([0x19, 0x02, status_mask])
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

        manufacturer = (
            self.get_dtc_manufacturer()
            if callable(self.get_dtc_manufacturer)
            else None
        )
        vin = (
            self.get_dtc_vin()
            if callable(self.get_dtc_vin)
            else None
        )

        for _ in range(dtc_count):
            code = int.from_bytes(
                dtc_data[offset:offset + 3],
                "big"
            )
            status = dtc_data[offset + 3]

            row = self.dtc_table.rowCount()
            self.dtc_table.insertRow(row)

            code_item = QTableWidgetItem(f"0x{code:06X}")
            status_item = QTableWidgetItem(f"0x{status:02X}")
            status_item.setToolTip("UDS DTC status byte")

            condition, details, background = (
                self.describe_dtc_status(status)
            )

            condition_item = QTableWidgetItem(condition)
            condition_item.setBackground(QBrush(QColor(background)))
            condition_item.setForeground(QBrush(QColor("#ffffff")))

            details_item = QTableWidgetItem(details)
            details_item.setToolTip(details)

            if self.dtc_database is not None:
                description_data = self.dtc_database.lookup(
                    code,
                    manufacturer=manufacturer,
                    vin=vin,
                )
            else:
                description_data = {
                    "description": "DTC database unavailable",
                    "system": "Unknown",
                    "component": "Unknown",
                    "severity": "Unknown",
                    "recommendation": "Consult manufacturer documentation",
                    "found": False,
                }

            description_item = QTableWidgetItem(
                description_data["description"]
            )
            tooltip_lines = [
                "Recommendation: " + description_data["recommendation"]
            ]

            source_name = (
                description_data.get("source_name")
                or description_data.get("database")
            )
            if source_name:
                tooltip_lines.extend(["", "Source: " + str(source_name)])

            source_file = description_data.get("source_file")
            if source_file:
                tooltip_lines.append("Source file: " + str(source_file))

            source_url = description_data.get("source_url")
            if source_url:
                tooltip_lines.append("Source reference: " + str(source_url))

            if description_data.get("ambiguous"):
                tooltip_lines.extend([
                    "",
                    "WARNING: Multiple definitions exist for this DTC.",
                    "Identify the ECU before selecting a definition.",
                ])

                for index, candidate in enumerate(
                    description_data.get("candidates", []), 1
                ):
                    tooltip_lines.append(
                        f"{index}. "
                        f"{candidate.get('description') or 'No description'} "
                        f"| ECU supplier: "
                        f"{candidate.get('ecu_manufacturer') or 'Unknown'}"
                    )

            applicability = description_data.get("applicability")
            if applicability:
                tooltip_lines.extend(["", "Applicability: " + str(applicability)])

            variants = description_data.get("variants", [])
            if variants:
                tooltip_lines.extend(["", "Known variants:"])
                for index, variant in enumerate(variants, 1):
                    if isinstance(variant, dict):
                        variant_description = variant.get(
                            "description", "No description"
                        )
                        variant_applicability = variant.get("applicability")
                        variant_source = variant.get("source")

                        line = f"{index}. {variant_description}"
                        if variant_applicability:
                            line += f" [Applies to: {variant_applicability}]"
                        if variant_source:
                            line += f" [Source: {variant_source}]"
                    else:
                        line = f"{index}. {variant}"

                    tooltip_lines.append(line)

            source = description_data.get("source")
            if source and not source_name:
                tooltip_lines.extend(["", "Source: " + str(source)])

            source_url = description_data.get("source_url")
            if source_url and not description_data.get("source_file"):
                tooltip_lines.append("Source URL: " + str(source_url))

            reference = description_data.get("reference")
            if reference:
                tooltip_lines.append("Reference: " + str(reference))

            description_item.setToolTip("\n".join(tooltip_lines))

            system_item = QTableWidgetItem(description_data["system"])
            component_item = QTableWidgetItem(description_data["component"])
            severity_item = QTableWidgetItem(description_data["severity"])

            # V17: Centrare continutul tuturor celulelor DTC.
            row_items = (
                code_item,
                status_item,
                condition_item,
                details_item,
                description_item,
                system_item,
                component_item,
                severity_item,
            )

            for column, item in enumerate(row_items):
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignCenter
                )
                self.dtc_table.setItem(row, column, item)

            # V17: Condition vizibil permanent in Light si Dark Mode.
            # Pastram condition_item pentru istoricul DTC.
            condition_label = QLabel(condition)
            condition_label.setObjectName("dtcConditionBadge")
            condition_label.setAlignment(
                Qt.AlignmentFlag.AlignCenter
            )
            condition_label.setFont(self.dtc_table.font())
            condition_label.setMinimumHeight(26)
            condition_label.setAttribute(
                Qt.WidgetAttribute.WA_TransparentForMouseEvents,
                True
            )
            condition_label.setStyleSheet(
                "QLabel#dtcConditionBadge {"
                f"background-color: {background};"
                "color: #FFFFFF;"
                "font-weight: bold;"
                "border: none;"
                "border-radius: 5px;"
                "padding: 3px 6px;"
                "}"
            )

            self.dtc_table.setCellWidget(
                row, 2, condition_label
            )

            offset += 4

        self.dtc_table.resizeRowsToContents()
        self._save_dtc_history_scan(status_mask)

        self.log(
            f"DTC read completed. Found {dtc_count} code(s), "
            f"status availability mask 0x{returned_mask:02X}."
        )

    # --------------------------------------------------
    # READ DTC FREEZE FRAME - SERVICE 0x19 / SUBFUNCTION 0x04
    # --------------------------------------------------

    def read_dtc_freeze_frame(self):
        selected_rows = self.dtc_table.selectionModel().selectedRows()

        if not selected_rows:
            QMessageBox.warning(
                self,
                "Read Freeze Frame",
                "Select a DTC from the table first."
            )
            return

        row = selected_rows[0].row()
        code_item = self.dtc_table.item(row, 0)

        if code_item is None:
            QMessageBox.warning(
                self,
                "Read Freeze Frame",
                "The selected DTC row is incomplete."
            )
            return

        try:
            dtc = int(code_item.text().strip(), 16)
            record_number = self.freeze_frame_record_spin.value()
            request = UdsServices.read_dtc_snapshot_by_dtc(
                dtc,
                record_number
            )
        except (TypeError, ValueError) as error:
            QMessageBox.warning(
                self,
                "Read Freeze Frame",
                str(error)
            )
            return

        response = self.execute_request(
            request,
            "Read DTC Freeze Frame"
        )

        if response is None:
            return

        if not response.get("positive", False):
            if response.get("nrc") == 0x12:
                QMessageBox.information(
                    self,
                    "Freeze Frame Not Supported",
                    "The ECU does not support ReadDTCInformation "
                    "subfunction 0x04."
                )
            else:
                QMessageBox.warning(
                    self,
                    "Freeze Frame Rejected",
                    response.get("description", "The ECU rejected the request.")
                )
            return

        if response.get("service_id") != 0x19:
            self.log("ERROR: Unexpected service ID in Freeze Frame response.")
            QMessageBox.warning(
                self,
                "Invalid Freeze Frame Response",
                "The ECU returned an unexpected positive service ID."
            )
            return

        payload = response.get("payload", b"")
        if not isinstance(payload, (bytes, bytearray, memoryview)):
            self.log("ERROR: Invalid Freeze Frame payload type.")
            return

        payload = bytes(payload)

        # Payload after positive SID 0x59:
        # subfunction, DTC(3), status, record number,
        # number of identifiers, identifier/data records.
        if len(payload) < 7 or payload[0] != 0x04:
            self.log("ERROR: Invalid or incomplete Freeze Frame response.")
            QMessageBox.warning(
                self,
                "Invalid Freeze Frame Response",
                "The response is too short or has an unexpected subfunction."
            )
            return

        returned_dtc = int.from_bytes(payload[1:4], "big")
        returned_status = payload[4]
        returned_record = payload[5]
        identifier_count = payload[6]
        record_data = payload[7:]

        if returned_dtc != dtc:
            self.log(
                "ERROR: Freeze Frame response DTC does not match request."
            )
            QMessageBox.warning(
                self,
                "Invalid Freeze Frame Response",
                "The ECU returned a different DTC than requested."
            )
            return

        if returned_record != record_number:
            self.log(
                "ERROR: Freeze Frame response record number mismatch."
            )
            QMessageBox.warning(
                self,
                "Invalid Freeze Frame Response",
                "The ECU returned a different Snapshot record number."
            )
            return

        raw_hex = record_data.hex(" ").upper() if record_data else "(empty)"

        self.log(
            f"Freeze Frame received: DTC 0x{dtc:06X}, "
            f"record 0x{returned_record:02X}, "
            f"identifiers: {identifier_count}."
        )

        QMessageBox.information(
            self,
            "DTC Freeze Frame",
            f"DTC: 0x{dtc:06X}\n"
            f"Status: 0x{returned_status:02X}\n"
            f"Snapshot record: 0x{returned_record:02X}\n"
            f"Number of identifiers: {identifier_count}\n\n"
            f"Raw Snapshot data:\n{raw_hex}"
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

    def _response_log_classify(self, message):
        """Identifică tipul mesajului și serviciul UDS asociat."""
        message = str(message)
        category = "Other"
        service = self._response_log_current_service

        if message.startswith("TX "):
            category = "TX"
            try:
                payload_text = message.rsplit(":", 1)[1].strip()
                first_byte = payload_text.split()[0]
                int(first_byte, 16)
                service = first_byte.upper()
                self._response_log_current_service = service
            except (IndexError, ValueError):
                service = ""

        elif message.startswith("RX Positive:"):
            category = "Positive"

        elif message.startswith("RX Negative:"):
            category = "Negative"

        elif message.startswith("ERROR:"):
            category = "Error"

        return category, service

    def _refresh_response_log(self, *args):
        """Reafișează istoricul cu filtre și formatare adaptată temei."""
        if not hasattr(self, "response_log"):
            return

        service_filter = self.response_log_service_filter.currentData()
        type_filter = self.response_log_type_filter.currentData()
        search_text = self.response_log_search.text().strip().casefold()

        scrollbar = self.response_log.verticalScrollBar()
        was_at_bottom = scrollbar.value() >= scrollbar.maximum() - 2
        theme = self._response_log_theme

        category_colors = {
            "TX": theme["primary"],
            "Positive": theme["success"],
            "Negative": theme["warning"],
            "Error": theme["danger"],
            "Other": theme["muted"],
        }

        lines = []

        for entry in self._response_log_entries:
            if service_filter and entry["service"] != service_filter:
                continue
            if type_filter and entry["type"] != type_filter:
                continue

            searchable = (
                entry["message"] + " " + entry["service"]
            ).casefold()
            if search_text and search_text not in searchable:
                continue

            category = entry["type"]
            color = category_colors.get(category, theme["muted"])
            timestamp = html_escape(entry["timestamp"])
            message = html_escape(entry["message"])
            service = html_escape(entry["service"])

            service_html = (
                f'<span style="color:{theme["muted"]}">'
                f'[{service}]</span> '
                if service else ""
            )

            lines.append(
                '<div style="margin:3px 0;padding:5px 7px;'
                f'border-left:3px solid {color};">'
                f'<span style="color:{theme["muted"]};font-size:9pt">'
                f'{timestamp}</span> '
                f'<b style="color:{color}">{html_escape(category)}</b> '
                f'{service_html}'
                f'<span style="color:{theme["text"]}">{message}</span>'
                '</div>'
            )

        if not lines:
            empty_message = (
                "No log entries match the selected filters."
                if self._response_log_entries
                else "UDS traffic and ROE notifications appear here."
            )
            lines.append(
                '<p style="margin:0;padding:14px 8px;'
                f'color:{theme["muted"]};'
                'font-family:Menlo,monospace;font-size:10pt;'
                'line-height:1.6;">'
                f'{html_escape(empty_message)}'
                '</p>'
            )

        self.response_log.setHtml(
            '<html><body style="'
            f'background-color:{theme["panel"]};'
            f'color:{theme["text"]};'
            'font-family:Menlo,monospace;font-size:10pt;'
            'margin:8px;">'
            + "".join(lines)
            + '</body></html>'
        )

        if was_at_bottom:
            scrollbar.setValue(scrollbar.maximum())

    def export_response_log_csv(self):
        """Exportă întregul istoric păstrat, indiferent de filtre."""
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Export UDS Response Log",
            f"uds_response_log_{datetime.now():%Y%m%d_%H%M%S}.csv",
            "CSV Files (*.csv)"
        )

        if not filename:
            return

        if not filename.lower().endswith(".csv"):
            filename += ".csv"

        try:
            with open(
                filename, "w", newline="", encoding="utf-8-sig"
            ) as csv_file:
                writer = csv.DictWriter(
                    csv_file,
                    fieldnames=("timestamp", "type", "service", "message")
                )
                writer.writeheader()
                writer.writerows(self._response_log_entries)

            QMessageBox.information(
                self,
                "Export Complete",
                f"Response Log exported successfully:\\n{filename}"
            )

        except (OSError, csv.Error) as error:
            QMessageBox.warning(
                self,
                "Export Failed",
                str(error)
            )

    def log(self, message):
        try:
            message = str(message)
            category, service = self._response_log_classify(message)

            entry = {
                "timestamp": datetime.now().astimezone().isoformat(
                    timespec="seconds"
                ),
                "type": category,
                "service": service,
                "message": message,
            }

            self._response_log_entries.append(entry)
            del self._response_log_entries[:-500]

            # Adaugă automat serviciile noi în selector.
            if service:
                existing = [
                    self.response_log_service_filter.itemData(index)
                    for index in range(
                        self.response_log_service_filter.count()
                    )
                ]
                if service not in existing:
                    self.response_log_service_filter.addItem(
                        f"0x{service}", service
                    )

            self._refresh_response_log()

        except (RuntimeError, AttributeError):
            pass

    # --------------------------------------------------
    # WIDGET LIFECYCLE
    # --------------------------------------------------

    def closeEvent(self, event):
        """Oprește worker-ul Live Data înainte de închiderea ferestrei."""

        # LIVE_DATA_SAFE_ASYNC_CLOSE
        worker = self._live_data_worker

        if worker is not None and worker.isRunning():
            event.ignore()

            if not getattr(self, "_close_pending", False):
                self._close_pending = True
                worker.finished.connect(self.close)

            self._set_live_data_status(
                "Live Data: Waiting for worker to stop", "waiting"
            )
            worker.requestInterruption()

            # Verifică dacă worker-ul s-a terminat între timp.
            if not worker.isRunning():
                self.close()

            return

        self._close_pending = False
        self.stop_live_data()

        self.tester_present_timer.stop()
        self.s3_session_timer.stop()
        self.monitor_timer.stop()
        self.roe_monitor_timer.stop()
        self.security_seed_timer.stop()

        self.security_seed = None
        self.security_seed_received_at = None
        self.security_unlocked = False
        self.set_security_status(False)

        super().closeEvent(event)

    def poll_unsolicited_uds_responses(self):
        """Preia și afișează răspunsurile UDS nesolicitate."""

        if not self.can_manager.connected:
            return

        processed = 0

        while processed < self.UDS_MAX_UNSOLICITED_PER_TICK:
            response = (
                self.can_manager.receive_unsolicited_uds_response(
                    timeout=0
                )
            )

            if response is None:
                break

            payload = response.get("payload", b"")
            metadata = response.get("metadata") or {}
            timestamp = response.get("timestamp")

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
                f"UDS UNSOLICITED RESPONSE: {formatted_payload}"
            )

            if timestamp is not None:
                self.log(f"UDS timestamp: {timestamp:.3f}")

            if metadata:
                self.log(f"UDS metadata: {metadata}")

            processed += 1

