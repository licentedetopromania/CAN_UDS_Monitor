from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QSize, Signal, QTimer, QEvent
from PySide6.QtGui import QPixmap, QPainter, QIcon
from PySide6.QtSvg import QSvgRenderer
from can_module.role_icons import set_role_svg_icon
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
    QMessageBox,
    QTabWidget,
    QSpinBox,
    QScrollArea,
    QProgressBar,
)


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
        self.tx_started_at = datetime.now()
        self.sequence_rows = []
        self.sequence_index = 0
        self.repeat_remaining = 0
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
        renderer.render(painter)
        painter.end()

        return QIcon(pixmap)

    def add_section_header(self, layout, title, icon_name):
        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(10)
        header.setFixedHeight(30)
        header.setContentsMargins(0, 0, 0, 0)

        icon_label = QLabel()
        icon_label.setFixedSize(24, 24)
        icon_label.setPixmap(
            self.load_svg_icon(icon_name).pixmap(22, 22)
        )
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
        self.automatic_layout = create_scroll_page(self.automatic_tab)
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

        repeat_mode_layout = QVBoxLayout(self.repeat_mode)
        repeat_mode_layout.setContentsMargins(0, 0, 0, 0)
        repeat_mode_layout.setSpacing(12)
        self.add_section_header(
            repeat_mode_layout, "REPEAT SETTINGS", "transmit"
        )

        repeat_group = QGroupBox()
        repeat_layout = QVBoxLayout(repeat_group)
        repeat_layout.setContentsMargins(16, 8, 16, 6)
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
        self.repeat_interval.setMinimumHeight(38)
        repeat_controls.addWidget(self.repeat_interval)

        repeat_controls.addWidget(
            QLabel("REPETITIONS (0 = unlimited)")
        )
        self.repeat_count = QSpinBox()
        self.repeat_count.setRange(0, 1000000)
        self.repeat_count.setValue(0)
        self.repeat_count.setMinimumHeight(38)
        repeat_controls.addWidget(self.repeat_count)
        repeat_layout.addLayout(repeat_controls)

        repeat_buttons = QHBoxLayout()
        repeat_buttons.setSpacing(8)
        self.repeat_start_button = QPushButton("Start Repeat")
        self.repeat_start_button.setProperty("canRole", "success")
        self.repeat_start_button.setIcon(
            self.load_svg_icon("transmit")
        )
        self.repeat_stop_button = QPushButton("Stop")
        self.repeat_stop_button.setProperty("canRole", "danger")
        self.repeat_stop_button.setEnabled(False)

        for button in (
            self.repeat_start_button, self.repeat_stop_button
        ):
            button.setMinimumHeight(38)
            repeat_buttons.addWidget(button)

        repeat_layout.addLayout(repeat_buttons)
        repeat_mode_layout.addWidget(repeat_group)
        self.repeat_status = QLabel("REPEAT STATUS: STOPPED")
        self.repeat_status.setContentsMargins(0, 0, 0, 0)
        self.repeat_status.setStyleSheet("padding: 0px; margin: 0px;")
        repeat_mode_layout.addWidget(self.repeat_status)
        sequence_mode_layout = QVBoxLayout(self.sequence_mode)
        sequence_mode_layout.setContentsMargins(0, 0, 0, 0)
        sequence_mode_layout.setSpacing(12)
        self.add_section_header(
            sequence_mode_layout, "SEQUENCE CONFIGURATION", "logs"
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
        self.sequence_table.setMinimumHeight(145)
        sequence_layout.addWidget(self.sequence_table)

        sequence_toolbar = QHBoxLayout()
        self.sequence_add_button = QPushButton("Add Current Frame")
        self.sequence_add_button.setProperty("canRole", "success")
        self.sequence_remove_button = QPushButton("Remove Selected")
        self.sequence_remove_button.setProperty("canRole", "danger")
        self.sequence_up_button = QPushButton("Move Up")
        self.sequence_down_button = QPushButton("Move Down")
        self.sequence_clear_button = QPushButton("Clear Sequence")
        self.sequence_clear_button.setProperty("canRole", "warning")

        for button in (
            self.sequence_add_button,
            self.sequence_remove_button,
            self.sequence_up_button,
            self.sequence_down_button,
            self.sequence_clear_button,
        ):
            button.setMinimumHeight(34)
            sequence_toolbar.addWidget(button)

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
        self.sequence_stop_button = QPushButton("Stop Sequence")
        self.sequence_stop_button.setProperty("canRole", "danger")
        self.sequence_stop_button.setEnabled(False)
        sequence_run.addWidget(self.sequence_start_button)
        sequence_run.addWidget(self.sequence_stop_button)
        sequence_layout.addLayout(sequence_run)

        self.sequence_status = QLabel("SEQUENCE STATUS: STOPPED")
        sequence_layout.addWidget(self.sequence_status)
        sequence_mode_layout.addWidget(sequence_group)
        sequence_mode_layout.addStretch()

        self.automatic_modes.addTab(
            self.repeat_mode, self.load_svg_icon("transmit"),
            "REPEAT FRAME"
        )
        self.automatic_modes.addTab(
            self.sequence_mode, self.load_svg_icon("logs"),
            "FRAME SEQUENCE"
        )
        self.automatic_layout.addWidget(self.automatic_modes, 1)

        warning = QLabel(
            "WARNING: Use automatic transmission only on an isolated "
            "test bench or an authorized CAN network."
        )
        warning.setWordWrap(True)
        warning.setStyleSheet(
            "color: #D97706; font-weight: 600; padding: 6px;"
        )
        self.automatic_layout.addWidget(warning)

        # TX STATISTICS
        self.add_section_header(
            self.statistics_layout, "TRANSMISSION STATISTICS", "dashboard"
        )
        self.tx_frames_value = QLabel("0")
        self.tx_errors_value = QLabel("0")
        self.tx_rate_value = QLabel("0.00")
        self.tx_uptime_value = QLabel("0 s")

        stats_grid = QGridLayout()
        stats_grid.setSpacing(12)
        for index, (caption, value) in enumerate((
            ("SUCCESSFULLY TRANSMITTED FRAMES", self.tx_frames_value),
            ("TRANSMISSION ERRORS", self.tx_errors_value),
            ("AVERAGE TX RATE (frames/s)", self.tx_rate_value),
            ("SESSION UPTIME", self.tx_uptime_value),
        )):
            group = QGroupBox(caption)
            layout = QVBoxLayout(group)
            value.setStyleSheet(
                "font-family: Menlo, monospace; font-size: 22px; "
                "font-weight: 700; padding: 8px;"
            )
            layout.addWidget(value)
            stats_grid.addWidget(group, index // 2, index % 2)
        self.statistics_layout.addLayout(stats_grid)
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
            "transmit"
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
        transmit_layout.addWidget(
            self.transmit_button, 3, 0, 1, 3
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
            "padding: 8px 12px; font-weight: 600; "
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
        history_toolbar.addStretch()

        self.clear_history_button = QPushButton("Clear History")
        self.clear_history_button.setProperty('canRole', 'warning')
        self.clear_history_button.setIcon(
            self.load_svg_icon("logs")
        )
        set_role_svg_icon(
            self.clear_history_button, "logs", color=("#FFFFFF" if getattr(self, "_transmit_light_mode", False) else "#000000")
        )
        self.clear_history_button.setIconSize(QSize(16, 16))
        self.clear_history_button.installEventFilter(self)
        self.clear_history_button.setMinimumHeight(34)

        history_toolbar.addWidget(self.clear_history_button)
        history_layout.addLayout(history_toolbar)

        self.history_table = QTableWidget(0, 5)
        self.history_table.setHorizontalHeaderLabels([
            "TIMESTAMP",
            "CAN ID",
            "FRAME TYPE",
            "DLC",
            "DATA BYTES",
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
        self.history_layout.addWidget(history_group, 1)
        self._apply_transmit_design()


    def _apply_transmit_design(self):
        """Consistent typography, field spacing and role-colored icons."""
        from PySide6.QtGui import QFont

        # Use exactly the HEX Data typography throughout the requested UI.
        hex_font = QFont(self.data_input.font())
        hex_font.setFamily("Menlo")
        hex_font.setPointSize(14)

        self.tx_frames_value.setFont(hex_font)
        self.tx_frames_value.setStyleSheet(
            "font-family: Menlo, monospace; "
            "font-size: 14px; font-weight: 600;"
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
            "font-size: 14px; font-weight: 600;"
        )
        for status in (
            self.repeat_status,
            self.sequence_status,
            self.status_label,
        ):
            status.setStyleSheet(status_style)

        for label in self.findChildren(QLabel):
            if label.text().strip().startswith("WARNING:"):
                label.setStyleSheet(
                    "font-family: Menlo, monospace; "
                    "font-size: 14px; font-weight: 600; "
                    "color: #D97706; padding: 6px;"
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
        self.repeat_status.setContentsMargins(0, 0, 0, 0)
        self.repeat_status.setMinimumHeight(24)
        self.repeat_mode.layout().setSpacing(4)
        self.sequence_status.setContentsMargins(8, 5, 8, 5)
        self.status_label.setContentsMargins(8, 4, 8, 4)
        self.status_label.setMinimumHeight(32)

        # Folosește culorile standard definite de rolurile CAN.
        set_role_svg_icon(self.transmit_button, "transmit")
        set_role_svg_icon(self.clear_history_button, "logs", color=("#FFFFFF" if getattr(self, "_transmit_light_mode", False) else "#000000"))
        set_role_svg_icon(
            self.repeat_start_button, "transmit", color="#FFFFFF"
        )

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

    def eventFilter(self, watched, event):
        """Actualizează pictogramele la hover în funcție de temă."""
        is_light = getattr(self, "_transmit_light_mode", False)

        if watched is self.transmit_button:
            if event.type() == QEvent.Type.Enter:
                color = "#000000" if is_light else "#FFFFFF"
                set_role_svg_icon(watched, "transmit", color=color)
            elif event.type() == QEvent.Type.Leave:
                set_role_svg_icon(watched, "transmit", color="#FFFFFF")

        elif watched is self.repeat_start_button:
            if event.type() == QEvent.Type.Enter:
                color = "#000000" if is_light else "#FFFFFF"
                set_role_svg_icon(watched, "transmit", color=color)
            elif event.type() == QEvent.Type.Leave:
                color = "#FFFFFF" if is_light else "#000000"
                set_role_svg_icon(watched, "transmit", color=color)

        elif watched is self.clear_history_button:
            if event.type() == QEvent.Type.Enter:
                set_role_svg_icon(watched, "logs", color="#FFFFFF")
            elif event.type() == QEvent.Type.Leave:
                color = "#FFFFFF" if is_light else "#000000"
                set_role_svg_icon(watched, "logs", color=color)

        return super().eventFilter(watched, event)

    def apply_theme(self, colors):
        """Actualizează pictogramele în funcție de tema activă."""
        background = str(colors.get("background", "")).strip().lstrip("#")

        try:
            r, g, b = (
                int(background[0:2], 16),
                int(background[2:4], 16),
                int(background[4:6], 16),
            )
            self._transmit_light_mode = (
                0.2126 * r + 0.7152 * g + 0.0722 * b
            ) > 127
        except (ValueError, IndexError):
            self._transmit_light_mode = False

        transmit_color = (
            "#000000"
            if self._transmit_light_mode and self.transmit_button.underMouse()
            else "#FFFFFF"
        )
        set_role_svg_icon(
            self.transmit_button, "transmit", color=transmit_color
        )

        repeat_color = (
            ("#000000" if self._transmit_light_mode else "#FFFFFF")
            if self.repeat_start_button.underMouse()
            else ("#FFFFFF" if self._transmit_light_mode else "#000000")
        )
        set_role_svg_icon(
            self.repeat_start_button, "transmit", color=repeat_color
        )

        set_role_svg_icon(self.clear_history_button, "logs", color=("#FFFFFF" if getattr(self, "_transmit_light_mode", False) else "#000000"))

    def connect_signals(self):
        self.transmit_button.clicked.connect(
            self.transmit_frame
        )

        self.clear_history_button.clicked.connect(
            self.clear_history
        )

        self.repeat_start_button.clicked.connect(self.start_repeat)
        self.repeat_stop_button.clicked.connect(self.stop_automatic_tx)
        self.sequence_add_button.clicked.connect(self.add_sequence_frame)
        self.sequence_remove_button.clicked.connect(
            self.remove_sequence_frame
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
        self.sequence_stop_button.clicked.connect(self.stop_automatic_tx)

    def set_can_manager(self, can_manager):
        """Setează managerul CAN utilizat pentru transmisie."""
        self.can_manager = can_manager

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

            if len(data) > max_length:
                raise ValueError(
                    f"{'CAN-FD' if is_fd else 'Classic CAN'} "
                    f"allows maximum {max_length} bytes."
                )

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

            self.add_history_entry(message)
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
                f"Transmit error: {error}"
            )


    def start_repeat(self):
        if self.can_manager is None or not self.can_manager.connected:
            self.show_error("Conecteaza magistrala CAN inainte de transmitere.")
            return

        can_id_text = self.can_id_input.text().strip()
        if can_id_text.lower().startswith("0x"):
            can_id_text = can_id_text[2:]

        try:
            if not can_id_text:
                raise ValueError
            arbitration_id = int(can_id_text, 16)
            is_extended = bool(self.frame_type.currentData())
            max_id = 0x1FFFFFFF if is_extended else 0x7FF
            if not 0 <= arbitration_id <= max_id:
                raise ValueError
        except ValueError:
            self.transmit_tabs.setCurrentWidget(self.manual_tab)
            self.can_id_input.setFocus()
            self.can_id_input.selectAll()
            self.show_error(
                "CAN ID invalid sau necompletat. Introdu CAN ID în "
                "câmpul CAN IDENTIFIER din Manual Transmit "
                "(exemplu: 7E0), apoi încearcă din nou."
            )
            self.can_id_input.setFocus()
            self.can_id_input.selectAll()
            return

        self.stop_automatic_tx()
        self.repeat_remaining = self.repeat_count.value()
        self.repeat_timer.setInterval(self.repeat_interval.value())
        self.repeat_timer.start()
        self.repeat_start_button.setEnabled(False)
        self.repeat_stop_button.setEnabled(True)
        self.repeat_status.setText("REPEAT STATUS: RUNNING")

    def _repeat_tick(self):
        if not self.repeat_timer.isActive():
            return
        if self.repeat_remaining > 0:
            self.repeat_remaining -= 1
        if not self.transmit_frame():
            self.stop_automatic_tx()
            self.repeat_status.setText("REPEAT STATUS: ERROR")
            return
        if self.repeat_remaining == 0 and self.repeat_count.value() > 0:
            self.stop_automatic_tx()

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

    def remove_sequence_frame(self):
        row = self.sequence_table.currentRow()
        if row >= 0:
            self.sequence_table.removeRow(row)

    def start_sequence(self):
        if self.can_manager is None or not self.can_manager.connected:
            self.show_error("Conecteaza magistrala CAN inainte de transmitere.")
            return
        if self.sequence_table.rowCount() == 0:
            self.show_error("Adauga cel putin un cadru in secventa.")
            return
        self.stop_automatic_tx()
        self.sequence_index = 0
        self.sequence_progress.setRange(
            0, self.sequence_table.rowCount()
        )
        self.sequence_progress.setValue(0)
        self.sequence_start_button.setEnabled(False)
        self.sequence_stop_button.setEnabled(True)
        self.sequence_status.setText("SEQUENCE STATUS: RUNNING")
        self._sequence_tick()

    def _sequence_tick(self):
        if not self.sequence_start_button.isEnabled() and (
            self.sequence_index >= self.sequence_table.rowCount()
        ):
            if self.sequence_loop_checkbox.isChecked():
                self.sequence_index = 0
            else:
                self.stop_automatic_tx()
                self.sequence_status.setText("SEQUENCE STATUS: COMPLETED")
                return

        row = self.sequence_index
        cells = [
            self.sequence_table.item(row, column)
            for column in range(5)
        ]
        if any(cell is None for cell in cells):
            self.stop_automatic_tx()
            self.show_error("Secventa contine campuri incomplete.")
            return

        self.can_id_input.setText(cells[0].text())
        self.frame_type.setCurrentIndex(
            1 if "Extended" in cells[1].text() else 0
        )
        self.data_input.setText(cells[2].text())
        self.can_fd_checkbox.setChecked(cells[3].text() == "Yes")

        try:
            delay = max(10, int(cells[4].text()))
        except ValueError:
            self.stop_automatic_tx()
            self.show_error("Delay invalid in secventa CAN.")
            return

        if not self.transmit_frame():
            self.stop_automatic_tx()
            self.sequence_status.setText("SEQUENCE STATUS: ERROR")
            return
        self.sequence_index += 1
        self.sequence_progress.setValue(self.sequence_index)
        self.sequence_timer.start(delay)

    def stop_automatic_tx(self):
        self.repeat_timer.stop()
        self.sequence_timer.stop()
        self.repeat_start_button.setEnabled(True)
        self.repeat_stop_button.setEnabled(False)
        self.sequence_start_button.setEnabled(True)
        self.sequence_stop_button.setEnabled(False)
        self.repeat_status.setText("REPEAT STATUS: STOPPED")
        if "COMPLETED" not in self.sequence_status.text():
            self.sequence_status.setText("SEQUENCE STATUS: STOPPED")

    def _refresh_tx_statistics(self):
        if not hasattr(self, "tx_frames_value"):
            return
        elapsed = max(
            0.001, (datetime.now() - self.tx_started_at).total_seconds()
        )
        self.tx_frames_value.setText(str(self.tx_count))
        self.tx_errors_value.setText(str(self.tx_errors))
        self.tx_rate_value.setText(f"{self.tx_count / elapsed:.2f}")
        self.tx_uptime_value.setText(f"{int(elapsed)} s")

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
        self.tx_errors += 1
        if hasattr(self, 'tx_errors_value'):
            self.tx_errors_value.setText(str(self.tx_errors))
        self.error_reported.emit(str(message))
        self.status_label.setText(message)
        self.status_label.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px; "
            "color: #F44336; padding: 4px 8px; font-weight: 600;"
        )

        QMessageBox.warning(
            self,
            "CAN Transmit Error",
            message,
        )
