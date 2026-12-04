
from pathlib import Path
from gui.brand_dialogs import QMessageBox
import os
import json
import csv
from collections import deque
from statistics import median, pstdev
import time
from can_module.section_icons import render_section_svg, SvgIconLabel
from PySide6.QtCore import Qt, QSize, Signal, QTimer, QRectF
from PySide6.QtGui import QPixmap, QPainter, QIcon, QPalette, QColor
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QDoubleSpinBox,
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
    QStyledItemDelegate,
    QStyle,
    QListWidget,
    QFileDialog,
    QHeaderView,
    QSizePolicy,
    QScrollArea,
    QTabWidget,
)

from can_module.can_filters import CANFilterManager
from can_module.can_receiver import CANReceiver
from can_module.can_monitor_features import CANAdvancedPanel
from can_module.can_intelligence import CANIntelligencePanel
from can_module.can_monitor_v2 import CANMonitorV2Panel
from can_module.can_monitor_tools import CANMonitorToolsPanel
from can_module.role_icons import set_role_svg_icon


class CANStatisticsItem(QTableWidgetItem):
    """Permite sortarea numerica a valorilor din statistici."""

    SORT_ROLE = Qt.ItemDataRole.UserRole + 1

    def __lt__(self, other):
        left = self.data(self.SORT_ROLE)
        right = other.data(self.SORT_ROLE)

        if left is not None and right is not None:
            return float(left) < float(right)

        return str(self.text()).casefold() < str(other.text()).casefold()


class CANDataDelegate(QStyledItemDelegate):
    """Evidențiază individual octeții modificați din coloana DATA."""

    def paint(self, painter, option, index):
        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        changed = set(
            index.data(Qt.ItemDataRole.UserRole) or []
        )

        if not changed:
            super().paint(painter, option, index)
            return

        painter.save()

        selected = bool(
            option.state & QStyle.StateFlag.State_Selected
        )

        background = option.palette.color(
            QPalette.ColorRole.Highlight
            if selected else QPalette.ColorRole.Base
        )
        foreground = option.palette.color(
            QPalette.ColorRole.HighlightedText
            if selected else QPalette.ColorRole.Text
        )

        painter.fillRect(option.rect, background)
        painter.setFont(option.font)

        metrics = painter.fontMetrics()
        tokens = text.split()
        widths = [
            metrics.horizontalAdvance(token) + 4
            for token in tokens
        ]
        total_width = (
            sum(widths) + max(0, len(tokens) - 1) * 3
        )

        x = option.rect.x() + max(
            4, (option.rect.width() - total_width) // 2
        )
        y = option.rect.y() + 3
        height = option.rect.height() - 6

        for position, token in enumerate(tokens):
            width = widths[position]

            if position in changed:
                painter.setBrush(QColor(255, 153, 51, 65))
                painter.setPen(QColor(255, 153, 51))
                painter.drawRoundedRect(
                    x, y, width, height, 4, 4
                )

            painter.setPen(foreground)
            painter.drawText(
                x, y, width, height,
                Qt.AlignmentFlag.AlignCenter,
                token
            )
            x += width + 3

        painter.restore()


