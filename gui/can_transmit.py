from datetime import datetime
from xml.etree import ElementTree as ET
import csv
import json
from pathlib import Path
from gui.brand_dialogs import QMessageBox

from PySide6.QtCore import Qt, QSize, Signal, QTimer, QEvent, QRectF, QByteArray
from PySide6.QtGui import QPixmap, QPainter, QIcon, QPalette, QColor
from PySide6.QtSvg import QSvgRenderer
from can_module.role_icons import set_role_svg_icon
from can_module.section_icons import render_section_svg, SvgIconLabel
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
    QFileDialog,
    QTabWidget,
    QSpinBox,
    QScrollArea,
    QProgressBar,
    QSizePolicy,
)


class _TransmissionSvgIcon(QWidget):
    """Desenează pictograma SVG direct, fără conversie în pixeli."""
    def __init__(self, path, size=20, parent=None):
        super().__init__(parent)
        self.renderer = QSvgRenderer(str(path))
        self.setFixedSize(size, size)

    def paintEvent(self, event):
        if self.renderer.isValid():
            painter = QPainter(self)
            self.renderer.render(painter, QRectF(self.rect()))
            painter.end()


class CANTransmit(QWidget):
    """Interfață pentru transmiterea cadrelor CAN."""

    frame_transmitted = Signal(object)
    error_reported = Signal(str)

    MAX_HISTORY_ROWS = 500

    def __init__(self, can_manager=None, parent=None):
        super().__init__(parent)

        self.can_manager = can_manager
        self.tx_count = 0
        self.tx_errors = 0
        self.tx_validation_errors = 0
        self.tx_started_at = datetime.now()
        self.sequence_rows = []
        self.sequence_index = 0
        self.repeat_remaining = 0
        self._repeat_paused = False
        self._sequence_paused = False
        self._repeat_remaining_ms = 0
        self._sequence_remaining_ms = 0
        self._repeat_resume_pending = False

        self.repeat_timer = QTimer(self)
        self.repeat_timer.timeout.connect(self._repeat_tick)
        self.sequence_timer = QTimer(self)
        self.sequence_timer.timeout.connect(self._sequence_tick)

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
        renderer.render(painter, QRectF(pixmap.rect()))
        painter.end()

        return QIcon(pixmap)

    def add_section_header(self, layout, title, icon_name):
        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(1.5)

        header.setFixedHeight(30)

        header.setContentsMargins(0, 0, 0, 0)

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
            "border-bottom: 1px solid rgba(148,163,184,55);"
        )
        layout.insertWidget(0, header)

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

        # CAN_TRANSMIT_TABS_V1
        self.transmit_tabs = QTabWidget()
        self.manual_tab = QWidget()
        self.automatic_tab = QWidget()
        self.history_tab = QWidget()
        self.statistics_tab = QWidget()

        def create_scroll_page(page):
            outer = QVBoxLayout(page)
            outer.setContentsMargins(0, 0, 0, 0)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            content = QWidget()
            layout = QVBoxLayout(content)
            layout.setContentsMargins(8, 8, 8, 8)
            layout.setSpacing(12)
            scroll.setWidget(content)
            outer.addWidget(scroll)
            return layout

        self.manual_layout = create_scroll_page(self.manual_tab)
        self.automatic_layout = QVBoxLayout(self.automatic_tab)
        self.automatic_layout.setContentsMargins(0, 0, 0, 0)
        self.automatic_layout.setSpacing(4)
        self.history_layout = create_scroll_page(self.history_tab)
        self.statistics_layout = create_scroll_page(self.statistics_tab)

        self.transmit_tabs.addTab(
            self.manual_tab, self.load_svg_icon("transmit"),
            "MANUAL TRANSMIT"
        )
        self.transmit_tabs.addTab(
            self.automatic_tab, self.load_svg_icon("monitor"),
            "AUTOMATIC TX"
        )
        self.transmit_tabs.addTab(
            self.history_tab, self.load_svg_icon("logs"),
            "TX HISTORY"
        )
        self.transmit_tabs.addTab(
            self.statistics_tab, self.load_svg_icon("dashboard"),
            "TX STATISTICS"
        )
        main_layout.addWidget(self.transmit_tabs, 1)



        # AUTOMATIC TRANSMISSION - separate modes
        self.automatic_modes = QTabWidget()
        self.repeat_mode = QWidget()
        self.sequence_mode = QWidget()

        repeat_mode_outer = QVBoxLayout(self.repeat_mode)
        repeat_mode_outer.setContentsMargins(0, 0, 0, 0)
        repeat_mode_outer.setSpacing(0)
        repeat_scroll = QScrollArea()
        repeat_scroll.setWidgetResizable(True)
        repeat_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        repeat_content = QWidget()
        repeat_content.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Maximum
        )
        repeat_mode_layout = QVBoxLayout(repeat_content)
        repeat_mode_layout.setContentsMargins(0, 0, 0, 0)
        repeat_mode_layout.setSpacing(2)
        repeat_mode_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        repeat_scroll.setWidget(repeat_content)
        repeat_mode_outer.addWidget(repeat_scroll)
        self.add_section_header(
            repeat_mode_layout, "REPEAT SETTINGS", "logs"
        )
        repeat_header = repeat_mode_layout.itemAt(0).widget()
        repeat_header.setFixedHeight(26)

        self.repeat_group = QGroupBox()
        repeat_layout = QVBoxLayout(self.repeat_group)
        repeat_layout.setContentsMargins(16, 4, 16, 4)
        repeat_layout.setSpacing(4)
        repeat_info = QLabel(
            "Repeats the frame configured in MANUAL TRANSMIT."
        )
        repeat_layout.addWidget(repeat_info)

        repeat_controls = QHBoxLayout()
        repeat_controls.setSpacing(10)
        repeat_controls.addWidget(QLabel("INTERVAL (ms)"))
        self.repeat_interval = QSpinBox()
        self.repeat_interval.setRange(10, 60000)
        self.repeat_interval.setValue(100)

        self.repeat_interval.setFixedWidth(95)
        self.repeat_interval.setFixedHeight(30)
        repeat_controls.addWidget(self.repeat_interval)

        repeat_controls.addWidget(
            QLabel("REPETITIONS (0 = unlimited)")
        )
        self.repeat_count = QSpinBox()
        self.repeat_count.setRange(0, 1000000)
        self.repeat_count.setValue(0)

        self.repeat_count.setFixedWidth(95)
        self.repeat_count.setFixedHeight(30)
        repeat_controls.addWidget(self.repeat_count)
        repeat_layout.addLayout(repeat_controls)
        repeat_layout.addSpacing(20)

        repeat_buttons = QHBoxLayout()
        repeat_buttons.setSpacing(8)
        self.repeat_start_button = QPushButton("Start Repeat")
        self.repeat_start_button.setProperty("canRole", "success")
        self.repeat_start_button.setIcon(
            self.load_svg_icon("transmit")
        )
        self.repeat_pause_button = QPushButton("Pause")
        self.repeat_resume_button = QPushButton("Resume")
        self.repeat_pause_button.setEnabled(False)
        self.repeat_resume_button.setEnabled(False)

        self.repeat_stop_button = QPushButton("Stop")
        self.repeat_stop_button.setProperty("canRole", "danger")
        self.repeat_stop_button.setEnabled(False)

        for button in (
            self.repeat_start_button,
            self.repeat_pause_button,
            self.repeat_resume_button,
            self.repeat_stop_button
        ):
            button.setMinimumHeight(38)
            repeat_buttons.addWidget(button)

        repeat_layout.addLayout(repeat_buttons)
        repeat_mode_layout.addWidget(self.repeat_group)
        self.repeat_status = QLabel("REPEAT STATUS: STOPPED")
        self.repeat_status.setContentsMargins(0, 0, 0, 0)
        self.repeat_status.setStyleSheet("padding: 0px; margin: 0px;")
        repeat_mode_layout.addWidget(self.repeat_status)

        repeat_warning = QLabel(
            "WARNING: Use automatic transmission only on an isolated "
            "test bench or an authorized CAN network."
        )
        repeat_warning.setObjectName("repeatWarning")
        repeat_warning.setWordWrap(True)
        repeat_warning.setStyleSheet(
            "color: #D97706; font-weight: 600; padding: 6px;"
        )
        repeat_mode_layout.addWidget(repeat_warning)

        sequence_mode_outer = QVBoxLayout(self.sequence_mode)
        sequence_mode_outer.setContentsMargins(0, 0, 0, 0)
        sequence_mode_outer.setSpacing(0)
        sequence_scroll = QScrollArea()
        sequence_scroll.setWidgetResizable(True)
        sequence_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        sequence_content = QWidget()
        sequence_mode_layout = QVBoxLayout(sequence_content)
        sequence_mode_layout.setContentsMargins(0, 0, 0, 0)
        sequence_mode_layout.setSpacing(6)
        sequence_scroll.setWidget(sequence_content)
        sequence_mode_outer.addWidget(sequence_scroll)
        self.add_section_header(
            sequence_mode_layout, "SEQUENCE CONFIGURATION", "sequence_analyzer"
        )

        sequence_group = QGroupBox()
        sequence_layout = QVBoxLayout(sequence_group)
        sequence_layout.setContentsMargins(16, 8, 16, 16)
        sequence_note = QLabel(
            "Add frames using the values in MANUAL TRANSMIT. "
            "Each frame has its own delay."
        )
        sequence_layout.addWidget(sequence_note)

        self.sequence_table = QTableWidget(0, 5)
        self.sequence_table.setHorizontalHeaderLabels([
            "CAN ID", "FORMAT", "CAN DATA", "CAN-FD", "DELAY (ms)"
        ])
        self.sequence_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.sequence_table.verticalHeader().setVisible(False)
        self.sequence_table.setAlternatingRowColors(True)
        self.sequence_table.setMinimumHeight(120)
        self.sequence_table.setMaximumHeight(145)
        self.sequence_table.verticalHeader().setDefaultSectionSize(24)
        self.sequence_table.horizontalHeader().setFixedHeight(38)
        sequence_layout.addWidget(self.sequence_table)

        sequence_toolbar = QHBoxLayout()
        self.sequence_add_button = QPushButton("Add Current Frame")
        self.sequence_add_button.setProperty("canRole", "success")
        self.sequence_remove_button = QPushButton("Remove Selected")
        self.sequence_remove_button.setProperty("canRole", "danger")
        self.sequence_duplicate_button = QPushButton("Duplicate Selected")
        self.sequence_duplicate_button.setProperty("canRole", "success")
        self.sequence_up_button = QPushButton("Move Up")
        self.sequence_down_button = QPushButton("Move Down")
        self.sequence_clear_button = QPushButton("Clear Sequence")
        self.sequence_clear_button.setProperty("canRole", "warning")

        for button in (
            self.sequence_add_button,
            self.sequence_remove_button,
            self.sequence_duplicate_button,
            self.sequence_up_button,
            self.sequence_down_button,
            self.sequence_clear_button,
        ):
            button.setMinimumHeight(34)
            sequence_toolbar.addWidget(button)

        self.sequence_save_button = QPushButton("Save Sequence")
        self.sequence_load_button = QPushButton("Load Sequence")
        self.sequence_save_button.setMinimumHeight(34)
        self.sequence_load_button.setMinimumHeight(34)
        sequence_toolbar.addWidget(self.sequence_save_button)
        sequence_toolbar.addWidget(self.sequence_load_button)
        sequence_layout.addLayout(sequence_toolbar)

        self.sequence_progress = QProgressBar()
        self.sequence_progress.setRange(0, 1)
        self.sequence_progress.setValue(0)
        self.sequence_progress.setFormat("Progress: %v / %m")
        sequence_layout.addWidget(self.sequence_progress)

        sequence_run = QHBoxLayout()
        self.sequence_loop_checkbox = QCheckBox("Loop continuously")
        self.sequence_loop_checkbox.setObjectName("sequenceLoopCheckbox")
        self.sequence_loop_checkbox.setCheckable(True)
        self.sequence_loop_checkbox.setTristate(False)
        self.sequence_loop_checkbox.setEnabled(True)
        self.sequence_loop_checkbox.setStyleSheet("")
        self.sequence_loop_checkbox.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, False
        )
        sequence_run.addWidget(self.sequence_loop_checkbox)
        sequence_run.addStretch()

        self.sequence_start_button = QPushButton("Start Sequence")
        self.sequence_start_button.setProperty("canRole", "success")

        self.sequence_pause_button = QPushButton("Pause")
        self.sequence_resume_button = QPushButton("Resume")
        self.sequence_pause_button.setEnabled(False)
        self.sequence_resume_button.setEnabled(False)

        self.sequence_stop_button = QPushButton("Stop Sequence")
        self.sequence_stop_button.setProperty("canRole", "danger")
        self.sequence_stop_button.setEnabled(False)

        sequence_run.addWidget(self.sequence_start_button)
        sequence_run.addWidget(self.sequence_pause_button)
        sequence_run.addWidget(self.sequence_resume_button)
        sequence_run.addWidget(self.sequence_stop_button)
        sequence_layout.addLayout(sequence_run)

        self.sequence_status = QLabel("SEQUENCE STATUS: STOPPED")
        sequence_layout.addWidget(self.sequence_status)
        sequence_mode_layout.addWidget(sequence_group)

        sequence_warning = QLabel(
            "WARNING: Use automatic transmission only on an isolated "
            "test bench or an authorized CAN network."
        )
        sequence_warning.setObjectName("sequenceWarning")
        sequence_warning.setWordWrap(True)
        sequence_warning.setStyleSheet(
            "color: #D97706; font-weight: 600; padding: 6px;"
        )
        sequence_mode_layout.addWidget(sequence_warning)
        sequence_mode_layout.addStretch()

        self.automatic_modes.addTab(
            self.repeat_mode, self.load_svg_icon("cycle_monitor"),
            "REPEAT FRAME"
        )
        self.automatic_modes.addTab(
            self.sequence_mode, self.load_svg_icon("playback"),
            "FRAME SEQUENCE"
        )
        self.automatic_layout.addWidget(self.automatic_modes, 1)

        # TX STATISTICS
        self.add_section_header(
            self.statistics_layout, "TRANSMISSION STATISTICS", "dashboard"
        )
        self.tx_frames_value = QLabel("0")
        self.tx_errors_value = QLabel("0")
        self.tx_validation_errors_value = QLabel("0")
        self.tx_rate_value = QLabel("0.00")
        self.tx_uptime_value = QLabel("0 s")

        stats_grid = QGridLayout()
        stats_grid.setContentsMargins(2, 8, 2, 8)
        stats_grid.setHorizontalSpacing(14)
        stats_grid.setVerticalSpacing(16)
        stat_icons = ("transmit", "logs", "monitor", "dashboard", "logs")
        self.tx_stat_details = []
        stat_details = (
            "Total frames transmitted successfully",
            "Transmission failures in this session",
            "Average frames transmitted per second",
            "Time elapsed in this session",
            "Invalid frame configurations and validation errors",
        )
        for index, (caption, value) in enumerate((
            ("SUCCESSFULLY TRANSMITTED FRAMES", self.tx_frames_value),
            ("TRANSMISSION ERRORS", self.tx_errors_value),
            ("AVERAGE TX RATE (frames/s)", self.tx_rate_value),
            ("SESSION UPTIME", self.tx_uptime_value),
            ("VALIDATION ERRORS", self.tx_validation_errors_value),
        )):
            group = QGroupBox(caption)
            group.setObjectName("txStatCard")
            group.setMinimumHeight(145)
            group.setStyleSheet("""
                QGroupBox#txStatCard {
                    background-color: rgba(37, 99, 235, 0.075);
                    border: 1px solid rgba(100, 149, 237, 0.55);
                    border-radius: 10px;
                    margin-top: 14px;
                }
                QGroupBox#txStatCard::title {
                    subcontrol-origin: margin;
                    left: 12px;
                    padding: 0 6px;
                    font-size: 10px;
                    font-weight: 700;
                    letter-spacing: 0.8px;
                }
            """)
            if getattr(self, "_transmit_light_mode", False):
                group.setStyleSheet(
                    group.styleSheet()
                    + "\nQGroupBox#txStatCard { color: #000000; }"
                    + "\nQGroupBox#txStatCard::title { color: #000000; }"
                )
            layout = QVBoxLayout(group)
            layout.setContentsMargins(14, 18, 14, 14)
            layout.setSpacing(8)

            icon_path = (
                Path(__file__).resolve().parent.parent
                / "assets" / "icons" / f"{stat_icons[index]}.svg"
            )
            value_row = QHBoxLayout()
            value_row.setSpacing(12)
            icon_widget = _TransmissionSvgIcon(icon_path, 28, group)
            value_row.addWidget(icon_widget)
            value.setStyleSheet(
                "font-family: Menlo, monospace; font-size: 26px; font-weight: 700; min-width: 100px; min-height: 34px;"
                "font-weight: 700; padding: 4px;"
            )
            value.setMinimumWidth(100)
            value.setAlignment(
                Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignVCenter
            )
            value_row.addWidget(value)
            value_row.addStretch()

            indicators = ("✓", "!", "↗", "◷", "×")
            indicator = QLabel(indicators[index], group)
            indicator.setFixedSize(34, 34)
            indicator.setAlignment(Qt.AlignmentFlag.AlignCenter)
            indicator.setStyleSheet(
                "font-size: 21px; font-weight: 700; "
                "color: #3B82F6; "
                "background-color: rgba(59, 130, 246, 0.12); "
                "border: 1px solid rgba(59, 130, 246, 0.35); "
                "border-radius: 17px;"
            )
            value_row.addWidget(indicator)
            layout.addLayout(value_row)
            detail = QLabel(stat_details[index], group)
            detail.setObjectName("txStatDetail")
            self.tx_stat_details.append(detail)
            detail.setWordWrap(True)
            detail.setStyleSheet(
                "font-size: 12px; "
                f"color: {'#000000' if getattr(self, '_transmit_light_mode', False) else '#FFFFFF'}; "
                "padding-left: 4px;"
            )
            layout.addWidget(detail)
            stats_grid.addWidget(group, index // 2, index % 2)
        self.statistics_layout.addLayout(stats_grid)

        stats_actions = QHBoxLayout()
        stats_actions.addStretch()
        self.reset_tx_stats_button = QPushButton("Reset Statistics")
        self.reset_tx_stats_button.setMinimumHeight(34)
        stats_actions.addWidget(self.reset_tx_stats_button)
        self.statistics_layout.addLayout(stats_actions)
        self.statistics_layout.addStretch()

        self.tx_stats_timer = QTimer(self)
        self.tx_stats_timer.timeout.connect(self._refresh_tx_statistics)
        self.tx_stats_timer.start(1000)

        # FRAME CONFIGURATION
        self.manual_layout.setContentsMargins(0, 0, 0, 0)
        self.manual_layout.setSpacing(12)
        self.add_section_header(
            self.manual_layout,
            "FRAME CONFIGURATION",
            "monitor"
        )
        transmit_group = QGroupBox()
        transmit_layout = QGridLayout(transmit_group)
        transmit_layout.setContentsMargins(16, 8, 16, 16)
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
        self.can_id_input.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px;"
        )
        self.can_id_input.setPlaceholderText("Example: 7E0")

        self.frame_type = QComboBox()
        self.frame_type.addItem("Standard 11-bit", False)
        self.frame_type.addItem("Extended 29-bit", True)
        self.frame_type.setMinimumWidth(0)
        self.frame_type.setMinimumHeight(42)
        self.frame_type.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px;"
        )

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
        self.can_fd_checkbox.setAutoFillBackground(False)
        self.can_fd_checkbox.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, False
        )
        self.can_fd_checkbox.setStyleSheet("""
            QCheckBox {
                background-color: transparent;
                border: none;
                spacing: 8px;
                padding: 2px 0px;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border: 1px solid #94A3B8;
                border-radius: 3px;
                background-color: transparent;
            }
            QCheckBox::indicator:hover {
                border: 1px solid #3B82F6;
            }
            QCheckBox::indicator:checked {
                background-color: #2563EB;
                border: 1px solid #2563EB;
            }
        """)

        transmit_layout.addWidget(self.can_id_input, 1, 0)
        transmit_layout.addWidget(self.frame_type, 1, 1)
        transmit_layout.addWidget(self.data_input, 1, 2)

        for column in range(3):
            transmit_layout.setColumnStretch(column, 1)

        self.transmit_button = QPushButton("Transmit CAN Frame")
        self.transmit_button.setProperty('canRole', 'primary')
        self.transmit_button.setProperty(
            "canManualTransmitIcon", True
        )
        self.transmit_button.setIcon(
            self.load_svg_icon("transmit")
        )
        self.transmit_button.setIconSize(QSize(19, 19))
        self.transmit_button.setMinimumHeight(44)
        self.transmit_button.setMinimumWidth(200)
        self.transmit_button.installEventFilter(self)
        self.repeat_start_button.installEventFilter(self)


        transmit_layout.addWidget(
            self.can_fd_checkbox, 2, 0, 1, 3
        )
        self.manual_preview_label = QLabel(
            "PREVIEW  |  Introdu CAN ID și date HEX."
        )
        self.manual_preview_label.setMinimumHeight(34)
        self.manual_preview_label.setWordWrap(True)
        self.manual_preview_label.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 12px; "
            "font-weight: 600; padding: 6px 8px; "
            "border-radius: 5px;"
        )
        transmit_layout.addWidget(
            self.manual_preview_label, 3, 0, 1, 3
        )
        transmit_layout.addWidget(
            self.transmit_button, 4, 0, 1, 3
        )

        self.manual_layout.addWidget(transmit_group)

        # TRANSMISSION STATUS
        self.status_label = QLabel("READY  |  Waiting for transmission")
        self.status_label.setObjectName("transmitStatus")
        self.status_label.setMinimumHeight(38)
        self.status_label.setAlignment(
            Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignLeft
        )
        self.status_label.setStyleSheet(
            "padding: 8px 12px 8px 0px; font-weight: 600; "
            "border-radius: 6px;"
        )

        self.manual_layout.addWidget(self.status_label)

        # TRANSMISSION HISTORY
        self.add_section_header(
            self.history_layout,
            "TRANSMISSION HISTORY",
            "logs"
        )
        history_group = QGroupBox()
        history_layout = QVBoxLayout(history_group)
        history_layout.setContentsMargins(12, 18, 12, 12)
        history_layout.setSpacing(10)

        history_toolbar = QHBoxLayout()

        history_description = QLabel(
            "Recently transmitted CAN frames"
        )
        history_description.setStyleSheet("font-size: 11px;")

        history_toolbar.addWidget(history_description)

        self.history_filter = QLineEdit()
        self.history_filter.setPlaceholderText("Filter CAN ID...")
        self.history_filter.setMaximumWidth(170)
        history_toolbar.addWidget(self.history_filter)

        self.history_source_filter = QComboBox()
        self.history_source_filter.addItems([
            "All Sources", "Manual", "Repeat", "Sequence"
        ])
        self.history_source_filter.setMinimumWidth(125)
        history_toolbar.addWidget(self.history_source_filter)

        self.retransmit_history_button = QPushButton("Retransmit")
        self.retransmit_history_button.setMinimumHeight(34)
        history_toolbar.addWidget(self.retransmit_history_button)

        history_toolbar.addStretch()

        self.load_history_button = QPushButton("Load Selected")
        self.load_history_button.setMinimumHeight(34)
        history_toolbar.addWidget(self.load_history_button)
        self.export_history_button = QPushButton("Export CSV")
        self.export_history_button.setMinimumHeight(34)
        history_toolbar.addWidget(self.export_history_button)

        self.clear_history_button = QPushButton("Clear History")
        self.clear_history_button.setProperty('canRole', 'warning')
        self.clear_history_button.setIcon(
            self.load_svg_icon("logs")
        )
        set_role_svg_icon(self.clear_history_button, "logs")
        self.clear_history_button.setIconSize(QSize(16, 16))
        self.clear_history_button.installEventFilter(self)
        self.clear_history_button.setMinimumHeight(34)

        history_toolbar.addWidget(self.clear_history_button)
        history_layout.addLayout(history_toolbar)

        self.history_table = QTableWidget(0, 7)
        self.history_table.setHorizontalHeaderLabels([
            "TIMESTAMP",
            "CAN ID",
            "FRAME TYPE",
            "DLC",
            "CAN MODE",
            "DATA BYTES",
            "SOURCE",
        ])

        self.history_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )

        self.history_table.verticalHeader().setVisible(False)
        self.history_table.verticalHeader().setDefaultSectionSize(26)

        self.history_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.history_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.history_table.setAlternatingRowColors(True)
        self.history_table.setShowGrid(False)
        self.history_table.setMinimumHeight(170)

        history_layout.addWidget(self.history_table, 1)

        self.history_details_group = QGroupBox("FRAME INSPECTOR")
        self.history_details_group.setStyleSheet("""
            QGroupBox {
                background-color: #151B26;
                border: 1px solid #303B4D;
                border-radius: 9px;
                margin-top: 12px;
                padding: 14px 10px 10px 10px;
                color: #AFC0D8;
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 1px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 7px;
                color: #72B7FF;
            }
        """)

        self.history_details_layout = QGridLayout(
            self.history_details_group
        )
        self.history_details_layout.setContentsMargins(10, 12, 10, 10)
        self.history_details_layout.setHorizontalSpacing(10)
        self.history_details_layout.setVerticalSpacing(9)

        self.history_detail_values = {}
        self.history_detail_cards = {}

        detail_cards = [
            ("TIMESTAMP", "timestamp", 0, 0, 1, 2),
            ("CAN ID", "can_id", 0, 2, 1, 1),
            ("FRAME TYPE", "frame_type", 0, 3, 1, 1),
            ("DLC", "dlc", 1, 0, 1, 1),
            ("CAN MODE", "mode", 1, 1, 1, 1),
            ("SOURCE", "source", 1, 2, 1, 2),
            ("DATA BYTES", "data", 2, 0, 1, 4),
        ]

        for title, key, row, column, row_span, column_span in detail_cards:
            card = QGroupBox(title)
            card.setStyleSheet("""
                QGroupBox {
                    background-color: #202938;
                    border: 1px solid #35445A;
                    border-radius: 7px;
                    margin-top: 8px;
                    padding: 9px 8px 7px 8px;
                    color: #91A5C0;
                    font-size: 9px;
                    font-weight: 700;
                }
                QGroupBox::title {
                    subcontrol-origin: margin;
                    left: 9px;
                    padding: 0 4px;
                }
            """)

            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(7, 7, 7, 6)

            value_label = QLabel("—")
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )

            value_label.setStyleSheet("""
                QLabel {
                    color: #E5EDF8;
                    font-size: 12px;
                    font-weight: 600;
                    background: transparent;
                    border: none;
                    padding: 2px;
                }
            """)

            if key == "data":
                value_label.setStyleSheet("""
                    QLabel {
                        color: #82D9B2;
                        font-family: Menlo, monospace;
                        font-size: 13px;
                        font-weight: 600;
                        background: transparent;
                        border: none;
                        padding: 3px;
                    }
                """)

            if key == "can_id":
                value_label.setStyleSheet("""
                    QLabel {
                        color: #72B7FF;
                        font-family: Menlo, monospace;
                        font-size: 15px;
                        font-weight: 700;
                        background: transparent;
                        border: none;
                        padding: 2px;
                    }
                """)

            card_layout.addWidget(value_label)
            self.history_detail_cards[key] = card
            self.history_details_layout.addWidget(
                card, row, column, row_span, column_span
            )
            self.history_detail_values[key] = value_label

        history_layout.addWidget(self.history_details_group)
        self.history_layout.addWidget(history_group, 1)
        self._apply_transmit_design()


    def _apply_transmit_design(self):
        """Consistent typography, field spacing and role-colored icons."""
        from PySide6.QtGui import QFont

        # Use exactly the HEX Data typography throughout the requested UI.
        hex_font = QFont(self.data_input.font())
        hex_font.setFamily("Menlo")
        hex_font.setPointSize(14)

        for stat_value in (
            self.tx_frames_value,
            self.tx_errors_value,
            self.tx_validation_errors_value,
            self.tx_rate_value,
            self.tx_uptime_value,
        ):
            stat_value.setFont(QFont("Menlo", 26, QFont.Weight.Bold))
            stat_value.setStyleSheet(
                "font-family: Menlo, monospace; "
                "font-size: 26px; font-weight: 700;"
            )

        # Aceeași tipografie ca HEX Data pentru toate taburile.
        for tab_widget in self.findChildren(QTabWidget):
            tab_widget.tabBar().setFont(hex_font)

        for widget in (
            self.can_id_input,
            self.frame_type,
            self.data_input,
            self.repeat_status,
            self.sequence_status,
            self.status_label,
        ):
            widget.setFont(hex_font)

        # Warning label uses the same HEX Data font.
        for label in self.findChildren(QLabel):
            if label.text().strip().startswith("WARNING:"):
                label.setFont(hex_font)

        # Match the exact HEX Data typography: Menlo, 14px.
        status_style = (
            "font-family: Menlo, monospace; "
            "font-size: 14px; font-weight: 600; padding: 0px;"
        )
        for status in (
            self.repeat_status,
            self.sequence_status,
            self.status_label,
        ):
            status.setStyleSheet(status_style)

        for label in self.findChildren(QLabel):
            if label.text().strip().startswith("WARNING:"):
                if label.objectName() == "repeatWarning":
                    indent = 18
                elif label.objectName() == "sequenceWarning":
                    indent = 46
                else:
                    indent = 6

                label.setStyleSheet(
                    "font-family: Menlo, monospace; "
                    "font-size: 14px; font-weight: 600; "
                    "color: #D97706; "
                    f"padding: 6px 6px 6px {indent}px;"
                )

        # Real content margins, not only widget outer margins.
        self.can_id_input.setTextMargins(6, 0, 6, 0)
        self.data_input.setTextMargins(6, 0, 6, 0)

        field_style = """
            QLineEdit {
                padding: 5px 7px;
                min-height: 42px;
                border-radius: 7px;
            }
        """
        self.can_id_input.setStyleSheet(field_style)
        self.data_input.setStyleSheet(field_style)

        self.frame_type.setStyleSheet("""
            QComboBox {
                font-family: Menlo, monospace;
                font-size: 14px;
                padding: 8px 34px 8px 18px;
                min-height: 42px;
                border-radius: 7px;
            }
            QComboBox::drop-down {
                width: 28px;
                subcontrol-origin: padding;
                subcontrol-position: top right;
                border: none;
            }
            QComboBox QAbstractItemView {
                padding: 5px;
            }
        """)

        spin_style = """
            QSpinBox {
                padding: 7px 30px 7px 16px;
                min-height: 38px;
                border-radius: 7px;
            }
            QSpinBox::up-button,
            QSpinBox::down-button {
                width: 22px;
                subcontrol-origin: border;
            }
        """
        self.repeat_interval.setStyleSheet(spin_style)
        self.repeat_count.setStyleSheet(spin_style)

        # Consistent spacing around status and warning.
        from PySide6.QtWidgets import QSizePolicy

        # Prevent Repeat Settings from expanding vertically.
        self.repeat_group.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Fixed
        )

        # Match Manual CAN Transmit status positioning.
        self.repeat_status.setContentsMargins(20, 4, 8, 4)
        # Match Manual CAN Transmit status dimensions.
        self.repeat_status.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Fixed
        )
        self.repeat_status.setFixedHeight(38)
        self.repeat_status.setAlignment(
            Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignLeft
        )
        self.repeat_mode.layout().setSpacing(0)
        self.sequence_status.setContentsMargins(20, 5, 8, 5)
        self.status_label.setContentsMargins(39, 4, 8, 4)
        self.status_label.setMinimumHeight(32)

        # Folosește culorile standard definite de rolurile CAN.
        set_role_svg_icon(self.transmit_button, "transmit")
        # Manual Transmit folosește gestionare proprie a pictogramei.
        self.transmit_button.setProperty("canIconName", "")
        set_role_svg_icon(self.clear_history_button, "logs", color=("#FFFFFF" if getattr(self, "_transmit_light_mode", False) else "#000000"))
        set_role_svg_icon(self.repeat_start_button, "transmit")

        # Apply HEX Data font and internal spacing to numeric editors too.
        from PySide6.QtWidgets import QSpinBox, QDoubleSpinBox, QLineEdit
        from PySide6.QtGui import QFont

        hex_font = QFont("Menlo", 14)

        for editor in self.findChildren(QSpinBox) + self.findChildren(QDoubleSpinBox):
            editor.setFont(hex_font)
            editor.setStyleSheet("""
                QSpinBox, QDoubleSpinBox {
                    font-family: Menlo;
                    font-size: 14pt;
                    padding-left: 7px;
                    padding-right: 24px;
                    padding-top: 6px;
                    padding-bottom: 6px;
                    min-height: 42px;
                }
                QSpinBox::up-button, QDoubleSpinBox::up-button,
                QSpinBox::down-button, QDoubleSpinBox::down-button {
                    width: 22px;
                }
            """)
            line_edit = editor.findChild(QLineEdit)
            if line_edit is not None:
                line_edit.setFont(hex_font)
                line_edit.setTextMargins(0, 0, 0, 0)
                line_edit.setStyleSheet("""
                    QLineEdit {
                        font-family: Menlo;
                        font-size: 14pt;
                        padding-left: 0px;
                        padding-right: 0px;
                        border: none;
                        background: transparent;
                    }
                """)

        # Apply the same typography to every remaining editable field.
        for editor in self.findChildren(QLineEdit):
            editor.setFont(hex_font)
            editor.setTextMargins(6, 0, 6, 0)
            editor.setStyleSheet("""
                QLineEdit {
                    font-family: Menlo;
                    font-size: 14pt;
                    padding: 5px 6px;
                    min-height: 42px;
                }
            """)


        self.sequence_loop_checkbox.setAutoFillBackground(False)
        self.sequence_loop_checkbox.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, False
        )
        self.sequence_loop_checkbox.setStyleSheet("""
            QCheckBox {
                background-color: transparent;
                border: none;
                spacing: 8px;
                padding: 2px 0px;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border: 1px solid #94A3B8;
                border-radius: 3px;
                background-color: transparent;
            }
            QCheckBox::indicator:hover {
                border: 1px solid #3B82F6;
            }
            QCheckBox::indicator:checked {
                background-color: #2563EB;
                border: 1px solid #2563EB;
            }
        """)
        self.sequence_loop_checkbox.setEnabled(True)
        self.sequence_loop_checkbox.setCheckable(True)
        self.sequence_loop_checkbox.setTristate(False)
        self.sequence_loop_checkbox.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, False
        )

        # Preserve table presentation.
        for table in (self.history_table, self.sequence_table):
            table.setShowGrid(False)
            table.setAlternatingRowColors(True)
            table.verticalHeader().setDefaultSectionSize(26)

        self.history_table.horizontalHeader().setHighlightSections(False)
        self.sequence_table.horizontalHeader().setHighlightSections(False)

    def _style_history_details(self):
        """Aplica tema activa si tipografia HEX Data inspectorului."""
        from PySide6.QtGui import QFont

        light_mode = getattr(self, "_transmit_light_mode", False)

        if light_mode:
            group_bg = "#FFFFFF"
            group_border = "#D5DCE6"
            group_title = "#26364A"

            card_bg = "#F7F9FC"
            card_border = "#DCE3EC"
            card_title = "#52647A"

            normal_text = "#202B3A"
            can_id_text = "#1769AA"
            data_text = "#087A55"
        else:
            group_bg = "#151B26"
            group_border = "#303B4D"
            group_title = "#AFC0D8"

            card_bg = "#202938"
            card_border = "#35445A"
            card_title = "#91A5C0"

            normal_text = "#E5EDF8"
            can_id_text = "#72B7FF"
            data_text = "#82D9B2"

        hex_font = QFont("Menlo")
        hex_font.setPointSize(14)

        self.history_details_group.setFont(hex_font)
        self.history_details_group.setStyleSheet(f"""
            QGroupBox {{
                background-color: {group_bg};
                border: 1px solid {group_border};
                border-radius: 9px;
                margin-top: 12px;
                padding: 14px 10px 10px 10px;
                color: {group_title};
                font-family: Menlo, monospace;
                font-size: 14px;
                font-weight: 600;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 7px;
                color: {group_title};
            }}
        """)

        for key, card in self.history_detail_cards.items():
            card.setFont(hex_font)
            card.setStyleSheet(f"""
                QGroupBox {{
                    background-color: {card_bg};
                    border: 1px solid {card_border};
                    border-radius: 7px;
                    margin-top: 8px;
                    padding: 9px 8px 7px 8px;
                    color: {card_title};
                    font-family: Menlo, monospace;
                    font-size: 14px;
                    font-weight: 600;
                }}
                QGroupBox::title {{
                    subcontrol-origin: margin;
                    left: 9px;
                    padding: 0 4px;
                    color: {card_title};
                }}
            """)

            label = self.history_detail_values[key]
            label.setFont(hex_font)

            value_color = normal_text
            if key == "can_id":
                value_color = can_id_text
            elif key == "data":
                value_color = data_text

            label.setStyleSheet(f"""
                QLabel {{
                    color: {value_color};
                    font-family: Menlo, monospace;
                    font-size: 14px;
                    font-weight: 600;
                    background: transparent;
                    border: none;
                    padding: 3px;
                }}
            """)



    def _style_manual_transmit_button(self):
        """Stil local pentru butonul Manual Transmit."""
        light_mode = getattr(self, "_transmit_light_mode", False)

        if light_mode:
            normal_bg = "#2563EB"
            hover_bg = "#1D4ED8"
            pressed_bg = "#1E40AF"
            text_color = "#FFFFFF"
            disabled_bg = "#D1D5DB"
            disabled_text = "#6B7280"
        else:
            normal_bg = "#26364A"
            hover_bg = "#2563EB"
            pressed_bg = "#1D4ED8"
            text_color = "#FFFFFF"
            disabled_bg = "#303B4D"
            disabled_text = "#8492A6"

        self.transmit_button.setStyleSheet(f"""
            QPushButton {{
                background-color: {normal_bg};
                color: {text_color};
                border: 1px solid {normal_bg};
                border-radius: 7px;
                padding: 8px 14px;
                font-weight: 700;
            }}

            QPushButton:hover:!disabled {{
                background-color: {hover_bg};
                border: 1px solid {hover_bg};
            }}

            QPushButton:pressed:!disabled {{
                background-color: {pressed_bg};
                border: 1px solid {pressed_bg};
            }}

            QPushButton:disabled {{
                background-color: {disabled_bg};
                color: {disabled_text};
                border: 1px solid {disabled_bg};
            }}
        """)

    def eventFilter(self, watched, event):
        if watched is getattr(self, "transmit_button", None):
            if event.type() == QEvent.Enter:
                self._style_manual_transmit_button(hovered=True)
            elif event.type() == QEvent.Leave:
                self._style_manual_transmit_button(hovered=False)

        return super().eventFilter(watched, event)

    def closeEvent(self, event):
        self.stop_automatic_tx()
        if hasattr(self, "tx_stats_timer"):
            self.tx_stats_timer.stop()
        super().closeEvent(event)


    def _style_manual_transmit_button(self, colors=None, hovered=False):
        button = self.transmit_button

        if colors is None:
            colors = (
                getattr(self, "_manual_transmit_theme_colors", None)
                or getattr(self.window(), "theme_colors", {})
                or {}
            )

        panel = QColor(colors.get("panel", "#FFFFFF"))
        light = panel.lightness() >= 128

        if light:
            bg = "#E5E7EB"
            text = "#9CA3AF"
            border = "#D1D5DB"
            icon_color = "#9CA3AF"
        else:
            bg = "#374151"
            text = "#9CA3AF"
            border = "#4B5563"
            icon_color = "#9CA3AF"

        if button.isEnabled():
            button.setStyleSheet("")
            icon_color = (
                QColor(colors.get("text", "#FFFFFF")).name()
                if hovered else "#FFFFFF"
            )
        else:
            button.setStyleSheet(f"""
                QPushButton:disabled {{
                    background-color: {bg};
                    color: {text};
                    border: 1px solid {border};
                }}
            """)

        icon_path = (
            Path(__file__).resolve().parent.parent
            / "assets" / "icons" / "transmit.svg"
        )

        if not icon_path.is_file():
            return

        root = ET.fromstring(icon_path.read_bytes())

        for element in root.iter():
            for attribute in ("stroke", "fill"):
                value = element.get(attribute)
                if value and value.lower() not in ("none", "transparent"):
                    element.set(attribute, icon_color)

        renderer = QSvgRenderer(
            QByteArray(ET.tostring(root, encoding="utf-8"))
        )

        if renderer.isValid():
            pixmap = QPixmap(48, 48)
            pixmap.fill(Qt.GlobalColor.transparent)

            painter = QPainter(pixmap)
            renderer.render(painter)
            painter.end()

            button.setIcon(QIcon(pixmap))

    def apply_theme(self, colors):
        for button in self.findChildren(QPushButton):
            name = button.property("canIconName")
            if name:
                set_role_svg_icon(button, name)

        # TX Statistics: negru pe Light Mode, alb pe Dark Mode.
        panel = QColor(colors.get("panel", "#FFFFFF"))
        detail_color = (
            "#000000" if panel.lightness() >= 128 else "#FFFFFF"
        )
        self._transmit_light_mode = panel.lightness() >= 128
        self._style_manual_transmit_button()
        self._style_history_details()

        for detail in getattr(self, "tx_stat_details", []):
            detail.setStyleSheet(
                f"font-size: 12px; color: {detail_color}; "
                "padding-left: 4px;"
            )

    def connect_signals(self):
        self.transmit_button.clicked.connect(
            self.transmit_frame
        )
        self.can_id_input.textChanged.connect(
            self._update_manual_preview
        )
        self.data_input.textChanged.connect(
            self._update_manual_preview
        )
        self.frame_type.currentIndexChanged.connect(
            self._update_manual_preview
        )
        self.can_fd_checkbox.toggled.connect(
            self._update_manual_preview
        )
        self._update_manual_preview()

        self.clear_history_button.clicked.connect(
            self.clear_history
        )
        self.load_history_button.clicked.connect(
            self.load_selected_history_frame
        )
        self.history_filter.textChanged.connect(self.filter_history)
        self.history_table.itemSelectionChanged.connect(
            self.update_history_details
        )
        self.history_source_filter.currentTextChanged.connect(
            lambda _value: self.filter_history(self.history_filter.text())
        )
        self.reset_tx_stats_button.clicked.connect(
            self.reset_tx_statistics
        )
        self.retransmit_history_button.clicked.connect(self.retransmit_selected_history_frame)
        self.export_history_button.clicked.connect(self.export_history_csv)
        self.sequence_save_button.clicked.connect(self.save_sequence_json)
        self.sequence_load_button.clicked.connect(self.load_sequence_json)

        self.repeat_start_button.clicked.connect(self.start_repeat)
        self.repeat_pause_button.clicked.connect(self.pause_repeat)
        self.repeat_resume_button.clicked.connect(self.resume_repeat)
        self.repeat_stop_button.clicked.connect(self.stop_automatic_tx)
        self.sequence_add_button.clicked.connect(self.add_sequence_frame)
        self.sequence_remove_button.clicked.connect(
            self.remove_sequence_frame
        )
        self.sequence_duplicate_button.clicked.connect(
            self.duplicate_sequence_frame
        )
        self.sequence_up_button.clicked.connect(
            lambda: self.move_sequence_frame(-1)
        )
        self.sequence_down_button.clicked.connect(
            lambda: self.move_sequence_frame(1)
        )
        self.sequence_clear_button.clicked.connect(
            lambda: self.sequence_table.setRowCount(0)
        )
        self.sequence_start_button.clicked.connect(self.start_sequence)
        self.sequence_pause_button.clicked.connect(self.pause_sequence)
        self.sequence_resume_button.clicked.connect(self.resume_sequence)
        self.sequence_stop_button.clicked.connect(self.stop_automatic_tx)

    def set_can_manager(self, can_manager):
        """Setează managerul CAN utilizat pentru transmisie."""
        self.can_manager = can_manager
        if hasattr(self, "manual_preview_label"):
            self._update_manual_preview()

    @staticmethod
    def _validate_payload_length(data, is_fd):
        length = len(data)
        if length == 0:
            raise ValueError(
                "Introdu cel puțin un byte de date."
            )
        if is_fd:
            valid_lengths = {
                1, 2, 3, 4, 5, 6, 7, 8,
                12, 16, 20, 24, 32, 48, 64
            }
            if length not in valid_lengths:
                raise ValueError(
                    "Lungime CAN-FD invalidă. Lungimi permise: "
                    "1-8, 12, 16, 20, 24, 32, 48 sau 64 bytes."
                )
        elif length > 8:
            raise ValueError(
                "Classic CAN permite maximum 8 bytes."
            )

    def _update_manual_preview(self, *_):
        """Actualizează preview-ul cadrului CAN configurat."""
        can_id = self.can_id_input.text().strip()
        data_text = self.data_input.text().strip()
        is_extended = bool(self.frame_type.currentData())
        is_fd = self.can_fd_checkbox.isChecked()

        mode = "CAN-FD" if is_fd else "CLASSIC CAN"
        max_length = 64 if is_fd else 8
        id_limit = 0x1FFFFFFF if is_extended else 0x7FF
        id_format = "29-bit" if is_extended else "11-bit"

        try:
            raw_id = can_id[2:] if can_id.lower().startswith("0x") else can_id
            if not raw_id:
                raise ValueError("CAN ID lipsește")
            arbitration_id = int(raw_id, 16)
            if not 0 <= arbitration_id <= id_limit:
                raise ValueError(f"CAN ID depășește limita {id_format}")

            data = bytes.fromhex(data_text) if data_text else bytes()
            if self.can_manager is None:
                raise ValueError("CAN Manager nu este configurat.")
            if not self.can_manager.connected:
                raise ValueError("Magistrala CAN nu este conectată.")
            if is_fd and not getattr(
                self.can_manager, "can_fd_enabled", False
            ):
                raise ValueError(
                    "CAN-FD nu este activat pentru conexiunea curentă."
                )

            self._validate_payload_length(data, is_fd)

            preview = (
                f"PREVIEW  |  ID: 0x{arbitration_id:X} ({id_format})"
                f"  |  DLC: {len(data)} bytes"
                f"  |  {mode} ({len(data)}/{max_length})"
                f"  |  DATA: {data.hex(' ').upper() or '—'}"
            )
            color = "#16A34A"

        except ValueError as error:
            preview = f"PREVIEW  |  Configurație invalidă: {error}"
            color = "#DC2626"

        self.manual_preview_label.setText(preview)
        self.manual_preview_label.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 12px; "
            f"font-weight: 600; color: {color}; "
            "padding: 6px 8px; border-radius: 5px;"
        )
        self.transmit_button.setEnabled(color == "#16A34A")
        self._style_manual_transmit_button()

    def transmit_frame(self):
        """Validează și transmite un cadru CAN."""

        if self.can_manager is None:
            self.show_error("CAN Manager nu este configurat.")
            return False
        if not self.can_manager.connected:
            self.show_error("Magistrala CAN nu este conectată.")
            return False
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
            return False
        # Frame format
        is_extended = self.frame_type.currentData()

        max_id = 0x1FFFFFFF if is_extended else 0x7FF

        if not 0 <= arbitration_id <= max_id:
            self.show_error(
                "CAN ID depășește limita formatului selectat."
            )
            return False
        # Validate HEX data
        try:
            data_text = self.data_input.text().strip()

            if not data_text:
                data = bytes()
            else:
                data = bytes.fromhex(data_text)

            is_fd = self.can_fd_checkbox.isChecked()
            max_length = 64 if is_fd else 8

            if is_fd and not getattr(
                self.can_manager, "can_fd_enabled", False
            ):
                raise ValueError(
                    "CAN-FD nu este activat pentru conexiunea curentă."
                )

            self._validate_payload_length(data, is_fd)

        except ValueError as error:
            self.show_error(
                f"Date HEX invalide: {error}"
            )
            return False
        # Send frame
        try:
            message = self.can_manager.send_message(
                arbitration_id=arbitration_id,
                data=data,
                is_extended_id=is_extended,
                is_fd=is_fd,
            )

            self.add_history_entry(message, source="Manual")
            self.tx_count += 1
            self._refresh_tx_statistics()
            self.frame_transmitted.emit(message)

            self.status_label.setText(
                "Frame transmitted successfully."
            )

            self.status_label.setStyleSheet(
                "font-family: Menlo, monospace; font-size: 14px; "
                "color: #4CAF50; padding: 4px 8px; font-weight: 600;"
            )
            return True

        except Exception as error:
            self.show_error(
                f"Transmit error: {error}", error_type="transmission"
            )


    def _capture_frame_config(self, can_id_text, frame_type_text,
                              data_text, fd_value):
        if self.can_manager is None or not self.can_manager.connected:
            raise ValueError("Magistrala CAN nu este conectată.")

        can_id_text = str(can_id_text).strip()
        if can_id_text.lower().startswith("0x"):
            can_id_text = can_id_text[2:]
        if not can_id_text:
            raise ValueError("Introdu un CAN ID.")

        try:
            arbitration_id = int(can_id_text, 16)
        except ValueError:
            raise ValueError("CAN ID invalid. Folosește format HEX.")

        is_extended = (
            bool(frame_type_text)
            if isinstance(frame_type_text, bool)
            else "Extended" in str(frame_type_text)
        )
        max_id = 0x1FFFFFFF if is_extended else 0x7FF
        if not 0 <= arbitration_id <= max_id:
            raise ValueError("CAN ID depășește limita formatului selectat.")

        try:
            data = bytes.fromhex(str(data_text).strip())
        except ValueError as error:
            raise ValueError(f"Date HEX invalide: {error}")

        is_fd = (
            fd_value if isinstance(fd_value, bool)
            else str(fd_value).strip().lower() in ("yes", "true", "1")
        )
        self._validate_payload_length(data, is_fd)

        if is_fd and not getattr(self.can_manager, "can_fd_enabled", False):
            raise ValueError("CAN-FD nu este activat pentru conexiunea curentă.")

        return {
            "arbitration_id": arbitration_id,
            "data": data,
            "is_extended_id": is_extended,
            "is_fd": is_fd,
        }

    def _capture_current_frame(self):
        return self._capture_frame_config(
            self.can_id_input.text(),
            bool(self.frame_type.currentData()),
            self.data_input.text(),
            self.can_fd_checkbox.isChecked(),
        )

    def _transmit_frame_config(self, config):
        if self.can_manager is None or not self.can_manager.connected:
            self.show_error("Magistrala CAN nu mai este conectată.")
            return False

        try:
            message = self.can_manager.send_message(**config)
            source_type = (
                "Sequence"
                if getattr(self, "_sequence_snapshot", None) is not None
                else "Repeat"
            )
            self.add_history_entry(message, source=source_type)
            self.tx_count += 1
            self._refresh_tx_statistics()
            self.frame_transmitted.emit(message)
            self.status_label.setText("Frame transmitted successfully.")
            self.status_label.setStyleSheet(
                "font-family: Menlo, monospace; font-size: 14px; "
                "color: #4CAF50; padding: 4px 8px; font-weight: 600;"
            )
            return True
        except Exception as error:
            self.show_error(
                f"Transmit error: {error}", error_type="transmission"
            )
            return False

    def _capture_sequence(self):
        captured = []
        for row in range(self.sequence_table.rowCount()):
            cells = [
                self.sequence_table.item(row, column)
                for column in range(5)
            ]
            if any(cell is None for cell in cells):
                raise ValueError(
                    f"Cadrul {row + 1} conține câmpuri incomplete."
                )

            config = self._capture_frame_config(
                cells[0].text(),
                cells[1].text(),
                cells[2].text(),
                cells[3].text(),
            )

            try:
                delay = int(cells[4].text().strip())
            except ValueError:
                raise ValueError(
                    f"Delay invalid la cadrul {row + 1}."
                )

            if not 10 <= delay <= 60000:
                raise ValueError(
                    f"Delay-ul cadrului {row + 1} trebuie să fie "
                    "între 10 și 60000 ms."
                )

            captured.append({
                "config": config,
                "delay_ms": delay,
            })

        return captured

    def start_repeat(self):
        try:
            snapshot = self._capture_current_frame()
        except ValueError as error:
            self.transmit_tabs.setCurrentWidget(self.manual_tab)
            self.show_error(str(error))
            self.can_id_input.setFocus()
            self.can_id_input.selectAll()
            return

        self.stop_automatic_tx()
        self._repeat_frame_snapshot = snapshot
        self.repeat_limit = self.repeat_count.value()

        if self.repeat_limit == 0:
            reply = QMessageBox.question(
                self,
                "Confirmare Repeat nelimitat",
                "Repeat este setat pe nelimitat (0). "
                "Transmisia va continua până când o oprești manual. "
                "Dorești să continui?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return

        self.repeat_remaining = self.repeat_limit
        self.repeat_sent_count = 0
        self._repeat_paused = False
        self._repeat_remaining_ms = 0
        self._repeat_resume_pending = False
        self.repeat_timer.setInterval(self.repeat_interval.value())
        self.repeat_start_button.setEnabled(False)
        self.sequence_start_button.setEnabled(False)
        self.reset_tx_stats_button.setEnabled(False)
        self.repeat_pause_button.setEnabled(True)
        self.repeat_resume_button.setEnabled(False)
        self.repeat_stop_button.setEnabled(True)
        repeat_total = (
            str(self.repeat_limit) if self.repeat_limit > 0 else "∞"
        )
        self.repeat_status.setText(
            f"REPEAT STATUS: RUNNING | SENT: 0/{repeat_total}"
        )
        self.repeat_timer.start()

    def pause_repeat(self):
        if self._repeat_paused or not self.repeat_timer.isActive():
            return

        self._repeat_remaining_ms = max(
            1, self.repeat_timer.remainingTime()
        )
        self.repeat_timer.stop()
        self._repeat_paused = True

        self.repeat_pause_button.setEnabled(False)
        self.repeat_resume_button.setEnabled(True)
        self.repeat_status.setText("REPEAT STATUS: PAUSED")

    def resume_repeat(self):
        if not self._repeat_paused:
            return

        if self.can_manager is None or not self.can_manager.connected:
            self.show_error("Conexiunea CAN nu este disponibila.")
            self.stop_automatic_tx()
            self.repeat_status.setText("REPEAT STATUS: ERROR")
            return

        remaining = max(1, self._repeat_remaining_ms)
        self._repeat_paused = False
        self._repeat_remaining_ms = 0
        self._repeat_resume_pending = True

        self.repeat_timer.start(remaining)
        self.repeat_pause_button.setEnabled(True)
        self.repeat_resume_button.setEnabled(False)
        self.repeat_status.setText("REPEAT STATUS: RUNNING")

    def _repeat_tick(self):
        if not self.repeat_timer.isActive() or self._repeat_paused:
            return

        if self._repeat_resume_pending:
            self._repeat_resume_pending = False
            self.repeat_timer.setInterval(self.repeat_interval.value())

        snapshot = getattr(self, "_repeat_frame_snapshot", None)
        if snapshot is None:
            self.stop_automatic_tx()
            return

        if self.can_manager is None or not self.can_manager.connected:
            self.stop_automatic_tx()
            self.repeat_status.setText("REPEAT STATUS: ERROR")
            self.show_error("Conexiunea CAN s-a pierdut în timpul Repeat.")
            return

        if not self._transmit_frame_config(snapshot):
            self.stop_automatic_tx()
            self.repeat_status.setText("REPEAT STATUS: ERROR")
            return

        self.repeat_sent_count += 1

        if self.repeat_remaining > 0:
            self.repeat_remaining -= 1

        repeat_total = (
            str(self.repeat_limit) if self.repeat_limit > 0 else "∞"
        )
        remaining_text = (
            str(self.repeat_remaining)
            if self.repeat_limit > 0 else "∞"
        )
        self.repeat_status.setText(
            f"REPEAT STATUS: RUNNING | "
            f"SENT: {self.repeat_sent_count}/{repeat_total} | "
            f"LEFT: {remaining_text}"
        )

        if self.repeat_remaining == 0 and self.repeat_limit > 0:
            self.stop_automatic_tx()
            self.repeat_status.setText(
                f"REPEAT STATUS: COMPLETED | SENT: {self.repeat_sent_count}"
            )


    def add_sequence_frame(self):
        row = self.sequence_table.rowCount()
        self.sequence_table.insertRow(row)
        values = [
            self.can_id_input.text().strip(),
            self.frame_type.currentText(),
            self.data_input.text().strip(),
            "Yes" if self.can_fd_checkbox.isChecked() else "No",
            "100",
        ]
        for column, value in enumerate(values):
            self.sequence_table.setItem(
                row, column, QTableWidgetItem(value)
            )

    def move_sequence_frame(self, direction):
        row = self.sequence_table.currentRow()
        target = row + direction
        if row < 0 or not 0 <= target < self.sequence_table.rowCount():
            return

        values = [
            self.sequence_table.takeItem(row, column)
            for column in range(self.sequence_table.columnCount())
        ]
        self.sequence_table.removeRow(row)
        self.sequence_table.insertRow(target)

        for column, item in enumerate(values):
            self.sequence_table.setItem(target, column, item)

        self.sequence_table.setCurrentCell(target, 0)

    def duplicate_sequence_frame(self):
        row = self.sequence_table.currentRow()
        if row < 0:
            self.show_error("Select a sequence frame to duplicate.")
            return

        table = self.sequence_table
        new_row = row + 1
        values = []
        for column in range(table.columnCount()):
            item = table.item(row, column)
            values.append(item.text() if item is not None else "")

        table.insertRow(new_row)
        for column, value in enumerate(values):
            table.setItem(new_row, column, QTableWidgetItem(value))

        table.setCurrentCell(new_row, 0)
        table.selectRow(new_row)

    def remove_sequence_frame(self):
        row = self.sequence_table.currentRow()
        if row >= 0:
            self.sequence_table.removeRow(row)

    def start_sequence(self):
        if self.can_manager is None or not self.can_manager.connected:
            self.show_error("Conectează magistrala CAN înainte de transmitere.")
            return

        if self.sequence_table.rowCount() == 0:
            self.show_error("Adaugă cel puțin un cadru în secvență.")
            return

        try:
            snapshot = self._capture_sequence()
        except ValueError as error:
            self.show_error(f"Secvență invalidă: {error}")
            return

        self.stop_automatic_tx()
        self._sequence_snapshot = snapshot
        self.sequence_loop_enabled = self.sequence_loop_checkbox.isChecked()
        self.sequence_index = 0
        self.sequence_sent_count = 0
        self._sequence_paused = False
        self._sequence_remaining_ms = 0
        self.sequence_progress.setRange(0, len(snapshot))
        self.sequence_progress.setValue(0)
        self.sequence_start_button.setEnabled(False)
        self.repeat_start_button.setEnabled(False)
        self.reset_tx_stats_button.setEnabled(False)
        self.sequence_pause_button.setEnabled(True)
        self.sequence_resume_button.setEnabled(False)
        self.sequence_stop_button.setEnabled(True)
        self.sequence_status.setText(
            f"SEQUENCE STATUS: RUNNING | SENT: 0/{len(snapshot)}"
        )
        self._sequence_tick()

    def pause_sequence(self):
        if self._sequence_paused or not self.sequence_timer.isActive():
            return

        self._sequence_remaining_ms = max(
            1, self.sequence_timer.remainingTime()
        )
        self.sequence_timer.stop()
        self._sequence_paused = True

        self.sequence_pause_button.setEnabled(False)
        self.sequence_resume_button.setEnabled(True)
        self.sequence_status.setText("SEQUENCE STATUS: PAUSED")

    def resume_sequence(self):
        if not self._sequence_paused:
            return

        if self.can_manager is None or not self.can_manager.connected:
            self.show_error("Conexiunea CAN nu este disponibila.")
            self.stop_automatic_tx()
            self.sequence_status.setText("SEQUENCE STATUS: ERROR")
            return

        remaining = max(1, self._sequence_remaining_ms)
        self._sequence_paused = False
        self._sequence_remaining_ms = 0

        self.sequence_timer.start(remaining)
        self.sequence_pause_button.setEnabled(True)
        self.sequence_resume_button.setEnabled(False)
        self.sequence_status.setText("SEQUENCE STATUS: RUNNING")

    def _sequence_tick(self):
        if self._sequence_paused:
            return

        snapshot = getattr(self, "_sequence_snapshot", None)
        if not snapshot or self.sequence_start_button.isEnabled():
            return

        if self.can_manager is None or not self.can_manager.connected:
            self.stop_automatic_tx()
            self.sequence_status.setText("SEQUENCE STATUS: ERROR")
            self.show_error("Conexiunea CAN s-a pierdut în timpul secvenței.")
            return

        if self.sequence_index >= len(snapshot):
            if self.sequence_loop_enabled:
                self.sequence_index = 0
                self.sequence_progress.setValue(0)
            else:
                self.stop_automatic_tx()
                self.sequence_status.setText(
                    f"SEQUENCE STATUS: COMPLETED | "
                    f"SENT: {self.sequence_sent_count}"
                )
                return

        frame = snapshot[self.sequence_index]
        if not self._transmit_frame_config(frame["config"]):
            self.stop_automatic_tx()
            self.sequence_status.setText("SEQUENCE STATUS: ERROR")
            return

        self.sequence_index += 1
        self.sequence_sent_count += 1
        self.sequence_progress.setValue(self.sequence_index)
        self.sequence_status.setText(
            f"SEQUENCE STATUS: RUNNING | "
            f"SENT: {self.sequence_sent_count} | "
            f"STEP: {self.sequence_index}/{len(snapshot)}"
        )
        self.sequence_timer.start(frame["delay_ms"])


    def stop_automatic_tx(self):
        repeat_was_active = (
            self.repeat_timer.isActive()
            or self._repeat_paused
            or getattr(self, "_repeat_frame_snapshot", None) is not None
        )
        sequence_was_active = (
            self.sequence_timer.isActive()
            or self._sequence_paused
            or getattr(self, "_sequence_snapshot", None) is not None
        )

        self.repeat_timer.stop()
        self.sequence_timer.stop()

        self._repeat_frame_snapshot = None
        self._sequence_snapshot = None
        self._repeat_paused = False
        self._sequence_paused = False
        self._repeat_remaining_ms = 0
        self._sequence_remaining_ms = 0
        self._repeat_resume_pending = False

        self.repeat_start_button.setEnabled(True)
        self.repeat_pause_button.setEnabled(False)
        self.repeat_resume_button.setEnabled(False)
        self.repeat_stop_button.setEnabled(False)

        self.sequence_start_button.setEnabled(True)
        self.sequence_pause_button.setEnabled(False)
        self.sequence_resume_button.setEnabled(False)
        self.sequence_stop_button.setEnabled(False)
        self.reset_tx_stats_button.setEnabled(True)

        if repeat_was_active:
            self.repeat_status.setText("REPEAT STATUS: STOPPED")

        if sequence_was_active:
            self.sequence_status.setText("SEQUENCE STATUS: STOPPED")

    def reset_tx_statistics(self):
        # Nu resetam statisticile in timpul unei transmisii automate.
        if (
            self.repeat_timer.isActive()
            or self.sequence_timer.isActive()
            or self._repeat_paused
            or self._sequence_paused
        ):
            return

        self.tx_count = 0
        self.tx_errors = 0
        self.tx_validation_errors = 0
        self.tx_started_at = datetime.now()
        self._refresh_tx_statistics()

        self.status_label.setText("TX statistics reset.")
        self.status_label.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px; "
            "color: #4CAF50; padding: 4px 8px; font-weight: 600;"
        )

    def _refresh_tx_statistics(self):
        if not hasattr(self, "tx_frames_value"):
            return
        elapsed = max(
            0.001, (datetime.now() - self.tx_started_at).total_seconds()
        )
        self.tx_frames_value.setText(str(self.tx_count))
        self.tx_errors_value.setText(str(self.tx_errors))
        self.tx_validation_errors_value.setText(
            str(self.tx_validation_errors)
        )
        self.tx_rate_value.setText(f"{self.tx_count / elapsed:.2f}")
        self.tx_uptime_value.setText(f"{int(elapsed)} s")

    def add_history_entry(self, message, source="Manual"):
        """Adaugă cadrul transmis în istoricul interfeței."""

        if self.history_table.rowCount() >= self.MAX_HISTORY_ROWS:
            self.history_table.removeRow(0)

        row = self.history_table.rowCount()
        self.history_table.insertRow(row)

        timestamp = datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S.%f"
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
            "CAN-FD" if getattr(message, "is_fd", False)
            else "Classic CAN",
            message.data.hex(" ").upper(),
            source,
        ]

        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignCenter
            )
            self.history_table.setItem(row, column, item)

        self.history_table.scrollToBottom()

    def filter_history(self, text):
        """Filtrează după CAN ID și sursa transmisiei."""
        query = text.strip().lower()
        selected_source = self.history_source_filter.currentText()

        for row in range(self.history_table.rowCount()):
            id_item = self.history_table.item(row, 1)
            source_item = self.history_table.item(row, 6)

            can_id = id_item.text().lower() if id_item else ""
            row_source = source_item.text() if source_item else ""

            id_matches = not query or query in can_id
            source_matches = (
                selected_source == "All Sources"
                or selected_source == row_source
            )

            self.history_table.setRowHidden(
                row, not (id_matches and source_matches)
            )

    def retransmit_selected_history_frame(self):
        """Reîncarcă și retransmite cadrul selectat din istoric."""
        if not self.load_selected_history_frame():
            return
        self.transmit_frame()

    def update_history_details(self):
        """Actualizeaza vizualizarea detaliata a cadrului selectat."""
        row = self.history_table.currentRow()

        columns = {
            "timestamp": 0,
            "can_id": 1,
            "frame_type": 2,
            "dlc": 3,
            "mode": 4,
            "data": 5,
            "source": 6,
        }

        for key, column in columns.items():
            item = self.history_table.item(row, column) if row >= 0 else None
            value = item.text().strip() if item is not None else ""

            self.history_detail_values[key].setText(value or "—")

    def load_selected_history_frame(self):
        """Încarcă în formular cadrul selectat, fără transmitere."""
        row = self.history_table.currentRow()
        if row < 0:
            self.show_error("Selectează mai întâi un cadru din istoric.")
            return False

        can_id_item = self.history_table.item(row, 1)
        frame_type_item = self.history_table.item(row, 2)
        data_item = self.history_table.item(row, 5)
        mode_item = self.history_table.item(row, 4)

        if any(item is None for item in (
            can_id_item, frame_type_item, data_item, mode_item
        )):
            self.show_error("Date incomplete în cadrul selectat.")
            return False

        self.can_id_input.setText(can_id_item.text())
        self.frame_type.setCurrentIndex(
            1 if frame_type_item.text() == "Extended" else 0
        )
        self.data_input.setText(data_item.text())
        self.can_fd_checkbox.setChecked(
            mode_item.text() == "CAN-FD"
        )
        self.transmit_tabs.setCurrentWidget(self.manual_tab)
        self.can_id_input.setFocus()
        return True

    def export_history_csv(self):
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export TX History", "can_tx_history.csv",
            "CSV Files (*.csv)"
        )
        if not filename:
            return
        try:
            with open(filename, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.writer(file)
                writer.writerow([
                    self.history_table.horizontalHeaderItem(i).text()
                    for i in range(self.history_table.columnCount())
                ])
                for row in range(self.history_table.rowCount()):
                    writer.writerow([
                        self.history_table.item(row, col).text()
                        if self.history_table.item(row, col) else ""
                        for col in range(self.history_table.columnCount())
                    ])
        except (OSError, csv.Error) as error:
            self.show_error(f"CSV export error: {error}")
            return
        self.status_label.setText("TX history exported successfully.")

    def save_sequence_json(self):
        if self.sequence_table.rowCount() == 0:
            self.show_error("Nu exista cadre in secventa.")
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, "Save Frame Sequence", "can_sequence.json",
            "JSON Files (*.json)"
        )
        if not filename:
            return
        frames = []
        for row in range(self.sequence_table.rowCount()):
            cells = [
                self.sequence_table.item(row, col)
                for col in range(5)
            ]
            if any(cell is None for cell in cells):
                self.show_error(f"Date incomplete la cadrul {row + 1}.")
                return
            frames.append({
                "can_id": cells[0].text(),
                "format": cells[1].text(),
                "data": cells[2].text(),
                "can_fd": cells[3].text(),
                "delay_ms": cells[4].text(),
            })
        payload = {
            "format": "CAN_UDS_Monitor_Frame_Sequence",
            "version": 1,
            "frames": frames,
        }
        try:
            with open(filename, "w", encoding="utf-8") as file:
                json.dump(payload, file, indent=4, ensure_ascii=False)
        except (OSError, ValueError, TypeError) as error:
            self.show_error(f"JSON save error: {error}")
            return
        self.sequence_status.setText("SEQUENCE STATUS: SAVED")

    def load_sequence_json(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "Load Frame Sequence", "",
            "JSON Files (*.json)"
        )
        if not filename:
            return
        try:
            with open(filename, "r", encoding="utf-8") as file:
                payload = json.load(file)
            if not isinstance(payload, dict):
                raise ValueError("Format JSON invalid.")
            if payload.get("format") != "CAN_UDS_Monitor_Frame_Sequence":
                raise ValueError("Fisier JSON incompatibil.")
            if payload.get("version") != 1:
                raise ValueError("Versiune JSON nesuportata.")
            frames = payload.get("frames")
            if not isinstance(frames, list) or not frames or len(frames) > 500:
                raise ValueError("Numar invalid de cadre.")
            validated = []
            for index, frame in enumerate(frames):
                if not isinstance(frame, dict):
                    raise ValueError(f"Cadrul {index + 1} este invalid.")
                can_id = str(frame["can_id"]).strip()
                fmt = str(frame["format"]).strip()
                data = str(frame["data"]).strip()
                fd = str(frame["can_fd"]).strip()
                delay = int(frame["delay_ms"])
                if fmt not in ("Standard 11-bit", "Extended 29-bit"):
                    raise ValueError(f"Format invalid la cadrul {index + 1}.")
                raw_id = can_id[2:] if can_id.lower().startswith("0x") else can_id
                arbitration_id = int(raw_id, 16)
                maximum = 0x1FFFFFFF if fmt.startswith("Extended") else 0x7FF
                if not 0 <= arbitration_id <= maximum:
                    raise ValueError(f"CAN ID invalid la cadrul {index + 1}.")
                raw_data = bytes.fromhex(data)
                is_fd = fd.lower() in ("yes", "true", "1")
                if fd.lower() not in ("yes", "no", "true", "false", "1", "0"):
                    raise ValueError(f"CAN-FD invalid la cadrul {index + 1}.")
                try:
                    self._validate_payload_length(raw_data, is_fd)
                except ValueError as error:
                    raise ValueError(
                        f"DLC invalid la cadrul {index + 1}: {error}"
                    )
                if not 10 <= delay <= 60000:
                    raise ValueError(f"Delay invalid la cadrul {index + 1}.")
                validated.append((can_id, fmt, data, "Yes" if is_fd else "No", str(delay)))
        except (OSError, ValueError, TypeError, KeyError) as error:
            self.show_error(f"JSON load error: {error}")
            return

        # Inlocuire atomica a continutului tabelului dupa validarea tuturor randurilor.
        self.stop_automatic_tx()
        self.sequence_table.setRowCount(0)
        for values in validated:
            row = self.sequence_table.rowCount()
            self.sequence_table.insertRow(row)
            for col, value in enumerate(values):
                self.sequence_table.setItem(row, col, QTableWidgetItem(value))
        self.sequence_status.setText("SEQUENCE STATUS: LOADED")

    def clear_history(self):
        if self.history_table.rowCount() == 0:
            return

        reply = QMessageBox.question(
            self,
            "Clear TX History",
            "Are you sure you want to delete all TX history entries?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )

        if reply == QMessageBox.Yes:
            self.history_table.setRowCount(0)
            self.update_history_details()

    def show_error(self, message, error_type="validation"):
        if error_type == "transmission":
            self.tx_errors += 1
            if hasattr(self, "tx_errors_value"):
                self.tx_errors_value.setText(str(self.tx_errors))
        else:
            self.tx_validation_errors += 1
            if hasattr(self, "tx_validation_errors_value"):
                self.tx_validation_errors_value.setText(
                    str(self.tx_validation_errors)
                )
        if error_type == "transmission":
            self.error_reported.emit(str(message))

        self.status_label.setText(message)
        self.status_label.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px; "
            "color: #F44336; padding: 4px 8px; font-weight: 600;"
        )
        QMessageBox.warning(self, "CAN Transmit Error", message)