class CANMonitor(QWidget):
    """Interfața pentru monitorizarea traficului CAN."""

    counters_updated = Signal(int, int)
    dashboard_message = Signal(object)
    error_reported = Signal(str)
    error_frame_count_updated = Signal(int)

    MAX_TABLE_ROWS = 1000

    def __init__(self, parent=None, receiver_callback=None):
        super().__init__(parent)
        self.setStyleSheet("QGroupBox::title { font-family: Arial; font-size: 14px; font-weight: 700; }")

        self.filter_manager = CANFilterManager()
        self.software_filter_enabled = True

        self.can_receiver = None
        self.receiver_bus = None
        self.receiver_logger = None
        self.connection_available = False
        self.receiver_callback = receiver_callback
        self.can_manager = getattr(self.receiver_callback, '__self__', None)
        self.receiver_manually_stopped = False

        self.received_count = 0
        self.error_frame_count = 0
        self.displayed_count = 0
        self.paused_count = 0
        self._previous_can_data = {}
        self._last_can_timestamp = {}
        self.is_paused = False

        # Statistici pentru estimarea CAN Bus Load
        self.bus_load_rx_bits = 0

        # CAN Message Statistics
        self.STATISTICS_TIMEOUT_MS = 1500
        self.STATISTICS_WINDOW_SECONDS = 1.0
        self._can_statistics = {}
        self._can_watchlist = []
        self._can_anomalies = {}
        self._can_anomaly_active = {}
        self._can_anomaly_history_limit = 500
        self._can_escalation_seconds = 3.0
        self._can_recovery_stats = {
            "total": 0,
            "total_duration": 0.0,
            "last_duration": None,
        }

        self._anomaly_history_path = (
            Path(__file__).resolve().parent.parent
            / "data" / "can_anomaly_history.json"
        )
        # Testele trebuie sa porneasca cu istoric izolat.
        # Testele dedicate persistentei pot activa explicit acest flag.
        self._anomaly_persistence_enabled = (
            "PYTEST_CURRENT_TEST" not in os.environ
        )

        self._alert_settings_path = (
            Path(__file__).resolve().parent.parent
            / "data" / "can_alert_settings.json"
        )
        self._alert_settings = {
            "profile": "Normal",
            "rate_deviation": 0.50,
            "jitter_multiplier": 3.0,
            "missing_multiplier": 2.5,
            "escalation_seconds": 3.0,
            "sound_enabled": False,
        }
        self._load_can_alert_settings()

        # DBC SUPPORT
        self.dbc_database = None
        self.dbc_file_path = None

        # CAN_SEQUENCE_ANALYZER_V1
        self._sequence_learning = True
        self._sequence_previous = None
        self._sequence_transition_counts = {}
        self._sequence_source_totals = {}
        self._sequence_reported = set()
        self._sequence_frame_count = 0

        # CAN_SEQUENCE_ANALYZER_V3
        self._sequence_pattern_counts = {}
        self._sequence_recent = deque(maxlen=3)
        self._sequence_gap_samples = deque(maxlen=500)
        self._sequence_previous_arrival = None
        self._sequence_pending_incomplete = {}
        self._sequence_unseen_counts = {}
        self._sequence_order_reported = set()
        self._sequence_incomplete_counts = {}
        self._sequence_profile_path = (
            Path(__file__).resolve().parent.parent
            / "data" / "can_sequence_profile.json"
        )

        self.setup_ui()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._apply_uniform_heading_fonts)
        self.connect_signals()
        self._load_can_anomaly_history()
        self.refresh_can_anomalies()

        self.sequence_timeout_timer = QTimer(self)
        self.sequence_timeout_timer.setInterval(250)
        self.sequence_timeout_timer.timeout.connect(
            self._check_sequence_timeouts
        )
        self.sequence_timeout_timer.start()

        self.statistics_timer = QTimer(self)
        self.statistics_timer.setInterval(500)
        self.statistics_timer.timeout.connect(
            self.refresh_can_statistics
        )
        self.statistics_timer.start()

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
        renderer.render(painter, QRectF(pixmap.rect()))
        painter.end()

        return QIcon(pixmap)

    def add_section_header(self, layout, title, icon_name):
        header = QFrame()
        header.setObjectName("canSectionHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(2, 2, 2, 8)
        header_layout.setSpacing(1.5)

        icon_path = (

            Path(__file__).resolve().parent.parent

            / "assets" / "icons" / f"{icon_name}.svg"

        )

        icon_label = SvgIconLabel(icon_path, (24, 24))
        header_layout.addWidget(icon_label)

        title_label = QLabel(title)
        title_label.setStyleSheet(
            "font-size: 12px; font-weight: 800; "
            "letter-spacing: 1px; border: none;"
        )
        header_layout.addWidget(title_label)
        header_layout.addStretch()

        header.setStyleSheet(
            "QFrame#canSectionHeader { "
            "border-bottom: 1px solid rgba(148,163,184,55); }"
        )
        layout.insertWidget(0, header)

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
        self._apply_monitor_status_theme()

        header_layout.addWidget(self.monitor_status)
        main_layout.addLayout(header_layout)

        # MAIN MONITOR TABS
        self.monitor_tabs = QTabWidget()

        self.live_tab = QWidget()
        self.analytics_tab = QWidget()
        self.diagnostics_tab = QWidget()
        self.advanced_tools_tab = QWidget()

        self.live_scroll = QScrollArea(self.live_tab)
        self.analytics_scroll = QScrollArea(self.analytics_tab)
        self.diagnostics_scroll = QScrollArea(self.diagnostics_tab)
        self.advanced_scroll = QScrollArea(self.advanced_tools_tab)

        self.live_content = QWidget()
        self.analytics_content = QWidget()
        self.diagnostics_content = QWidget()
        self.advanced_content = QWidget()

        for scroll, content in (
            (self.live_scroll, self.live_content),
            (self.analytics_scroll, self.analytics_content),
            (self.diagnostics_scroll, self.diagnostics_content),
            (self.advanced_scroll, self.advanced_content),
        ):
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            scroll.setWidget(content)

        for page, scroll in (
            (self.live_tab, self.live_scroll),
            (self.analytics_tab, self.analytics_scroll),
            (self.diagnostics_tab, self.diagnostics_scroll),
            (self.advanced_tools_tab, self.advanced_scroll),
        ):
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.setSpacing(0)
            page_layout.addWidget(scroll)

        self.live_layout = QVBoxLayout(self.live_content)
        self.analytics_layout = QVBoxLayout(self.analytics_content)
        self.diagnostics_layout = QVBoxLayout(self.diagnostics_content)
        self.advanced_tools_layout = QVBoxLayout(self.advanced_content)

        for page_layout in (
            self.live_layout,
            self.analytics_layout,
            self.diagnostics_layout,
            self.advanced_tools_layout,
        ):
            page_layout.setContentsMargins(8, 8, 8, 8)
            page_layout.setSpacing(6)

        self.monitor_tabs.addTab(self.live_tab, self.load_svg_icon("monitor"), "LIVE MONITOR")
        self.monitor_tabs.addTab(self.analytics_tab, self.load_svg_icon("dashboard"), "ANALYTICS")
        self.monitor_tabs.addTab(self.diagnostics_tab, self.load_svg_icon("diagnostics"), "DIAGNOSTICS")
        self.monitor_tabs.addTab(self.advanced_tools_tab, self.load_svg_icon("ecu"), "ADVANCED FEATURES")

        main_layout.addWidget(self.monitor_tabs, 1)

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

        self.live_layout.addLayout(stats_layout)

        # FILTER PANEL
        filter_group = QGroupBox()
        filter_layout = QVBoxLayout(filter_group)
        self.add_section_header(filter_layout, "CAN FILTER CONFIGURATION", "can_filter")
        filter_layout.setContentsMargins(14, 12, 14, 12)
        filter_layout.setSpacing(10)

        fields_layout = QHBoxLayout()
        fields_layout.setSpacing(12)

        self.can_id_input = QLineEdit()
        self.can_id_input.setObjectName("canMonitorCanIdInput")
        self.can_id_input.setPlaceholderText("Ex: 7E0")
        self.can_id_input.setMinimumHeight(36)

        self.mask_input = QLineEdit()
        self.mask_input.setObjectName("canMonitorMaskInput")
        self.mask_input.setPlaceholderText("Ex: 7FF")
        self.mask_input.setText("7FF")
        self.mask_input.setMinimumHeight(36)

        self.frame_type = QComboBox()
        self.frame_type.setObjectName("canMonitorFrameType")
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
        self.add_filter_button.setProperty("canRole", "primary")
        self.remove_filter_button.setProperty("canRole", "danger")
        self.clear_filters_button.setProperty("canRole", "warning")

        set_role_svg_icon(self.add_filter_button, "transmit")
        set_role_svg_icon(self.remove_filter_button, "error")
        set_role_svg_icon(self.clear_filters_button, "logs")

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
        self.filter_enabled.setObjectName("canMonitorFilterEnabled")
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

        self.live_layout.addWidget(filter_group)

        # TRAFFIC CONTROLS
        traffic_toolbar = QHBoxLayout()
        traffic_toolbar.setSpacing(8)

        self.pause_button = QPushButton("Pause")
        self.clear_table_button = QPushButton("Clear Table")
        self.stop_receiver_button = QPushButton("Stop Receiver")
        self.pause_button.setProperty("canRole", "primary")
        self.clear_table_button.setProperty("canRole", "warning")
        self.stop_receiver_button.setProperty("canRole", "danger")
        self.stop_receiver_button.setEnabled(False)

        set_role_svg_icon(self.pause_button, "monitor")
        set_role_svg_icon(self.clear_table_button, "logs")
        set_role_svg_icon(self.stop_receiver_button, "receive")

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

        self.live_layout.addLayout(traffic_toolbar)

        # TRAFFIC TABLE
        traffic_group = QGroupBox()
        traffic_layout = QVBoxLayout(traffic_group)
        self.add_section_header(traffic_layout, "LIVE CAN TRAFFIC", "live_traffic")
        traffic_layout.setContentsMargins(12, 14, 12, 12)
        traffic_layout.setSpacing(6)

        # LIVE TRAFFIC SEARCH
        self.traffic_search = QLineEdit()
        self.traffic_search.setPlaceholderText(
            "Search CAN ID or DATA... (e.g. 7E8, 7F 22)"
        )
        self.traffic_search.setClearButtonEnabled(True)
        self.traffic_search.setMinimumHeight(42)
        self.traffic_search.setTextMargins(12, 0, 12, 0)
        self.traffic_search.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px;"
        )
        traffic_layout.addWidget(self.traffic_search)

        self.traffic_table = QTableWidget(0, 6)
        self.traffic_table.setItemDelegateForColumn(
            4, CANDataDelegate(self.traffic_table)
        )
        self.traffic_table.setHorizontalHeaderLabels([
            "TIMESTAMP", "CAN ID", "FRAME TYPE", "DLC", "DATA BYTES", "DELTA TIME"
        ])

        self.traffic_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        # Reserve enough horizontal space for highlighted CAN data bytes.
        self.traffic_table.horizontalHeader().setSectionResizeMode(
            4, QHeaderView.ResizeMode.Fixed
        )
        self.traffic_table.setColumnWidth(4, 230)
        self.traffic_table.verticalHeader().setVisible(False)
        self.traffic_table.verticalHeader().setDefaultSectionSize(34)
        self.traffic_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.traffic_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.traffic_table.setSelectionMode(
            QTableWidget.SelectionMode.SingleSelection
        )
        self.traffic_table.setFocusPolicy(
            Qt.FocusPolicy.NoFocus
        )
        self.traffic_table.setStyleSheet(
            """
            QTableWidget::item:focus {
                outline: none;
                border: none;
            }
            """
        )
        self.traffic_table.setAlternatingRowColors(True)
        self.traffic_table.setShowGrid(False)
        self.traffic_table.setMinimumHeight(220)

        traffic_layout.addWidget(self.traffic_table)

        # CAN MESSAGE STATISTICS
        statistics_group = QGroupBox()
        statistics_layout = QVBoxLayout(statistics_group)
        self.add_section_header(statistics_layout, "CAN MESSAGE STATISTICS", "can_statistics")
        statistics_layout.setContentsMargins(12, 10, 12, 10)
        statistics_layout.setSpacing(6)

        self.statistics_table = QTableWidget(0, 11)
        self.statistics_table.setHorizontalHeaderLabels([
            "CAN ID", "FRAME TYPE", "FRAMES", "FPS",
            "AVG DELTA", "MIN DELTA", "MAX DELTA",
            "LAST SEEN", "STATUS", "JITTER", "PATTERN"
        ])
        self.statistics_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.statistics_table.verticalHeader().setVisible(False)
        self.statistics_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.statistics_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.statistics_table.setAlternatingRowColors(True)
        self.statistics_table.setShowGrid(False)
        self.statistics_table.setMinimumHeight(64)
        self.statistics_table.setMaximumHeight(240)
        self.statistics_table.setSortingEnabled(True)

        statistics_toolbar = QHBoxLayout()
        statistics_toolbar.addStretch()

        self.reset_statistics_button = QPushButton("Reset Statistics")
        self.reset_statistics_button.setProperty("canRole", "warning")
        self.reset_statistics_button.setMinimumHeight(30)
        self.reset_statistics_button.setToolTip(
            "Reset CAN message statistics without stopping reception."
        )

        statistics_toolbar.addWidget(self.reset_statistics_button)
        statistics_layout.addLayout(statistics_toolbar)
        statistics_layout.addWidget(self.statistics_table)
        self.analytics_layout.addWidget(statistics_group)

        # CAN ID WATCHLIST
        watchlist_group = QGroupBox()
        watchlist_layout = QVBoxLayout(watchlist_group)
        self.add_section_header(watchlist_layout, "CAN ID WATCHLIST", "can_watchlist")
        watchlist_layout.setContentsMargins(12, 10, 12, 10)
        watchlist_layout.setSpacing(6)

        watchlist_toolbar = QHBoxLayout()
        watchlist_toolbar.addStretch()

        self.add_watchlist_button = QPushButton("Add Selected")
        self.add_watchlist_button.setMinimumHeight(30)
        self.add_watchlist_button.setToolTip(
            "Adauga in Watchlist CAN ID-ul selectat din Statistics."
        )

        self.remove_watchlist_button = QPushButton("Remove Selected")
        self.add_watchlist_button.setProperty("canRole", "success")
        self.remove_watchlist_button.setProperty("canRole", "danger")
        self.remove_watchlist_button.setMinimumHeight(30)
        self.remove_watchlist_button.setToolTip(
            "Elimina intrarea selectata din Watchlist."
        )

        watchlist_toolbar.addWidget(self.add_watchlist_button)
        watchlist_toolbar.addWidget(self.remove_watchlist_button)
        watchlist_layout.addLayout(watchlist_toolbar)

        self.watchlist_table = QTableWidget(0, 7)
        self.watchlist_table.setHorizontalHeaderLabels([
            "CAN ID", "FRAME TYPE", "FPS", "JITTER",
            "STATUS", "PATTERN", "LAST SEEN"
        ])
        self.watchlist_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.watchlist_table.verticalHeader().setVisible(False)
        self.watchlist_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.watchlist_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.watchlist_table.setSelectionMode(
            QTableWidget.SelectionMode.SingleSelection
        )
        self.watchlist_table.setAlternatingRowColors(True)
        self.watchlist_table.setShowGrid(False)
        self.watchlist_table.setMinimumHeight(64)
        self.watchlist_table.setMaximumHeight(200)

        watchlist_layout.addWidget(self.watchlist_table)
        self.analytics_layout.addWidget(watchlist_group)

        # CAN ANOMALIES
        anomalies_group = QGroupBox()
        anomalies_layout = QVBoxLayout(anomalies_group)
        self.add_section_header(anomalies_layout, "CAN ANOMALIES", "can_anomalies")
        anomalies_layout.setContentsMargins(10, 8, 10, 8)
        anomalies_layout.setSpacing(5)

        anomaly_input_style = (
            'font-family: "Menlo", "Monospace"; '
            'font-size: 13px; font-weight: 600; '
            'padding: 4px 8px; '
            'min-height: 20px; '
            'border-radius: 6px;'
        )

        anomalies_toolbar = QHBoxLayout()
        anomalies_toolbar.setSpacing(8)

        self.recovery_stats_label = QLabel(
            "ACTIVE: 0 | RECOVERED: 0 | AVG: 0.000 s"
        )
        self.recovery_stats_label.setMinimumHeight(30)
        self.recovery_stats_label.setStyleSheet(
            'font-family: "Menlo", "Monospace"; '
            'font-size: 13px; font-weight: 600; '
            'padding: 4px 8px;'
        )
        anomalies_toolbar.addWidget(self.recovery_stats_label)
        anomalies_toolbar.addStretch()

        self.export_csv_button = QPushButton("Export CSV")
        self.export_json_button = QPushButton("Export JSON")
        self.clear_anomalies_button = QPushButton("Clear Alerts")
        self.export_csv_button.setProperty("canRole", "primary")
        self.export_json_button.setProperty("canRole", "primary")
        self.clear_anomalies_button.setProperty("canRole", "danger")

        for button in (
            self.export_csv_button,
            self.export_json_button,
            self.clear_anomalies_button,
        ):
            button.setMinimumHeight(30)
            anomalies_toolbar.addWidget(button)
        anomalies_layout.addLayout(anomalies_toolbar)

        # CAN ALERT RULES
        rules_layout = QHBoxLayout()
        rules_layout.setSpacing(10)

        self.alert_profile_combo = QComboBox()
        self.alert_profile_combo.addItems(["Normal", "Strict", "Custom"])
        self.alert_profile_combo.setToolTip("Alert threshold profile")
        self.alert_profile_combo.setStyleSheet(anomaly_input_style)

        def make_threshold_spin(minimum, maximum, decimals, step):
            spin = QDoubleSpinBox()
            spin.setRange(minimum, maximum)
            spin.setDecimals(decimals)
            spin.setSingleStep(step)
            spin.setMaximumWidth(110)
            spin.setMinimumHeight(34)
            spin.setStyleSheet(
                'font-family: "Menlo", "Monospace"; '
                'font-size: 13px; font-weight: 600; '
                'padding: 2px 8px;'
            )

            # Text centrat vertical, cu spatiu lateral
            spin.lineEdit().setAlignment(
                Qt.AlignmentFlag.AlignCenter
            )
            spin.lineEdit().setStyleSheet(
                'font-family: "Menlo", "Monospace"; '
                'font-size: 13px; font-weight: 600; '
                'padding: 0px 12px; '
                'border: none; background: transparent;'
            )
            return spin

        self.rate_threshold_spin = make_threshold_spin(0.05, 5.0, 2, 0.05)
        self.jitter_threshold_spin = make_threshold_spin(0.5, 20.0, 1, 0.5)
        self.missing_threshold_spin = make_threshold_spin(1.1, 20.0, 1, 0.1)
        self.escalation_threshold_spin = make_threshold_spin(0.5, 60.0, 1, 0.5)

        self.sound_alert_checkbox = QCheckBox("Sound")
        self.reset_alert_rules_button = QPushButton("Reset Defaults")
        self.reset_alert_rules_button.setMinimumHeight(28)

        for caption, widget in (
            ("PROFILE", self.alert_profile_combo),
            ("RATE", self.rate_threshold_spin),
            ("JITTER x", self.jitter_threshold_spin),
            ("MISSING x", self.missing_threshold_spin),
            ("ESCALATE s", self.escalation_threshold_spin),
        ):
            rules_layout.addWidget(QLabel(caption))
            rules_layout.addWidget(widget)

        rules_layout.addWidget(self.sound_alert_checkbox)
        rules_layout.addWidget(self.reset_alert_rules_button)
        anomalies_layout.addLayout(rules_layout)

        self.alert_status_label = QLabel("ALERT STATUS: NORMAL")
        self.alert_status_label.setMinimumHeight(25)
        self.alert_status_label.setStyleSheet(
            'font-family: "Menlo", "Monospace"; '
            'font-size: 13px; font-weight: 600; '
            'padding: 4px 8px;'
        )
        anomalies_layout.addWidget(self.alert_status_label)

        # ALERT HISTORY CONTROLS
        history_toolbar = QHBoxLayout()
        history_toolbar.setSpacing(8)

        self.anomaly_severity_filter = QComboBox()
        self.anomaly_severity_filter.addItems(
            ["All Severities", "CRITICAL", "WARNING"]
        )
        self.anomaly_severity_filter.setMinimumHeight(34)
        self.anomaly_severity_filter.setStyleSheet(anomaly_input_style)

        self.anomaly_status_filter = QComboBox()
        self.anomaly_status_filter.addItems(
            ["All Statuses", "ACTIVE", "RECOVERED", "INTERRUPTED"]
        )
        self.anomaly_status_filter.setMinimumHeight(34)
        self.anomaly_status_filter.setStyleSheet(anomaly_input_style)

        self.anomaly_can_id_filter = QLineEdit()
        self.anomaly_can_id_filter.setPlaceholderText("Filter CAN ID (HEX)")
        self.anomaly_can_id_filter.setMaximumWidth(230)
        self.anomaly_can_id_filter.setMinimumHeight(34)
        self.anomaly_can_id_filter.setStyleSheet(
            'font-family: "Menlo", "Monospace"; '
            'font-size: 13px; font-weight: 600; '
            'padding: 6px 8px; min-height: 24px; '
            'border-radius: 6px;'
        )

        self.acknowledge_anomaly_button = QPushButton("Acknowledge Selected")
        self.acknowledge_anomaly_button.setMinimumHeight(34)
        self.acknowledge_anomaly_button.setStyleSheet(anomaly_input_style)
        self.acknowledge_anomaly_button.setEnabled(False)

        history_toolbar.addWidget(QLabel("SEVERITY"))
        history_toolbar.addWidget(self.anomaly_severity_filter)
        history_toolbar.addWidget(QLabel("STATUS"))
        history_toolbar.addWidget(self.anomaly_status_filter)
        history_toolbar.addWidget(self.anomaly_can_id_filter)
        history_toolbar.addWidget(self.acknowledge_anomaly_button)
        anomalies_layout.addLayout(history_toolbar)

        self.anomaly_counters_label = QLabel(
            "NEW: 0 | ACTIVE: 0 | ACKNOWLEDGED: 0"
        )
        self.anomaly_counters_label.setMinimumHeight(27)
        self.anomaly_counters_label.setStyleSheet(
            'font-family: "Menlo", "Monospace"; '
            'font-size: 13px; font-weight: 600; padding: 7px 10px;'
        )
        anomalies_layout.addWidget(self.anomaly_counters_label)

        self._anomaly_row_ids = []
        self._last_anomaly_count = 0

        self.anomalies_table = QTableWidget(0, 8)
        self.anomalies_table.setHorizontalHeaderLabels([
            "CAN ID", "FRAME TYPE", "ANOMALY",
            "SEVERITY", "DETAILS", "FIRST DETECTED",
            "STATUS", "ACK"
        ])
        anomaly_header = self.anomalies_table.horizontalHeader()
        for column in (0, 1, 2, 3, 5, 6, 7):
            anomaly_header.setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )
        anomaly_header.setSectionResizeMode(
            4, QHeaderView.ResizeMode.Stretch
        )
        self.anomalies_table.verticalHeader().setVisible(False)
        self.anomalies_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.anomalies_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.anomalies_table.setSelectionMode(
            QTableWidget.SelectionMode.SingleSelection
        )
        self.anomalies_table.setAlternatingRowColors(True)
        self.anomalies_table.setShowGrid(False)
        self.anomalies_table.setWordWrap(True)
        self.anomalies_table.setTextElideMode(
            Qt.TextElideMode.ElideNone
        )
        self.anomalies_table.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.anomalies_table.setMinimumHeight(64)
        self.anomalies_table.setMaximumHeight(210)

        self._sync_alert_controls()
        anomalies_layout.addWidget(self.anomalies_table)
        self.diagnostics_layout.addWidget(anomalies_group)

        # CAN FRAME INSPECTOR
        inspector_group = QGroupBox()
        inspector_layout = QVBoxLayout(inspector_group)
        self.add_section_header(inspector_layout, "CAN FRAME INSPECTOR", "frame_inspector")
        inspector_layout.setContentsMargins(12, 10, 12, 10)
        inspector_layout.setSpacing(8)

        self.inspector_values = {}

        def add_inspector_row(fields):
            row_layout = QHBoxLayout()
            row_layout.setSpacing(18)

            for key, caption in fields:
                field_layout = QVBoxLayout()
                field_layout.setSpacing(3)

                caption_label = QLabel(caption)
                caption_label.setStyleSheet(
                    "font-size: 9px; font-weight: 700;"
                )

                value_label = QLabel("—")
                value_label.setMinimumHeight(24)
                value_label.setSizePolicy(
                    QSizePolicy.Policy.Expanding,
                    QSizePolicy.Policy.Fixed
                )
                value_label.setTextInteractionFlags(
                    Qt.TextInteractionFlag.TextSelectableByMouse
                )
                value_label.setStyleSheet(
                    'font-family: "Menlo", "Monospace"; '
                    'font-size: 13px; font-weight: 600;'
                )

                self.inspector_values[key] = value_label
                field_layout.addWidget(caption_label)
                field_layout.addWidget(value_label)
                row_layout.addLayout(field_layout, 1)

            inspector_layout.addLayout(row_layout)

        add_inspector_row([
            ("timestamp", "TIMESTAMP"),
            ("can_id_hex", "CAN ID (HEX)"),
            ("can_id_dec", "CAN ID (DEC)"),
        ])

        add_inspector_row([
            ("frame_type", "FRAME FORMAT"),
            ("dlc", "DLC"),
            ("flags", "FRAME FLAGS"),
        ])

        add_inspector_row([
            ("data", "CURRENT DATA"),
        ])

        add_inspector_row([
            ("previous_data", "PREVIOUS DATA"),
            ("changed_bytes", "CHANGED BYTES"),
        ])

        # DBC SUPPORT
        dbc_controls = QHBoxLayout()
        self.load_dbc_button = QPushButton("Load DBC")
        self.clear_dbc_button = QPushButton("Clear DBC")
        self.clear_dbc_button.setEnabled(False)
        self.dbc_status_label = QLabel("No DBC file loaded")
        self.dbc_status_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        dbc_controls.addWidget(self.load_dbc_button)
        dbc_controls.addWidget(self.clear_dbc_button)
        dbc_controls.addWidget(self.dbc_status_label, 1)

        self.dbc_signals_table = QTableWidget(0, 3)
        self.dbc_signals_table.setHorizontalHeaderLabels(
            ["SIGNAL", "VALUE", "UNIT"]
        )
        self.dbc_signals_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.dbc_signals_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.dbc_signals_table.verticalHeader().setVisible(False)
        self.dbc_signals_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.dbc_signals_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.dbc_signals_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        self.dbc_signals_table.setMinimumHeight(64)
        self.dbc_signals_table.setMaximumHeight(16777215)
        self.dbc_signals_table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.dbc_signals_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.dbc_signals_table.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred
        )
        self.dbc_signals_group = QGroupBox()
        dbc_signals_layout = QVBoxLayout(self.dbc_signals_group)
        self.add_section_header(dbc_signals_layout, "DBC SIGNALS", "dbc_signals")
        dbc_signals_layout.setContentsMargins(12, 10, 12, 10)
        dbc_signals_layout.setSpacing(6)
        dbc_signals_layout.addLayout(dbc_controls)

        dbc_signals_layout.addWidget(self.dbc_signals_table)

        self.dbc_signals_group.setMinimumHeight(0)
        self.dbc_signals_group.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Maximum
        )
        self.dbc_signals_group.setMaximumHeight(290)

        inspector_group.setMinimumHeight(0)
        inspector_group.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Maximum
        )

        # CAN_SEQUENCE_ANALYZER_V1
        sequence_group = QGroupBox()
        sequence_layout = QVBoxLayout(sequence_group)
        self.add_section_header(sequence_layout, "CAN MESSAGE SEQUENCE ANALYZER", "sequence_analyzer")
        sequence_layout.setContentsMargins(12, 10, 12, 10)
        sequence_layout.setSpacing(6)

        sequence_toolbar = QHBoxLayout()

        self.sequence_status_label = QLabel(
            "LEARNING: PROFILUL DE SECVENȚE SE CONSTRUIEȘTE"
        )
        self.sequence_status_label.setStyleSheet(
            "font-size: 11px; font-weight: 600; padding: 5px;"
        )

        self.sequence_learning_button = QPushButton("Stop Learning")
        self.sequence_learning_button.setMinimumHeight(30)
        self.sequence_learning_button.setToolTip(
            "Oprește învățarea și activează detectarea tranzițiilor noi."
        )

        self.sequence_reset_button = QPushButton("Reset Profile")
        self.sequence_reset_button.setMinimumHeight(30)
        self.sequence_reset_button.setToolTip(
            "Șterge profilul învățat și evenimentele acestui analizor."
        )

        self.sequence_export_button = QPushButton("Export Profile")
        self.sequence_export_button.setMinimumHeight(30)
        self.sequence_export_button.setToolTip(
            "Salvează profilul CAN în format JSON."
        )

        self.sequence_import_button = QPushButton("Import Profile")
        self.sequence_import_button.setMinimumHeight(30)
        self.sequence_import_button.setToolTip(
            "Încarcă un profil CAN salvat anterior."
        )

        sequence_toolbar.addWidget(self.sequence_status_label, 1)
        sequence_toolbar.addWidget(self.sequence_learning_button)
        sequence_toolbar.addWidget(self.sequence_reset_button)
        sequence_toolbar.addWidget(self.sequence_export_button)
        sequence_toolbar.addWidget(self.sequence_import_button)
        sequence_layout.addLayout(sequence_toolbar)

        self.sequence_table = QTableWidget(0, 4)
        self.sequence_table.setHorizontalHeaderLabels([
            "TIME", "PREVIOUS CAN ID", "CURRENT CAN ID", "STATUS / COUNT"
        ])
        self.sequence_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.sequence_table.verticalHeader().setVisible(False)
        self.sequence_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.sequence_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.sequence_table.setAlternatingRowColors(True)
        self.sequence_table.setShowGrid(False)
        self.sequence_table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignCenter
        )
        # CAN_SEQUENCE_TABLE_LAYOUT_V2
        self.sequence_table.setMinimumHeight(64)
        self.sequence_table.setMaximumHeight(240)
        self.sequence_table.verticalHeader().setDefaultSectionSize(28)
        self.sequence_table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.sequence_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        sequence_layout.addWidget(self.sequence_table)

        # CAN_MONITOR_COMPACT_TABLES_V1
        # Redimensioneaza tabelele adaptive in functie de continut.
        # Live Traffic este intentionat exclus.
        def _fit_compact_monitor_tables():
            from can_module.compact_tables import fit_compact_table

            table_limits = (
                (self.statistics_table, 240),
                (self.watchlist_table, 200),
                (self.anomalies_table, 210),
                (self.dbc_signals_table, 240),
                (self.sequence_table, 240),
            )

            for table, maximum in table_limits:
                fit_compact_table(table, max_height=maximum)

        self._compact_tables_timer = QTimer(self)
        self._compact_tables_timer.setInterval(300)
        self._compact_tables_timer.timeout.connect(
            _fit_compact_monitor_tables
        )
        _fit_compact_monitor_tables()
        self._compact_tables_timer.start()
        self.analytics_layout.addWidget(sequence_group)

        self.live_layout.addWidget(inspector_group)
        self.diagnostics_layout.addWidget(self.dbc_signals_group)
        self.intelligence_panel = CANIntelligencePanel(self)
        self.analytics_layout.addWidget(self.intelligence_panel)
        self.v2_panel = CANMonitorV2Panel(self)
        manager = getattr(self.receiver_callback, '__self__', None)
        self.v2_panel.set_manager(manager)

        # TEMPORARY: diagnose vertical layout changes

        def _analytics_layout_probe(index=-1):
            def report(stage):
                intelligence = self.intelligence_panel
                intelligence_tabs_info = " | ".join(
                    f"{i}:{intelligence.tabs.tabText(i)}"
                    f"(h={intelligence.tabs.widget(i).height()},"
                    f"hint={intelligence.tabs.widget(i).sizeHint().height()},"
                    f"min={intelligence.tabs.widget(i).minimumHeight()},"
                    f"max={intelligence.tabs.widget(i).maximumHeight()})"
                    for i in range(intelligence.tabs.count())
                )
                print(
                    f"[INTELLIGENCE PAGES {stage}] "
                    f"current={intelligence.tabs.currentIndex()} "
                    f"tabsHint={intelligence.tabs.sizeHint().height()} "
                    f"pages=[{intelligence_tabs_info}]",
                    flush=True
                )
                analytics = self.v2_panel
                table = intelligence.tabs.currentWidget()

                parent = self.parentWidget()
                scroll = None
                while parent is not None:
                    if isinstance(parent, QScrollArea):
                        scroll = parent
                        break
                    parent = parent.parentWidget()

                scroll_info = (
                    f"scroll={scroll.height()} "
                    f"scrollHint={scroll.sizeHint().height()} "
                    f"scrollViewport={scroll.viewport().height()} "
                    f"scrollContent={scroll.widget().height()}"
                    if scroll is not None else "scroll=NOT_FOUND"
                )

                area = self.analytics_scroll
                content = self.analytics_content
                items_info = " | ".join(
                    f"{i}:{widget.__class__.__name__}"
                    f"(h={widget.height()},hint={widget.sizeHint().height()})"
                    for i in range(self.analytics_layout.count())
                    for layout_item in [self.analytics_layout.itemAt(i)]
                    for widget in [layout_item.widget()]
                    if widget is not None
                )
                container_info = (
                    f"scroll={area.height()} "
                    f"viewport={area.viewport().height()} "
                    f"scrollValue={area.verticalScrollBar().value()} "
                    f"scrollMax={area.verticalScrollBar().maximum()} "
                    f"content={content.height()} "
                    f"contentHint={content.sizeHint().height()} "
                    f"layoutHint={self.analytics_layout.sizeHint().height()} "
                    f"layoutGeom={self.analytics_layout.geometry().height()} "
                    f"items=[{items_info}]"
                )
                print(
                    f"[ANALYTICS CONTAINER {stage}] {container_info}",
                    flush=True
                )
                children_info = " | ".join(
                    (
                        f"{i}:{traffic_layout.itemAt(i).widget().__class__.__name__}"
                        f"(h={traffic_layout.itemAt(i).widget().height()},"
                        f"hint={traffic_layout.itemAt(i).widget().sizeHint().height()},"
                        f"min={traffic_layout.itemAt(i).widget().minimumHeight()},"
                        f"max={traffic_layout.itemAt(i).widget().maximumHeight()})"
                    )
                    for i in range(traffic_layout.count())
                    if traffic_layout.itemAt(i).widget() is not None
                )

                print(
                    f"[TRAFFIC CHILDREN {stage}] {children_info}",
                    flush=True
                )

                print(
                    f"[PANEL HEIGHTS {stage}] "
                    f"intelligence={intelligence.height()} "
                    f"intelligenceHint={intelligence.sizeHint().height()} "
                    f"intelligenceTabs={intelligence.tabs.height()} "
                    f"table={table.height()} "
                    f"analytics={analytics.height()} "
                    f"analyticsHint={analytics.sizeHint().height()} "
                    f"analyticsTabs={analytics.tabs.height()} "
                    f"trafficGroup={traffic_group.height()} "
                    f"trafficGroupHint={traffic_group.sizeHint().height()} "
                    f"intelligenceMin={intelligence.minimumHeight()} "
                    f"intelligenceMax={intelligence.maximumHeight()} "
                    f"{scroll_info}",
                    flush=True
                )

            report("NOW")
            QTimer.singleShot(150, lambda: report("150MS"))

        self.v2_panel.tabs.currentChanged.connect(_analytics_layout_probe)
        QTimer.singleShot(500, _analytics_layout_probe)
        self.analytics_layout.addWidget(self.v2_panel)
        self.can_tools_panel = CANMonitorToolsPanel(self)
        self.advanced_tools_layout.addWidget(self.can_tools_panel)
        self.advanced_panel = CANAdvancedPanel(self)
        self.advanced_panel.playback_message.connect(self.add_message)
        self.advanced_tools_layout.addWidget(self.advanced_panel)
        self.live_layout.addWidget(traffic_group, 1)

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
        # CAN_SEQUENCE_ANALYZER_V1
        self.sequence_learning_button.clicked.connect(
            self._toggle_sequence_learning
        )
        self.sequence_reset_button.clicked.connect(
            self._reset_sequence_profile
        )
        self.sequence_export_button.clicked.connect(
            self._export_sequence_profile
        )
        self.sequence_import_button.clicked.connect(
            self._import_sequence_profile
        )

        # DBC SUPPORT
        self.load_dbc_button.clicked.connect(self.load_dbc_file)
        self.clear_dbc_button.clicked.connect(self.clear_dbc_file)

        self.add_filter_button.clicked.connect(self.add_filter)
        self.remove_filter_button.clicked.connect(self.remove_filter)
        self.clear_filters_button.clicked.connect(self.clear_filters)
        self.traffic_search.textChanged.connect(
            self.apply_traffic_search
        )

        self.filter_enabled.toggled.connect(
            self.set_software_filter_enabled
        )

        self.pause_button.clicked.connect(self.toggle_pause)
        self.clear_table_button.clicked.connect(self.clear_table)
        self.reset_statistics_button.clicked.connect(
            self.reset_can_statistics
        )
        self.add_watchlist_button.clicked.connect(
            self.add_selected_to_watchlist
        )
        self.remove_watchlist_button.clicked.connect(
            self.remove_selected_from_watchlist
        )
        self.clear_anomalies_button.clicked.connect(
            self.clear_can_anomalies
        )
        self.acknowledge_anomaly_button.clicked.connect(
            self.acknowledge_selected_anomaly
        )
        self.anomaly_severity_filter.currentTextChanged.connect(
            self.apply_anomaly_filters
        )
        self.anomaly_status_filter.currentTextChanged.connect(
            self.apply_anomaly_filters
        )
        self.anomaly_can_id_filter.textChanged.connect(
            self.apply_anomaly_filters
        )
        self.anomalies_table.itemSelectionChanged.connect(
            self._update_acknowledge_button
        )
        self.export_csv_button.clicked.connect(
            self.export_can_anomalies_csv
        )
        self.export_json_button.clicked.connect(
            self.export_can_anomalies_json
        )
        self.alert_profile_combo.currentTextChanged.connect(
            self._on_alert_profile_changed
        )
        for spin in (
            self.rate_threshold_spin,
            self.jitter_threshold_spin,
            self.missing_threshold_spin,
            self.escalation_threshold_spin,
        ):
            spin.valueChanged.connect(self._on_alert_setting_changed)

        self.sound_alert_checkbox.toggled.connect(
            self._on_alert_setting_changed
        )
        self.reset_alert_rules_button.clicked.connect(
            self.reset_can_alert_rules
        )

        self.stop_receiver_button.clicked.connect(
            self.toggle_receiver
        )

        self.traffic_table.itemSelectionChanged.connect(
            self.update_frame_inspector
        )
        self.traffic_table.cellClicked.connect(
            lambda row, column: self.update_frame_inspector()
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

    def apply_traffic_search(self, query=None):
        """Filtrează vizual cadrele deja afișate, fără a opri recepția."""
        if query is None:
            query = self.traffic_search.text()

        query = query.strip().casefold()

        for row in range(self.traffic_table.rowCount()):
            can_id_item = self.traffic_table.item(row, 1)
            data_item = self.traffic_table.item(row, 4)

            can_id = can_id_item.text() if can_id_item else ""
            data = data_item.text() if data_item else ""

            searchable = f"{can_id} 0x{can_id} {data}".casefold()
            self.traffic_table.setRowHidden(
                row,
                bool(query) and query not in searchable
            )

    # CAN_SEQUENCE_ANALYZER_V1


    # CAN_SEQUENCE_ANALYZER_V2
    def _sequence_transition_key(self, previous, current):
        return (
            f"{previous[0]}:{int(previous[1])}>"
            f"{current[0]}:{int(current[1])}"
        )

    def _sequence_pattern_key(self, pattern):
        return "|".join(
            f"{frame[0]}:{int(frame[1])}" for frame in pattern
        )

    def _sequence_timeout_seconds(self):
        """Timeout adaptat intervalelor observate în faza de învățare."""
        if not self._sequence_gap_samples:
            return 0.75

        average = median(self._sequence_gap_samples)
        return min(10.0, max(0.5, average * 3.0))

    def _update_sequence_status(self):
        transitions = len(self._sequence_transition_counts)
        patterns = len(self._sequence_pattern_counts)
        events = self.sequence_table.rowCount()

        if self._sequence_learning:
            state = "LEARNING"
            detail = "PROFIL ÎN CURS DE CONSTRUIRE"
        else:
            state = "MONITORING"
            detail = "profil fixat; detectare activă"

        self.sequence_status_label.setText(
            f"{state} | {detail} | "
            f"Frames: {self._sequence_frame_count} | "
            f"Transitions: {transitions} | "
            f"Patterns: {patterns} | Events: {events}"
        )

    def _format_sequence_can_id(self, key):
        can_id, is_extended = key
        if is_extended:
            return f"0x{can_id:08X} EXT"
        return f"0x{can_id:03X} STD"

    def _upsert_sequence_row(
        self, previous, current, status, count, event_key=None
    ):
        """Actualizează un rând existent sau adaugă unul nou."""

        table = self.sequence_table
        key = event_key or self._sequence_transition_key(
            previous, current
        )
        target_row = None

        for row in range(table.rowCount()):
            item = table.item(row, 0)
            if item and item.data(Qt.ItemDataRole.UserRole) == key:
                target_row = row
                break

        if target_row is None:
            if table.rowCount() >= 100:
                table.removeRow(0)

            target_row = table.rowCount()
            table.insertRow(target_row)

        values = [
            time.strftime("%H:%M:%S"),
            self._format_sequence_can_id(previous),
            self._format_sequence_can_id(current),
            f"{status} | {count}x",
        ]

        for column, value in enumerate(values):
            item = table.item(target_row, column)
            if item is None:
                item = QTableWidgetItem(value)
                table.setItem(target_row, column, item)
            else:
                item.setText(value)

            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        table.item(target_row, 0).setData(
            Qt.ItemDataRole.UserRole, key
        )
        table.scrollToBottom()

    def _record_sequence_anomaly(self, previous, current):
        transition = (previous, current)
        count = self._sequence_unseen_counts.get(transition, 0) + 1
        self._sequence_unseen_counts[transition] = count
        self._sequence_reported.add(transition)

        self._upsert_sequence_row(
            previous, current, "UNSEEN TRANSITION", count
        )

    def _record_sequence_order_anomaly(self, pattern):
        key = self._sequence_pattern_key(pattern)
        count = self._sequence_order_reported.get(key, 0) + 1
        self._sequence_order_reported[key] = count

        self._upsert_sequence_row(
            pattern[1],
            pattern[2],
            "UNUSUAL ORDER",
            count,
            event_key="ORDER:" + key,
        )

    def _record_incomplete_sequence(self, prefix):
        key = self._sequence_pattern_key(prefix)
        count = self._sequence_incomplete_counts.get(key, 0) + 1
        self._sequence_incomplete_counts[key] = count

        self._upsert_sequence_row(
            prefix[0],
            prefix[1],
            "INCOMPLETE SEQUENCE",
            count,
            event_key="INCOMPLETE:" + key,
        )

    def _check_sequence_timeouts(self):
        """Semnalează prefixele învățate care expiră fără continuare."""
        if self._sequence_learning:
            return

        now = time.monotonic()
        expired = []

        for prefix, pending in list(
            self._sequence_pending_incomplete.items()
        ):
            if now >= pending["deadline"]:
                expired.append(prefix)

        for prefix in expired:
            self._sequence_pending_incomplete.pop(prefix, None)
            self._record_incomplete_sequence(prefix)

        if expired:
            self._update_sequence_status()

    def _observe_can_sequence(self, message):
        """Învață și verifică tranziții și secvențe de trei ID-uri CAN."""

        current = (
            int(message.arbitration_id),
            bool(message.is_extended_id),
        )
        now = time.monotonic()

        self._sequence_frame_count += 1
        previous = self._sequence_previous
        previous_arrival = self._sequence_previous_arrival

        if (
            previous_arrival is not None
            and self._sequence_learning
        ):
            gap = now - previous_arrival
            if 0 < gap <= 30:
                self._sequence_gap_samples.append(gap)

        self._sequence_previous = current
        self._sequence_previous_arrival = now

        if self._sequence_learning:
            if previous is not None:
                transition = (previous, current)
                count = self._sequence_transition_counts.get(
                    transition, 0
                ) + 1
                self._sequence_transition_counts[transition] = count

                self._sequence_source_totals[previous] = (
                    self._sequence_source_totals.get(previous, 0) + 1
                )

                self._upsert_sequence_row(
                    previous, current, "LEARNED", count
                )

            self._sequence_recent.append(current)

            if len(self._sequence_recent) == 3:
                pattern = tuple(self._sequence_recent)
                self._sequence_pattern_counts[pattern] = (
                    self._sequence_pattern_counts.get(pattern, 0) + 1
                )

        else:
            # Verifică dacă un mesaj continuă o secvență aflată în așteptare.
            for prefix, pending in list(
                self._sequence_pending_incomplete.items()
            ):
                if current in pending["expected"]:
                    self._sequence_pending_incomplete.pop(
                        prefix, None
                    )

            if previous is not None:
                transition = (previous, current)
                source_samples = self._sequence_source_totals.get(
                    previous, 0
                )

                if transition in self._sequence_transition_counts:
                    count = self._sequence_transition_counts[transition] + 1
                    self._sequence_transition_counts[transition] = count

                    self._upsert_sequence_row(
                        previous, current, "KNOWN", count
                    )

                elif source_samples >= 10:
                    self._record_sequence_anomaly(previous, current)

            self._sequence_recent.append(current)

            if len(self._sequence_recent) == 3:
                pattern = tuple(self._sequence_recent)

                first_transition = (pattern[0], pattern[1])
                second_transition = (pattern[1], pattern[2])

                first_known = (
                    self._sequence_transition_counts.get(
                        first_transition, 0
                    ) >= 3
                )
                second_known = (
                    self._sequence_transition_counts.get(
                        second_transition, 0
                    ) >= 3
                )

                if (
                    pattern not in self._sequence_pattern_counts
                    and first_known
                    and second_known
                ):
                    self._record_sequence_order_anomaly(pattern)

            # Caută prefixe de două ID-uri care apar în profilul învățat.
            if len(self._sequence_recent) >= 2:
                prefix = tuple(list(self._sequence_recent)[-2:])
                expected = {
                    pattern[2]
                    for pattern, count
                    in self._sequence_pattern_counts.items()
                    if pattern[0:2] == prefix and count >= 2
                }

                if expected and prefix not in self._sequence_pending_incomplete:
                    self._sequence_pending_incomplete[prefix] = {
                        "expected": expected,
                        "deadline": now + self._sequence_timeout_seconds(),
                    }

        self._update_sequence_status()

    def _toggle_sequence_learning(self):
        self._sequence_learning = not self._sequence_learning
        self._sequence_previous = None
        self._sequence_previous_arrival = None
        self._sequence_recent.clear()
        self._sequence_pending_incomplete.clear()

        if self._sequence_learning:
            self.sequence_learning_button.setText("Stop Learning")
        else:
            self.sequence_learning_button.setText("Start Learning")

        self._update_sequence_status()

    def _reset_sequence_profile(self):
        self._sequence_learning = True
        self._sequence_previous = None
        self._sequence_previous_arrival = None
        self._sequence_transition_counts.clear()
        self._sequence_source_totals.clear()
        self._sequence_reported.clear()
        self._sequence_frame_count = 0
        self._sequence_pattern_counts.clear()
        self._sequence_recent.clear()
        self._sequence_gap_samples.clear()
        self._sequence_pending_incomplete.clear()
        self._sequence_unseen_counts.clear()
        self._sequence_order_reported.clear()
        self._sequence_incomplete_counts.clear()

        self.sequence_table.setRowCount(0)
        self.sequence_learning_button.setText("Stop Learning")
        self._update_sequence_status()

    def _export_sequence_profile(self):
        """Exportă profilul învățat într-un fișier JSON."""
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Export CAN Sequence Profile",
            str(self._sequence_profile_path),
            "JSON Files (*.json)",
        )

        if not filename:
            return

        try:
            payload = {
                "version": 1,
                "frame_count": self._sequence_frame_count,
                "transitions": [
                    {
                        "previous": [a[0], a[1]],
                        "current": [b[0], b[1]],
                        "count": count,
                    }
                    for (a, b), count
                    in self._sequence_transition_counts.items()
                ],
                "source_totals": [
                    {
                        "frame": [frame[0], frame[1]],
                        "count": count,
                    }
                    for frame, count
                    in self._sequence_source_totals.items()
                ],
                "patterns": [
                    {
                        "frames": [
                            [frame[0], frame[1]]
                            for frame in pattern
                        ],
                        "count": count,
                    }
                    for pattern, count
                    in self._sequence_pattern_counts.items()
                ],
                "gap_samples": list(self._sequence_gap_samples),
            }

            output = Path(filename)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                json.dumps(payload, indent=2),
                encoding="utf-8",
            )

            QMessageBox.information(
                self,
                "Profile Export",
                f"Profilul a fost salvat:\n{output}",
            )

        except Exception as exc:
            QMessageBox.warning(
                self,
                "Profile Export Error",
                f"Nu am putut salva profilul:\n{exc}",
            )

    def _import_sequence_profile(self):
        """Încarcă un profil JSON și reconstruiește structurile interne."""
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Import CAN Sequence Profile",
            str(self._sequence_profile_path),
            "JSON Files (*.json)",
        )

        if not filename:
            return

        try:
            payload = json.loads(
                Path(filename).read_text(encoding="utf-8")
            )

            if payload.get("version") != 1:
                raise ValueError("Versiune de profil necunoscută.")

            transitions = {}
            source_totals = {}
            patterns = {}

            for entry in payload.get("transitions", []):
                a = entry["previous"]
                b = entry["current"]
                previous = (int(a[0]), bool(a[1]))
                current = (int(b[0]), bool(b[1]))
                count = int(entry["count"])

                if count < 0:
                    raise ValueError("Număr de tranziții invalid.")

                transitions[(previous, current)] = count

            for entry in payload.get("source_totals", []):
                frame = entry["frame"]
                key = (int(frame[0]), bool(frame[1]))
                source_totals[key] = int(entry["count"])

            for entry in payload.get("patterns", []):
                frames = entry["frames"]

                if len(frames) != 3:
                    continue

                pattern = tuple(
                    (int(frame[0]), bool(frame[1]))
                    for frame in frames
                )
                patterns[pattern] = int(entry["count"])

            gaps = [
                float(value)
                for value in payload.get("gap_samples", [])
                if 0 < float(value) <= 30
            ]

            # Aplicăm profilul numai după validarea datelor.
            self._sequence_transition_counts = transitions
            self._sequence_source_totals = source_totals
            self._sequence_pattern_counts = patterns
            self._sequence_gap_samples = deque(
                gaps[-500:], maxlen=500
            )
            self._sequence_frame_count = max(
                0, int(payload.get("frame_count", 0))
            )

            self._sequence_previous = None
            self._sequence_previous_arrival = None
            self._sequence_recent.clear()
            self._sequence_pending_incomplete.clear()
            self._sequence_reported.clear()
            self._sequence_unseen_counts.clear()
            self._sequence_order_reported.clear()
            self._sequence_incomplete_counts.clear()

            self.sequence_table.setRowCount(0)

            for (previous, current), count in transitions.items():
                self._upsert_sequence_row(
                    previous, current, "IMPORTED", count
                )

            self._sequence_learning = False
            self.sequence_learning_button.setText("Start Learning")
            self._update_sequence_status()

            QMessageBox.information(
                self,
                "Profile Import",
                "Profilul CAN a fost încărcat cu succes.\n"
                f"Tranziții: {len(transitions)}\n"
                f"Secvențe: {len(patterns)}",
            )

        except Exception as exc:
            QMessageBox.warning(
                self,
                "Profile Import Error",
                f"Profilul nu a putut fi încărcat:\n{exc}",
            )

    # TRAFFIC

    def add_message(self, message):
        """Procesează și afișează un cadru CAN."""

        playback_active = bool(
            getattr(getattr(self, "advanced_panel", None), "playback_active", False)
        )
        is_live = not playback_active
        if is_live:
            self._observe_can_sequence(message)
        if playback_active:
            from PySide6.QtCore import QTimer
            timer = getattr(self, "_playback_ui_timer", None)
            if timer is None:
                timer = QTimer(self)
                timer.setSingleShot(True)
                timer.timeout.connect(self._flush_playback_ui)
                self._playback_ui_timer = timer
            self.traffic_table.setUpdatesEnabled(False)
            if not timer.isActive():
                timer.start(50)

        if is_live:
            self.received_count += 1
            if getattr(message, "is_error_frame", False):
                self.error_frame_count += 1
                self.error_frame_count_updated.emit(
                    self.error_frame_count
                )
            self._record_can_statistics(message)
        import time
        if not hasattr(self, "_playback_perf"):
            self._playback_perf = {
                "frames": 0, "advanced": 0.0,
                "intelligence": 0.0, "v2": 0.0, "tools": 0.0
            }

        perf = self._playback_perf

        if hasattr(self, 'advanced_panel'):
            t0 = time.perf_counter()
            self.advanced_panel.observe_message(
                message, self.dbc_database, record=is_live
            )
            if playback_active:
                perf["advanced"] += time.perf_counter() - t0

        if hasattr(self, 'intelligence_panel'):
            t0 = time.perf_counter()
            self.intelligence_panel.observe_message(
                message, self.dbc_database, live=is_live
            )
            if playback_active:
                perf["intelligence"] += time.perf_counter() - t0

        if hasattr(self, 'v2_panel'):
            t0 = time.perf_counter()
            self.v2_panel.observe_message(message, live=is_live)
            if playback_active:
                perf["v2"] += time.perf_counter() - t0

        if hasattr(self, 'can_tools_panel'):
            t0 = time.perf_counter()
            self.can_tools_panel.observe_message(message, live=is_live)
            if playback_active:
                perf["tools"] += time.perf_counter() - t0

        if playback_active:
            perf["frames"] += 1
            if perf["frames"] % 500 == 0:
                print(
                    "[PLAYBACK PERF] "
                    f"{perf['frames']} cadre | "
                    f"Advanced={perf['advanced']*1000:.1f} ms | "
                    f"Intelligence={perf['intelligence']*1000:.1f} ms | "
                    f"V2={perf['v2']*1000:.1f} ms | "
                    f"Tools={perf['tools']*1000:.1f} ms",
                    flush=True
                )
                for key in ("advanced", "intelligence", "v2", "tools"):
                    perf[key] = 0.0

        # Estimare brută a dimensiunii cadrului CAN.
        # Nu include calculul exact al bit stuffing-ului.
        if is_live:
            frame_overhead_bits = (
                67 if message.is_extended_id else 47
            )
            self.bus_load_rx_bits += (
                frame_overhead_bits + message.dlc * 8
            )

        # Intervalul dintre cadrele consecutive ale aceluiasi CAN ID.
        delta_key = (message.arbitration_id, message.is_extended_id)
        timestamp_key = ("live" if is_live else "playback", *delta_key)
        current_timestamp = float(message.timestamp)
        previous_timestamp = self._last_can_timestamp.get(timestamp_key)

        delta_text = "—"
        if previous_timestamp is not None:
            delta_ms = (current_timestamp - previous_timestamp) * 1000
            if delta_ms >= 0:
                delta_text = f"{delta_ms:.1f} ms"

        self._last_can_timestamp[timestamp_key] = current_timestamp

        if self.is_paused:
            self.paused_count += 1
            if not playback_active or self.advanced_panel.total_count % 25 == 0:
                self.update_traffic_status()
            return False

        if not self.should_display_message(message):
            if not playback_active or self.advanced_panel.total_count % 25 == 0:
                self.update_traffic_status()
            return False

        self.dashboard_message.emit(message)

        scrollbar = self.traffic_table.verticalScrollBar()
        was_at_bottom = (
            scrollbar.value() >= scrollbar.maximum() - 2
        )

        current_rows = self.traffic_table.rowCount()

        if playback_active:
            # Eliminăm rândurile vechi în loturi, nu unul câte unul.
            if current_rows >= self.MAX_TABLE_ROWS + 100:
                self.traffic_table.model().removeRows(0, 100)
        elif current_rows >= self.MAX_TABLE_ROWS:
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
            delta_text,
        ]

        data_key = (message.arbitration_id, message.is_extended_id)
        if is_live:
            previous_data_map = self._previous_can_data
        else:
            if not hasattr(self, "_playback_previous_can_data"):
                self._playback_previous_can_data = {}
            previous_data_map = self._playback_previous_can_data
        previous_data = previous_data_map.get(data_key)
        current_data = bytes(message.data)
        previous_data_map[data_key] = current_data

        changed_bytes = set()

        if previous_data is not None:
            changed_bytes = {
                index
                for index in range(
                    max(len(previous_data), len(current_data))
                )
                if (
                    index >= len(previous_data)
                    or index >= len(current_data)
                    or previous_data[index] != current_data[index]
                )
            }

        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            if column == 4:
                item.setData(
                    Qt.ItemDataRole.UserRole,
                    sorted(changed_bytes)
                )
                item.setData(
                    Qt.ItemDataRole.UserRole + 1,
                    previous_data
                )
                if changed_bytes:
                    item.setToolTip(
                        "Changed byte positions: "
                        + ", ".join(
                            str(i) for i in sorted(changed_bytes)
                        )
                    )

            if column == 0:
                flags = []
                if getattr(message, "is_remote_frame", False):
                    flags.append("RTR")
                if getattr(message, "is_error_frame", False):
                    flags.append("ERROR")
                if getattr(message, "is_fd", False):
                    flags.append("CAN FD")
                if getattr(message, "bitrate_switch", False):
                    flags.append("BRS")
                if getattr(message, "error_state_indicator", False):
                    flags.append("ESI")
                item.setToolTip(" | ".join(flags) if flags else "Normal")

            self.traffic_table.setItem(row, column, item)

        self.displayed_count += 1
        if not playback_active or self.displayed_count % 25 == 0:
            self.update_traffic_status()

        # Filtrăm doar cadrul nou; căutarea completă rămâne
        # disponibilă când utilizatorul modifică Search.
        query = self.traffic_search.text().strip().casefold()
        searchable = (
            f"{can_id} 0x{can_id} {values[4]}"
        ).casefold()
        self.traffic_table.setRowHidden(
            row,
            bool(query) and query not in searchable
        )

        # Inspectorul se actualizează numai dacă există selecție.
        if self.traffic_table.currentRow() >= 0 and (
            not playback_active or self.displayed_count % 25 == 0
        ):
            self.update_frame_inspector()

        # Nu întrerupem navigarea manuală prin trafic.
        if was_at_bottom and not playback_active:
            self.traffic_table.scrollToBottom()

    # DBC SUPPORT

    def _flush_playback_ui(self):
        """Reîmprospătează interfața periodic în timpul playback-ului."""
        timer = getattr(self, "_playback_ui_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()

        self.traffic_table.setUpdatesEnabled(True)
        self.traffic_table.viewport().update()
        self.update_traffic_status()

        if self.traffic_table.currentRow() >= 0:
            self.update_frame_inspector()


    def load_dbc_file(self):
        """Încarcă un fișier DBC pentru decodarea cadrelor CAN."""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select DBC file",
            "",
            "DBC files (*.dbc);;All files (*)"
        )
        if not file_path:
            return

        try:
            import cantools
            database = cantools.database.load_file(file_path, strict=False)
            print("\\n========== DBC MESSAGE LIST ==========")
            for msg in database.messages:
                frame_type = (
                    "Extended" if msg.is_extended_frame else "Standard"
                )
                print(
                    f"ID=0x{msg.frame_id:X} | "
                    f"DEC={msg.frame_id} | "
                    f"TYPE={frame_type} | "
                    f"DLC={msg.length} | "
                    f"NAME={msg.name} | "
                    f"SIGNALS={len(msg.signals)}"
                )
            print("========== END DBC LIST ==========\\n")
        except ImportError:
            QMessageBox.critical(
                self,
                "DBC dependency missing",
                "Biblioteca cantools nu este instalată. Rulează:\n"
                ".venv/bin/python -m pip install cantools"
            )
            return
        except Exception as exc:
            QMessageBox.critical(
                self, "DBC loading error",
                f"Fișierul DBC nu a putut fi încărcat:\n{exc}"
            )
            return

        self.dbc_database = database
        self.dbc_file_path = file_path
        if hasattr(self, 'can_tools_panel'):
            self.can_tools_panel.set_database(database)
        if hasattr(self, 'advanced_panel'):
            self.advanced_panel.set_database(database)
        self.dbc_status_label.setText(
            f"{Path(file_path).name} ({len(database.messages)} messages)"
        )
        self.clear_dbc_button.setEnabled(True)
        self.dbc_signals_group.show()
        self._update_dbc_signals()

    def clear_dbc_file(self):
        """Elimină baza DBC încărcată."""
        self.dbc_database = None
        self.dbc_file_path = None
        if hasattr(self, 'can_tools_panel'):
            self.can_tools_panel.set_database(None)
        if hasattr(self, 'advanced_panel'):
            self.advanced_panel.set_database(None)
        self.dbc_status_label.setText("No DBC file loaded")
        self.clear_dbc_button.setEnabled(False)
        self._clear_dbc_signals()
        self.dbc_signals_group.show()

    def _clear_dbc_signals(self):
        """Golește tabelul de semnale decodificate."""
        if hasattr(self, "dbc_signals_table"):
            self.dbc_signals_table.clearSpans()
            self.dbc_signals_table.setRowCount(0)
            self.dbc_signals_table.setMinimumHeight(64)
            self.dbc_signals_table.setMaximumHeight(16777215)

    def _update_dbc_signals(self):
        """Decodează cadrul CAN selectat folosind baza DBC încărcată."""
        self._clear_dbc_signals()

        if self.dbc_database is None:
            return

        row = self.traffic_table.currentRow()
        if row < 0:
            return

        can_id_item = self.traffic_table.item(row, 1)
        frame_type_item = self.traffic_table.item(row, 2)
        data_item = self.traffic_table.item(row, 4)

        if not all((can_id_item, frame_type_item, data_item)):
            return

        try:
            frame_id = int(can_id_item.text().strip(), 16)
            payload = bytes.fromhex(data_item.text().strip())
        except (ValueError, TypeError):
            return

        is_extended = (
            frame_type_item.text().strip().casefold() == "extended"
        )

        messages_with_id = [
            message for message in self.dbc_database.messages
            if message.frame_id == frame_id
        ]

        exact_matches = [
            message for message in messages_with_id
            if message.is_extended_frame == is_extended
        ]

        if len(exact_matches) == 1:
            matching_message = exact_matches[0]
        elif len(exact_matches) > 1:
            matching_message = None
        elif len(messages_with_id) == 1:
            matching_message = messages_with_id[0]
        else:
            matching_message = None

        def show_diagnostic(message):
            self.dbc_signals_table.setRowCount(1)
            self.dbc_signals_table.setSpan(0, 0, 1, 3)
            self.dbc_signals_table.setItem(
                0, 0, QTableWidgetItem(message)
            )
            self.dbc_signals_table.setRowHeight(0, 28)
            self._fit_dbc_signals_table()

        if matching_message is None:
            if messages_with_id:
                show_diagnostic(
                    f"Ambiguous DBC ID: 0x{frame_id:X} - "
                    "multiple definitions found"
                )
            else:
                show_diagnostic(
                    f"ID CAN 0x{frame_id:X} nu este definit în DBC-ul încărcat"
                )
            return

        try:
            decoded = matching_message.decode(
                payload,
                decode_choices=True,
                scaling=True
            )
        except Exception as exc:
            show_diagnostic(f"Decode error: {exc}")
            return

        signal_definitions = {
            signal.name: signal
            for signal in matching_message.signals
        }

        for signal_name, value in decoded.items():
            signal = signal_definitions.get(signal_name)
            unit = signal.unit or "" if signal is not None else ""

            table_row = self.dbc_signals_table.rowCount()
            self.dbc_signals_table.insertRow(table_row)

            self.dbc_signals_table.setItem(
                table_row, 0, QTableWidgetItem(str(signal_name).replace("_", " "))
            )
            self.dbc_signals_table.setItem(
                table_row, 1, QTableWidgetItem(str(value))
            )
            self.dbc_signals_table.setItem(
                table_row, 2, QTableWidgetItem(str(unit))
            )

        self._fit_dbc_signals_table()

    def _fit_dbc_signals_table(self):
        table = self.dbc_signals_table
        table.resizeRowsToContents()
        table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        table.setMinimumHeight(64)
        table.setMaximumHeight(240)
        table.updateGeometry()

    def reset_frame_inspector(self):
        """Reseteaza valorile afisate in CAN Frame Inspector."""

        for label in self.inspector_values.values():
            label.setText("—")

        self._clear_dbc_signals()

    def update_frame_inspector(self):
        row = self.traffic_table.currentRow()

        if row < 0:
            self.reset_frame_inspector()
            return

        timestamp_item = self.traffic_table.item(row, 0)
        can_id_item = self.traffic_table.item(row, 1)
        frame_item = self.traffic_table.item(row, 2)
        dlc_item = self.traffic_table.item(row, 3)
        data_item = self.traffic_table.item(row, 4)

        if not all((
            timestamp_item,
            can_id_item,
            frame_item,
            dlc_item,
            data_item
        )):
            self.reset_frame_inspector()
            return

        can_id_hex = can_id_item.text().strip()

        try:
            can_id_dec = str(int(can_id_hex, 16))
        except ValueError:
            can_id_dec = "—"

        try:
            current_data = bytes.fromhex(data_item.text())
        except ValueError:
            current_data = b""

        previous_data = data_item.data(
            Qt.ItemDataRole.UserRole + 1
        )

        changed_positions = data_item.data(
            Qt.ItemDataRole.UserRole
        ) or []

        if previous_data is None:
            previous_text = "No previous frame"
            changed_text = "—"
        else:
            previous_text = (
                previous_data.hex(" ").upper() or "Empty"
            )

            changes = []

            for index in changed_positions:
                old_value = (
                    f"{previous_data[index]:02X}"
                    if index < len(previous_data)
                    else "—"
                )

                new_value = (
                    f"{current_data[index]:02X}"
                    if index < len(current_data)
                    else "—"
                )

                changes.append(
                    f"B{index}: {old_value} → {new_value}"
                )

            changed_text = (
                " | ".join(changes)
                if changes
                else "No changes"
            )

        values = {
            "timestamp": timestamp_item.text(),
            "can_id_hex": f"0x{can_id_hex}",
            "can_id_dec": can_id_dec,
            "frame_type": frame_item.text(),
            "dlc": dlc_item.text(),
            "flags": timestamp_item.toolTip() or "Normal",
            "data": data_item.text() or "—",
            "previous_data": previous_text,
            "changed_bytes": changed_text,
        }

        for key, value in values.items():
            if key in self.inspector_values:
                self.inspector_values[key].setText(value)

        # DBC SUPPORT
        self._update_dbc_signals()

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
        self.reset_frame_inspector()
        self.displayed_count = 0
        self.update_traffic_status()

    # CAN MESSAGE STATISTICS

    def reset_can_statistics(self):
        """Reseteaza statisticile CAN fara sa opreasca receptia."""

        self._can_statistics.clear()
        self.statistics_table.setRowCount(0)
        self.refresh_can_watchlist()

    def _statistics_row_for_key(self, key):
        """Gaseste randul unui CAN ID indiferent de ordinea sortarii."""

        for row in range(self.statistics_table.rowCount()):
            item = self.statistics_table.item(row, 0)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == key:
                return row

        return None

    def _record_can_statistics(self, message):
        """Inregistreaza statisticile pentru un CAN ID si format."""

        now = time.monotonic()
        key = (message.arbitration_id, message.is_extended_id)
        stats = self._can_statistics.get(key)

        if stats is None:
            sorting_enabled = self.statistics_table.isSortingEnabled()
            self.statistics_table.setSortingEnabled(False)

            row = self.statistics_table.rowCount()
            self.statistics_table.insertRow(row)

            stats = {
                "count": 0,
                "first_seen": now,
                "last_seen": None,
                "timestamps": deque(),
                "recent_deltas": deque(maxlen=20),
                "baseline_deltas": deque(maxlen=50),
                "jitter_samples": deque(maxlen=5),
                "last_fps": 0.0,
                "delta_count": 0,
                "delta_sum": 0.0,
                "delta_min": None,
                "delta_max": None,
            }
            self._can_statistics[key] = stats

            can_id_item = CANStatisticsItem(
                f"{message.arbitration_id:08X}"
            )
            can_id_item.setData(Qt.ItemDataRole.UserRole, key)
            can_id_item.setData(
                CANStatisticsItem.SORT_ROLE,
                message.arbitration_id
            )

            self.statistics_table.setItem(row, 0, can_id_item)
            self.statistics_table.setItem(
                row, 1,
                QTableWidgetItem(
                    "Extended" if message.is_extended_id else "Standard"
                )
            )

            self.statistics_table.setSortingEnabled(sorting_enabled)

        # Inchide evenimentul de disparitie la revenirea mesajului.
        missing_id = stats.get("_missing_anomaly_id")

        if missing_id is not None:
            self._finish_can_anomaly(missing_id)
            stats["_missing_anomaly_id"] = None

        previous = stats["last_seen"]

        stats["count"] += 1
        stats["timestamps"].append(now)
        stats["last_seen"] = now

        if previous is not None:
            delta = now - previous
            stats["recent_deltas"].append(delta)
            stats["delta_count"] += 1
            stats["delta_sum"] += delta

            if stats["delta_min"] is None or delta < stats["delta_min"]:
                stats["delta_min"] = delta

            if stats["delta_max"] is None or delta > stats["delta_max"]:
                stats["delta_max"] = delta

            baseline = list(stats["baseline_deltas"])
            stats["jitter_samples"].append(delta)

            # Invata comportamentul normal din primele 10 intervale.
            if len(baseline) < 10:
                stats["baseline_deltas"].append(delta)
            else:
                normal_interval = median(baseline)

                if normal_interval > 0:
                    deviation = abs(delta - normal_interval) / normal_interval

                    rate_threshold = float(
                        self._alert_settings["rate_deviation"]
                    )
                    if deviation > rate_threshold:
                        severity = (
                            "CRITICAL"
                            if deviation > rate_threshold * 2
                            else "WARNING"
                        )
                        self._set_can_anomaly(
                            key,
                            "RATE ANOMALY",
                            severity,
                            f"Interval {delta * 1000:.1f} ms; "
                            f"normal {normal_interval * 1000:.1f} ms."
                        )
                    else:
                        stats["baseline_deltas"].append(delta)

                # Compara jitter-ul recent cu variatia normala invatata.
                if len(stats["jitter_samples"]) == 5:
                    baseline = list(stats["baseline_deltas"])

                    if len(baseline) >= 10:
                        normal_jitter = pstdev(baseline)
                        current_jitter = pstdev(stats["jitter_samples"])
                        normal_interval = median(baseline)

                        threshold = max(
                            normal_jitter * float(
                                self._alert_settings["jitter_multiplier"]
                            ),
                            normal_interval * 0.10,
                            0.001
                        )

                        if current_jitter > threshold:
                            self._set_can_anomaly(
                                key,
                                "JITTER ANOMALY",
                                "WARNING",
                                f"Jitter recent {current_jitter * 1000:.2f} ms; "
                                f"prag {threshold * 1000:.2f} ms."
                            )

    def refresh_can_statistics(self):
        """Actualizeaza FPS, jitter si periodicitatea mesajelor CAN."""

        now = time.monotonic()
        window_start = now - self.STATISTICS_WINDOW_SECONDS

        sorting_enabled = self.statistics_table.isSortingEnabled()
        self.statistics_table.setSortingEnabled(False)

        # Construim o singura data indexul CAN ID -> rand.
        row_by_key = {}
        for table_row in range(self.statistics_table.rowCount()):
            id_item = self.statistics_table.item(table_row, 0)
            if id_item is not None:
                key = id_item.data(Qt.ItemDataRole.UserRole)
                if key is not None:
                    row_by_key[key] = table_row

        for key, stats in self._can_statistics.items():
            row = row_by_key.get(key)
            if row is None:
                continue

            timestamps = stats["timestamps"]

            while timestamps and timestamps[0] < window_start:
                timestamps.popleft()

            current_fps = len(timestamps)
            last_seen = stats["last_seen"]

            if stats["delta_count"]:
                average_seconds = (
                    stats["delta_sum"] / stats["delta_count"]
                )
                average = average_seconds * 1000
                minimum = stats["delta_min"] * 1000
                maximum = stats["delta_max"] * 1000
            else:
                average_seconds = None
                average = minimum = maximum = None

            elapsed_ms = (now - last_seen) * 1000

            # Pentru mesajele lente, timeout-ul se adapteaza
            # la intervalul mediu observat.
            timeout_ms = self.STATISTICS_TIMEOUT_MS

            if average_seconds is not None:
                timeout_ms = max(
                    timeout_ms,
                    average_seconds * 3000
                )

            inactive = elapsed_ms >= timeout_ms
            status = "TIMEOUT" if inactive else "ACTIVE"

            if status == "ACTIVE" and current_fps > 0:
                stats["last_fps"] = float(current_fps)

            fps = (
                float(current_fps)
                if status == "ACTIVE" and current_fps > 0
                else stats["last_fps"]
            )

            recent = list(stats["recent_deltas"])

            if len(recent) >= 3:
                jitter_ms = pstdev(recent) * 1000
            else:
                jitter_ms = None

            if inactive:
                pattern = "INACTIVE"
            elif jitter_ms is None or average is None:
                pattern = "LEARNING"
            elif jitter_ms <= max(2.0, average * 0.10):
                pattern = "PERIODIC"
            else:
                pattern = "IRREGULAR"

            stats["_watchlist_values"] = {
                "fps": fps,
                "jitter": jitter_ms,
                "status": status,
                "pattern": pattern,
                "elapsed_ms": elapsed_ms,
            }

            values = [
                (str(stats["count"]), stats["count"]),
                (f"{fps:.1f}", fps),
                (f"{average:.1f} ms" if average is not None else "—", average),
                (f"{minimum:.1f} ms" if minimum is not None else "—", minimum),
                (f"{maximum:.1f} ms" if maximum is not None else "—", maximum),
                (f"{elapsed_ms:.0f} ms", elapsed_ms),
                (status, None),
                (
                    f"{jitter_ms:.2f} ms"
                    if jitter_ms is not None else "—",
                    jitter_ms
                ),
                (pattern, None),
            ]

            for column, (value, sort_value) in enumerate(values, start=2):
                item = CANStatisticsItem(value)
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignCenter
                    | Qt.AlignmentFlag.AlignVCenter
                )

                if sort_value is not None:
                    item.setData(
                        CANStatisticsItem.SORT_ROLE,
                        sort_value
                    )

                # Color coding pentru STATUS si PATTERN
                pattern_colors = {
                    "PERIODIC": ("#36B37E", "#102D22"),
                    "IRREGULAR": ("#E5A33D", "#382817"),
                    "INACTIVE": ("#E05D5D", "#351D20"),
                    "LEARNING": ("#9299A5", "#292D34"),
                }

                status_colors = {
                    "ACTIVE": ("#36B37E", "#102D22"),
                    "TIMEOUT": ("#E05D5D", "#351D20"),
                }

                if column == 8:
                    foreground, background = status_colors.get(
                        status, ("#9299A5", "#292D34")
                    )
                    item.setForeground(QColor(foreground))
                    item.setBackground(QColor(background))
                    item.setToolTip(
                        "ACTIVE: cadrul a fost receptionat recent. "
                        "TIMEOUT: nu au mai fost receptionate cadre "
                        "in intervalul permis."
                    )

                elif column == 10:
                    foreground, background = pattern_colors.get(
                        pattern, ("#9299A5", "#292D34")
                    )
                    item.setForeground(QColor(foreground))
                    item.setBackground(QColor(background))

                    descriptions = {
                        "PERIODIC": "Mesaj cu intervale de transmitere stabile.",
                        "IRREGULAR": "Mesaj cu variatii semnificative ale intervalelor.",
                        "INACTIVE": "Mesajul nu a mai fost receptionat.",
                        "LEARNING": "Date insuficiente pentru clasificare.",
                    }
                    item.setToolTip(descriptions.get(pattern, ""))

                self.statistics_table.setItem(row, column, item)

        self.statistics_table.setSortingEnabled(sorting_enabled)
        self.refresh_can_watchlist()
        self.check_missing_can_messages()
        self.refresh_can_anomalies()

    def add_selected_to_watchlist(self):
        """Adauga ID-ul selectat din CAN Message Statistics."""

        row = self.statistics_table.currentRow()
        if row < 0:
            return

        item = self.statistics_table.item(row, 0)
        if item is None:
            return

        key = item.data(Qt.ItemDataRole.UserRole)
        if key is None or key in self._can_watchlist:
            return

        self._can_watchlist.append(key)
        self.refresh_can_watchlist()

    def remove_selected_from_watchlist(self):
        """Elimina intrarea selectata din Watchlist."""

        row = self.watchlist_table.currentRow()
        if row < 0:
            return

        item = self.watchlist_table.item(row, 0)
        if item is None:
            return

        key = item.data(Qt.ItemDataRole.UserRole)
        if key in self._can_watchlist:
            self._can_watchlist.remove(key)

        self.refresh_can_watchlist()

    def refresh_can_watchlist(self):
        """Actualizeaza Watchlist-ul reutilizand celulele existente."""

        status_colors = {
            "ACTIVE": ("#36B37E", "#102D22"),
            "TIMEOUT": ("#E05D5D", "#351D20"),
            "WAITING": ("#9299A5", "#292D34"),
        }

        pattern_colors = {
            "PERIODIC": ("#36B37E", "#102D22"),
            "IRREGULAR": ("#E5A33D", "#382817"),
            "INACTIVE": ("#E05D5D", "#351D20"),
            "LEARNING": ("#9299A5", "#292D34"),
        }

        table = self.watchlist_table
        sorting_enabled = table.isSortingEnabled()
        table.setSortingEnabled(False)

        if table.rowCount() != len(self._can_watchlist):
            table.setRowCount(len(self._can_watchlist))

        for row, key in enumerate(self._can_watchlist):
            arbitration_id, is_extended = key
            stats = self._can_statistics.get(key)

            frame_type = "Extended" if is_extended else "Standard"

            if stats is None or "_watchlist_values" not in stats:
                values = [
                    f"{arbitration_id:08X}",
                    frame_type,
                    "—",
                    "—",
                    "WAITING",
                    "LEARNING",
                    "—",
                ]
            else:
                current = stats["_watchlist_values"]
                jitter = current["jitter"]

                values = [
                    f"{arbitration_id:08X}",
                    frame_type,
                    f'{current["fps"]:.1f}',
                    f"{jitter:.2f} ms" if jitter is not None else "—",
                    current["status"],
                    current["pattern"],
                    f'{current["elapsed_ms"]:.0f} ms',
                ]

            for column, value in enumerate(values):
                item = table.item(row, column)

                if item is None:
                    item = QTableWidgetItem()
                    table.setItem(row, column, item)

                if item.text() != value:
                    item.setText(value)

                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, key)

                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignCenter
                    | Qt.AlignmentFlag.AlignVCenter
                )

                if column == 4:
                    foreground, background = status_colors.get(
                        value, ("#9299A5", "#292D34")
                    )
                    item.setForeground(QColor(foreground))
                    item.setBackground(QColor(background))

                elif column == 5:
                    foreground, background = pattern_colors.get(
                        value, ("#9299A5", "#292D34")
                    )
                    item.setForeground(QColor(foreground))
                    item.setBackground(QColor(background))

        table.setSortingEnabled(sorting_enabled)

    def _load_can_alert_settings(self):
        """Incarca profilul si pragurile configurabile."""

        if not self._anomaly_persistence_enabled:
            return

        try:
            if self._alert_settings_path.is_file():
                saved = json.loads(
                    self._alert_settings_path.read_text(encoding="utf-8")
                )
                if isinstance(saved, dict):
                    self._alert_settings.update(saved)
        except (OSError, ValueError, TypeError) as error:
            print(f"CAN alert settings load failed: {error}")

        self._can_escalation_seconds = float(
            self._alert_settings["escalation_seconds"]
        )

    def _save_can_alert_settings(self):
        """Salveaza setarile alertelor separat de istoricul CAN."""

        if not self._anomaly_persistence_enabled:
            return

        self._alert_settings_path.parent.mkdir(
            parents=True, exist_ok=True
        )
        temporary = self._alert_settings_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(self._alert_settings, indent=2),
            encoding="utf-8",
        )
        temporary.replace(self._alert_settings_path)

    def _sync_alert_controls(self):
        """Sincronizeaza controalele grafice cu setarile incarcate."""

        settings = self._alert_settings
        controls = (
            (self.rate_threshold_spin, "rate_deviation"),
            (self.jitter_threshold_spin, "jitter_multiplier"),
            (self.missing_threshold_spin, "missing_multiplier"),
            (self.escalation_threshold_spin, "escalation_seconds"),
        )

        for widget, key in controls:
            widget.blockSignals(True)
            widget.setValue(float(settings[key]))
            widget.blockSignals(False)

        self.alert_profile_combo.blockSignals(True)
        self.alert_profile_combo.setCurrentText(settings["profile"])
        self.alert_profile_combo.blockSignals(False)

        self.sound_alert_checkbox.blockSignals(True)
        self.sound_alert_checkbox.setChecked(
            bool(settings["sound_enabled"])
        )
        self.sound_alert_checkbox.blockSignals(False)

    def _on_alert_profile_changed(self, profile):
        """Aplica valorile presetate sau pastreaza valorile Custom."""

        presets = {
            "Normal": {
                "rate_deviation": 0.50,
                "jitter_multiplier": 3.0,
                "missing_multiplier": 2.5,
                "escalation_seconds": 3.0,
            },
            "Strict": {
                "rate_deviation": 0.25,
                "jitter_multiplier": 2.0,
                "missing_multiplier": 2.0,
                "escalation_seconds": 2.0,
            },
        }

        self._alert_settings["profile"] = profile

        if profile in presets:
            self._alert_settings.update(presets[profile])
            self._sync_alert_controls()

        self._can_escalation_seconds = float(
            self._alert_settings["escalation_seconds"]
        )
        self._save_can_alert_settings()

    def _on_alert_setting_changed(self, *_):
        """Orice modificare manuala activeaza profilul Custom."""

        self._alert_settings.update({
            "profile": "Custom",
            "rate_deviation": self.rate_threshold_spin.value(),
            "jitter_multiplier": self.jitter_threshold_spin.value(),
            "missing_multiplier": self.missing_threshold_spin.value(),
            "escalation_seconds": self.escalation_threshold_spin.value(),
            "sound_enabled": self.sound_alert_checkbox.isChecked(),
        })

        self.alert_profile_combo.blockSignals(True)
        self.alert_profile_combo.setCurrentText("Custom")
        self.alert_profile_combo.blockSignals(False)

        self._can_escalation_seconds = float(
            self._alert_settings["escalation_seconds"]
        )
        self._save_can_alert_settings()

    def reset_can_alert_rules(self):
        """Revine la profilul Normal si valorile implicite."""

        self._alert_settings = {
            "profile": "Normal",
            "rate_deviation": 0.50,
            "jitter_multiplier": 3.0,
            "missing_multiplier": 2.5,
            "escalation_seconds": 3.0,
            "sound_enabled": False,
        }
        self._can_escalation_seconds = 3.0
        self._sync_alert_controls()
        self._save_can_alert_settings()

    def _notify_critical_anomaly(self, anomaly):
        """Afiseaza temporar notificari WARNING/CRITICAL."""

        severity = anomaly.get("severity", "WARNING")
        arbitration_id, _ = anomaly["key"]

        if severity == "CRITICAL":
            color = "#FF7777"
            background = "#351D20"
        else:
            color = "#E5A33D"
            background = "#382817"

        self.alert_status_label.setText(
            f"{severity} ALERT | CAN ID {arbitration_id:08X} | "
            f"{anomaly['type']}"
        )
        self.alert_status_label.setStyleSheet(
            f'font-family: "Menlo", "Monospace"; '
            f"font-size: 12px; font-weight: 800; padding: 7px 10px; "
            f"color: {color}; background-color: {background}; "
            "border-radius: 4px;"
        )

        if not hasattr(self, "_alert_notification_timer"):
            self._alert_notification_timer = QTimer(self)
            self._alert_notification_timer.setSingleShot(True)
            self._alert_notification_timer.timeout.connect(
                self._reset_alert_status
            )

        self._alert_notification_timer.start(6000)

        if self._alert_settings.get("sound_enabled", False):
            QApplication.beep()

    def _reset_alert_status(self):
        """Revine la starea normala dupa notificare."""

        self.alert_status_label.setText("ALERT STATUS: NORMAL")
        self.alert_status_label.setStyleSheet(
            'font-family: "Menlo", "Monospace"; '
            "font-size: 13px; font-weight: 600; padding: 7px 10px;"
        )

    def _save_can_anomaly_history(self):
        """Salveaza istoricul si statisticile in format JSON."""

        if not self._anomaly_persistence_enabled:
            return

        self._anomaly_history_path.parent.mkdir(
            parents=True, exist_ok=True
        )

        events = []
        for anomaly in self._can_anomalies.values():
            item = dict(anomaly)
            item["key"] = list(item["key"])
            events.append(item)

        payload = {
            "version": 2,
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "events": events,
            "recovery_statistics": dict(self._can_recovery_stats),
        }

        temporary = self._anomaly_history_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        temporary.replace(self._anomaly_history_path)

    def _load_can_anomaly_history(self):
        """Restaureaza istoricul; evenimentele active devin INTERRUPTED."""

        if not self._anomaly_persistence_enabled:
            return

        path = self._anomaly_history_path
        if not path.is_file():
            return

        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            events = payload.get("events", [])
            now = time.monotonic()

            self._can_anomalies.clear()
            self._can_anomaly_active.clear()

            total_recovered = 0
            total_duration = 0.0
            last_duration = None

            for item in events:
                key = tuple(item["key"])
                original_type = item.get(
                    "original_type", item["type"]
                )

                item["key"] = key
                item["original_type"] = original_type

                # Valorile monotonic nu sunt valide dupa repornire.
                item["detected_monotonic"] = now
                item["last_seen_monotonic"] = now

                if item.get("status") == "ACTIVE":
                    item["status"] = "INTERRUPTED"
                    item["type"] = original_type + " (INTERRUPTED)"

                anomaly_id = (
                    key,
                    original_type,
                    len(self._can_anomalies),
                )
                self._can_anomalies[anomaly_id] = item

                if item.get("status") == "RECOVERED":
                    duration = float(item.get("duration") or 0.0)
                    total_recovered += 1
                    total_duration += duration
                    last_duration = duration

            saved_stats = payload.get("recovery_statistics")

            if isinstance(saved_stats, dict):
                self._can_recovery_stats = {
                    "total": max(0, int(saved_stats.get(
                        "total", total_recovered
                    ))),
                    "total_duration": max(0.0, float(saved_stats.get(
                        "total_duration", total_duration
                    ))),
                    "last_duration": saved_stats.get(
                        "last_duration", last_duration
                    ),
                }
            else:
                # Compatibilitate cu istoricul salvat in versiunea 1.
                self._can_recovery_stats = {
                    "total": total_recovered,
                    "total_duration": total_duration,
                    "last_duration": last_duration,
                }

            self._trim_can_anomaly_history()

            # Persistam si conversia evenimentelor ACTIVE intrerupte.
            self._save_can_anomaly_history()

        except (OSError, ValueError, TypeError, KeyError) as error:
            print(f"CAN anomaly history load failed: {error}")

    def export_can_anomalies_json(self):
        """Exporta istoricul complet in JSON."""

        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Export CAN Anomaly History",
            "can_anomaly_history.json",
            "JSON Files (*.json)",
        )
        if not filename:
            return

        events = []
        for anomaly in self._can_anomalies.values():
            item = dict(anomaly)
            item["key"] = list(item["key"])
            events.append(item)

        payload = {
            "events": events,
            "recovery_statistics": self.get_can_recovery_statistics(),
        }

        try:
            Path(filename).write_text(
                json.dumps(payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            QMessageBox.information(
                self, "Export Complete", "JSON export completed."
            )
        except OSError as error:
            QMessageBox.warning(self, "Export Failed", str(error))

    def export_can_anomalies_csv(self):
        """Exporta istoricul complet in CSV."""

        filename, _ = QFileDialog.getSaveFileName(
            self,
            "Export CAN Anomaly History",
            "can_anomaly_history.csv",
            "CSV Files (*.csv)",
        )
        if not filename:
            return

        fields = [
            "can_id", "frame_type", "type", "original_type",
            "severity", "status", "details", "detected",
            "recovered_at", "duration",
            "acknowledged", "acknowledged_at",
        ]

        try:
            with open(filename, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.DictWriter(file, fieldnames=fields)
                writer.writeheader()

                for anomaly in self._can_anomalies.values():
                    arbitration_id, extended = anomaly["key"]
                    writer.writerow({
                        "can_id": f"{arbitration_id:08X}",
                        "frame_type": (
                            "Extended" if extended else "Standard"
                        ),
                        **{
                            field: anomaly.get(field, "")
                            for field in fields[2:]
                        },
                    })

            QMessageBox.information(
                self, "Export Complete", "CSV export completed."
            )
        except OSError as error:
            QMessageBox.warning(self, "Export Failed", str(error))

    def _set_can_anomaly(self, key, anomaly_type, severity, details):
        """Creeaza sau actualizeaza un eveniment activ fara duplicate."""

        now = time.monotonic()
        identity = (key, anomaly_type)
        anomaly_id = self._can_anomaly_active.get(identity)

        severity_rank = {"WARNING": 1, "CRITICAL": 2}

        if anomaly_id is not None:
            existing = self._can_anomalies.get(anomaly_id)

            if existing is not None:
                existing["details"] = details
                existing["last_seen_monotonic"] = now

                current = existing["severity"]
                requested = severity
                severity_changed = False

                if severity_rank.get(requested, 0) > severity_rank.get(current, 0):
                    existing["severity"] = requested
                    severity_changed = True
                    if requested == "CRITICAL":
                        self._notify_critical_anomaly(existing)

                duration = now - existing["detected_monotonic"]

                if (
                    existing["severity"] == "WARNING"
                    and duration >= self._can_escalation_seconds
                ):
                    existing["severity"] = "CRITICAL"
                    severity_changed = True
                    self._notify_critical_anomaly(existing)

                # Persistăm doar schimbările importante.
                # Detaliile și last_seen rămân actualizate în memorie.
                if severity_changed:
                    self._save_can_anomaly_history()

                return anomaly_id

        # Eveniment nou: pastram separat fiecare aparitie.
        anomaly_id = (key, anomaly_type, now)

        self._can_anomalies[anomaly_id] = {
            "key": key,
            "type": anomaly_type,
            "original_type": anomaly_type,
            "severity": severity,
            "details": details,
            "detected": time.strftime("%H:%M:%S"),
            "detected_monotonic": now,
            "last_seen_monotonic": now,
            "duration": None,
            "status": "ACTIVE",
            "acknowledged": False,
            "acknowledged_at": None,
        }

        self._can_anomaly_active[identity] = anomaly_id

        self._notify_critical_anomaly(
            self._can_anomalies[anomaly_id]
        )

        self._trim_can_anomaly_history()
        self._save_can_anomaly_history()
        return anomaly_id

    def _trim_can_anomaly_history(self):
        """Limiteaza istoricul fara sa elimine evenimente active."""

        while len(self._can_anomalies) > self._can_anomaly_history_limit:
            removable = next(
                (
                    anomaly_id
                    for anomaly_id, anomaly in self._can_anomalies.items()
                    if anomaly.get("status") == "RECOVERED"
                ),
                None
            )

            if removable is None:
                break

            self._can_anomalies.pop(removable, None)

    def _finish_can_anomaly(self, anomaly_id):
        """Inchide un eveniment si inregistreaza durata recuperarii."""

        anomaly = self._can_anomalies.get(anomaly_id)

        if anomaly is None or anomaly.get("status") == "RECOVERED":
            return False

        now = time.monotonic()
        duration = max(0.0, now - anomaly["detected_monotonic"])

        original_type = anomaly.get(
            "original_type", anomaly["type"]
        )

        anomaly["status"] = "RECOVERED"
        anomaly["duration"] = duration
        anomaly["recovered_at"] = time.strftime("%H:%M:%S")

        if original_type == "MISSING MESSAGE":
            anomaly["type"] = "MESSAGE RECOVERED"
        else:
            anomaly["type"] = original_type + " RECOVERED"

        anomaly["details"] += (
            f" | Recovered at {anomaly['recovered_at']}; "
            f"duration: {duration:.3f} seconds."
        )

        identity = (anomaly["key"], original_type)

        if self._can_anomaly_active.get(identity) == anomaly_id:
            self._can_anomaly_active.pop(identity, None)

        self._can_recovery_stats["total"] += 1
        self._can_recovery_stats["total_duration"] += duration
        self._can_recovery_stats["last_duration"] = duration

        self._save_can_anomaly_history()
        return True

    def get_can_recovery_statistics(self):
        """Returneaza statisticile cumulative ale recuperarilor."""

        stats = self._can_recovery_stats
        total = stats["total"]

        return {
            "total_recovered": total,
            "total_duration_seconds": stats["total_duration"],
            "average_duration_seconds": (
                stats["total_duration"] / total if total else 0.0
            ),
            "last_duration_seconds": stats["last_duration"],
            "active_anomalies": len(self._can_anomaly_active),
            "history_events": len(self._can_anomalies),
        }

    def _expire_stale_can_anomalies(self, now):
        """Recupereaza automat anomaliile RATE/JITTER care au disparut."""

        for anomaly_id in list(self._can_anomaly_active.values()):
            anomaly = self._can_anomalies.get(anomaly_id)

            if anomaly is None:
                continue

            anomaly_type = anomaly["original_type"]

            if anomaly_type not in ("RATE ANOMALY", "JITTER ANOMALY"):
                continue

            stats = self._can_statistics.get(anomaly["key"])

            # Nu inchide automat evenimentele daca nu exista
            # suficiente date pentru evaluarea recuperarii.
            if stats is None:
                continue

            baseline = list(stats.get("baseline_deltas", []))

            if len(baseline) < 10:
                continue

            normal_interval = median(baseline)

            if normal_interval <= 0:
                continue

            grace_period = max(2.0, normal_interval * 3.0)

            if now - anomaly["last_seen_monotonic"] > grace_period:
                self._finish_can_anomaly(anomaly_id)

    def check_missing_can_messages(self):
        """Detecteaza mesajele periodice care nu mai sunt receptionate."""

        now = time.monotonic()

        for key, stats in self._can_statistics.items():
            baseline = list(stats.get("baseline_deltas", []))

            if len(baseline) < 10 or stats["last_seen"] is None:
                continue

            expected_interval = median(baseline)

            if expected_interval <= 0:
                continue

            elapsed = now - stats["last_seen"]

            if elapsed > expected_interval * float(
                self._alert_settings["missing_multiplier"]
            ):
                if stats.get("_missing_anomaly_id") is None:
                    anomaly_id = self._set_can_anomaly(
                        key,
                        "MISSING MESSAGE",
                        "CRITICAL",
                        f"Lipsa de {elapsed * 1000:.0f} ms; "
                        f"interval asteptat "
                        f"{expected_interval * 1000:.1f} ms."
                    )

                    stats["_missing_anomaly_id"] = anomaly_id

    def refresh_can_anomalies(self):
        """Actualizeaza istoricul, filtrele, contoarele si escaladarea."""

        now = time.monotonic()
        self._expire_stale_can_anomalies(now)

        for anomaly_id in list(self._can_anomaly_active.values()):
            anomaly = self._can_anomalies.get(anomaly_id)
            if anomaly is None:
                continue

            duration = now - anomaly["detected_monotonic"]
            if (
                anomaly["severity"] == "WARNING"
                and duration >= self._can_escalation_seconds
            ):
                anomaly["severity"] = "CRITICAL"
                self._notify_critical_anomaly(anomaly)
                self._save_can_anomaly_history()

        recovery = self.get_can_recovery_statistics()
        self.recovery_stats_label.setText(
            f"ACTIVE: {recovery['active_anomalies']} | "
            f"RECOVERED: {recovery['total_recovered']} | "
            f"AVG: {recovery['average_duration_seconds']:.3f} s"
        )

        # Evita reconstruirea tabelului daca datele afisate nu s-au schimbat.
        table_signature = tuple(
            (
                anomaly_id,
                anomaly["key"],
                anomaly.get("type"),
                anomaly.get("severity"),
                anomaly.get("details"),
                anomaly.get("detected"),
                anomaly.get("status", "UNKNOWN"),
                anomaly.get("acknowledged", False),
            )
            for anomaly_id, anomaly in self._can_anomalies.items()
        )

        if table_signature == getattr(
            self, "_last_anomaly_table_signature", None
        ):
            self._update_anomaly_counters()
            return

        # Pastreaza alerta selectata in timpul actualizarii tabelului.
        selected_anomaly_id = None
        selected_row = self.anomalies_table.currentRow()
        if 0 <= selected_row < len(self._anomaly_row_ids):
            selected_anomaly_id = self._anomaly_row_ids[selected_row]

        self.anomalies_table.setRowCount(len(self._can_anomalies))
        self._anomaly_row_ids = []

        for row, (anomaly_id, anomaly) in enumerate(
            self._can_anomalies.items()
        ):
            # Compatibilitate cu evenimentele din fisiere JSON mai vechi.
            anomaly.setdefault("acknowledged", False)
            anomaly.setdefault("acknowledged_at", None)
            self._anomaly_row_ids.append(anomaly_id)

            arbitration_id, is_extended = anomaly["key"]
            values = [
                f"{arbitration_id:08X}",
                "Extended" if is_extended else "Standard",
                anomaly["type"],
                anomaly["severity"],
                anomaly["details"],
                anomaly["detected"],
                anomaly.get("status", "UNKNOWN"),
                (
                    "YES" if anomaly.get("acknowledged", False)
                    else "NO"
                ),
            ]

            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))

                if column == 4:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignLeft
                        | Qt.AlignmentFlag.AlignVCenter
                    )
                else:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignCenter
                        | Qt.AlignmentFlag.AlignVCenter
                    )

                if column == 3:
                    if anomaly["severity"] == "CRITICAL":
                        item.setForeground(QColor("#E05D5D"))
                        item.setBackground(QColor("#351D20"))
                    else:
                        item.setForeground(QColor("#E5A33D"))
                        item.setBackground(QColor("#382817"))

                if column == 6 and anomaly.get("status") == "ACTIVE":
                    item.setForeground(QColor("#65C99A"))

                if column == 7 and anomaly.get("acknowledged", False):
                    item.setForeground(QColor("#65C99A"))

                self.anomalies_table.setItem(row, column, item)

        self.anomalies_table.resizeRowsToContents()
        # Restaureaza selectia dupa reconstruirea randurilor.
        if selected_anomaly_id in self._anomaly_row_ids:
            restored_row = self._anomaly_row_ids.index(
                selected_anomaly_id
            )
            self.anomalies_table.selectRow(restored_row)

        self._update_anomaly_counters()
        self.apply_anomaly_filters()
        self._last_anomaly_table_signature = table_signature

        current_count = len(self._can_anomalies)
        if current_count > self._last_anomaly_count:
            self.anomalies_table.scrollToBottom()
        self._last_anomaly_count = current_count

    def _update_anomaly_counters(self):
        """Actualizeaza contoarele alertelor noi, active si confirmate."""

        events = list(self._can_anomalies.values())
        new_count = sum(
            1 for event in events
            if event.get("status") == "ACTIVE"
            and not event.get("acknowledged", False)
        )
        active_count = sum(
            1 for event in events
            if event.get("status") == "ACTIVE"
        )
        acknowledged_count = sum(
            1 for event in events
            if event.get("acknowledged", False)
        )

        self.anomaly_counters_label.setText(
            f"NEW: {new_count} | ACTIVE: {active_count} | "
            f"ACKNOWLEDGED: {acknowledged_count}"
        )

    def apply_anomaly_filters(self, *_):
        """Filtreaza vizual istoricul fara sa elimine evenimente."""

        if not hasattr(self, "_anomaly_row_ids"):
            return

        severity_filter = self.anomaly_severity_filter.currentText()
        status_filter = self.anomaly_status_filter.currentText()
        can_filter = self.anomaly_can_id_filter.text().strip().upper()
        can_filter = can_filter.removeprefix("0X").replace(" ", "")

        for row, anomaly_id in enumerate(self._anomaly_row_ids):
            anomaly = self._can_anomalies.get(anomaly_id)
            if anomaly is None:
                self.anomalies_table.setRowHidden(row, True)
                continue

            can_id = f"{anomaly['key'][0]:08X}"
            matches = (
                (severity_filter == "All Severities"
                 or anomaly.get("severity") == severity_filter)
                and
                (status_filter == "All Statuses"
                 or anomaly.get("status") == status_filter)
                and
                (not can_filter or can_filter in can_id)
            )
            self.anomalies_table.setRowHidden(row, not matches)

        self._update_acknowledge_button()

    def _update_acknowledge_button(self):
        """Activeaza confirmarea doar pentru un eveniment neconfirmat."""

        row = self.anomalies_table.currentRow()
        enabled = False

        if 0 <= row < len(self._anomaly_row_ids):
            anomaly = self._can_anomalies.get(
                self._anomaly_row_ids[row]
            )
            enabled = bool(
                anomaly and not anomaly.get("acknowledged", False)
            )

        self.acknowledge_anomaly_button.setEnabled(enabled)

    def acknowledge_selected_anomaly(self):
        """Marcheaza alerta selectata ca fiind confirmata."""

        row = self.anomalies_table.currentRow()
        if not (0 <= row < len(self._anomaly_row_ids)):
            return

        anomaly_id = self._anomaly_row_ids[row]
        anomaly = self._can_anomalies.get(anomaly_id)

        if anomaly is None or anomaly.get("acknowledged", False):
            return

        anomaly["acknowledged"] = True
        anomaly["acknowledged_at"] = time.strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        self._save_can_anomaly_history()
        self.refresh_can_anomalies()

        # Pastreaza selectia dupa actualizarea tabelului.
        if row < self.anomalies_table.rowCount():
            self.anomalies_table.selectRow(row)

    def clear_can_anomalies(self):
        """Sterge istoricul si reseteaza referintele evenimentelor active."""

        self._can_anomalies.clear()
        self._can_anomaly_active.clear()
        self._can_recovery_stats = {
            "total": 0,
            "total_duration": 0.0,
            "last_duration": None,
        }

        for stats in self._can_statistics.values():
            stats["_missing_anomaly_id"] = None

        self.anomalies_table.setRowCount(0)
        self._anomaly_row_ids = []
        self._last_anomaly_count = 0
        self.anomaly_counters_label.setText(
            "NEW: 0 | ACTIVE: 0 | ACKNOWLEDGED: 0"
        )
        self.acknowledge_anomaly_button.setEnabled(False)
        self.recovery_stats_label.setText(
            "ACTIVE: 0 | RECOVERED: 0 | AVG: 0.000 s"
        )
        self._save_can_anomaly_history()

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
        if hasattr(self, 'advanced_panel'):
            self.advanced_panel.report_receiver_error(str(error))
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
        else:
            self.monitor_status.setText("RECEIVING LIVE")

        self._apply_monitor_status_theme()

    def _apply_monitor_status_theme(self):
        status = self.monitor_status.text()
        if status == "MONITOR READY":
            role = "info"
        elif status == "MONITOR PAUSED":
            role = "warning"
        else:
            role = "success"

        self.monitor_status.setProperty("canStatus", role)
        self.monitor_status.style().unpolish(self.monitor_status)
        self.monitor_status.style().polish(self.monitor_status)
        self.monitor_status.update()

    def apply_theme(self, colors):
        if hasattr(self, "can_tools_panel"):
            self.can_tools_panel.apply_theme(colors)

        # Recolorează toate SVG-urile butoanelor warning
        # la fiecare schimbare de temă.
        background = QColor(
            colors.get("background", "#101827")
        )
        icon_color = (
            "#FFFFFF"
            if background.lightnessF() >= 0.5
            else "#000000"
        )

        for button in self.findChildren(QPushButton):
            if button.property("canRole") != "warning":
                continue

            icon_name = button.property("canIconName")
            if icon_name:
                set_role_svg_icon(
                    button,
                    icon_name,
                    color=icon_color
                )

        self._apply_monitor_status_theme()

    def _apply_uniform_heading_fonts(self):
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QGroupBox, QLabel, QPushButton

        heading_font = QFont("Arial", 14)
        heading_font.setWeight(QFont.Weight.Bold)

        group_css = (
            'QGroupBox { font-family: Arial; font-size: 14px; font-weight: 700; }'
            ' QGroupBox::title { font-family: Arial; font-size: 14px; font-weight: 700; }'
        )
        text_css = 'font-family: Arial; font-size: 14px; font-weight: 700;'

        for box in self.findChildren(QGroupBox):
            box.setFont(heading_font)
            old = box.styleSheet().strip()
            box.setStyleSheet((old + "\n" if old else "") + group_css)

        heading_names = (
            "ANALYTICS", "INTELLIGENCE", "ADVANCED",
            "DBC QUALITY VALIDATOR", "CAN TEST SCENARIO MANAGER",
            "CAN TEST CAMPAIGN MANAGER", "CAN BUS HEALTH SCORE",
            "ANALIZĂ TEMPORALĂ CAN", "MESAJЕ DEFINITE ÎN DBC",
            "MONITORIZARE CICLU MESAJE DBC", "DASHBOARD SEMNALE DBC",
        )

        for label in self.findChildren(QLabel):
            value = label.text().strip().upper()
            if any(name in value for name in heading_names):
                label.setFont(heading_font)
                old = label.styleSheet().strip()
                label.setStyleSheet((old + "\n" if old else "") + text_css)

        for button in self.findChildren(QPushButton):
            if "CAN ADVANCED" in button.text().upper():
                button.setFont(heading_font)
                old = button.styleSheet().strip()
                button.setStyleSheet((old + "\n" if old else "") + text_css)

