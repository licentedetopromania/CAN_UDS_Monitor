
from collections import defaultdict, deque
from pathlib import Path
from statistics import pstdev
import time

import can

from can_module.can_advanced_analysis import (
    CANHealthAnalyzer, DBCMessageCycleMonitor,
    SignalDashboardData, CANLogDiff, CANErrorFrameAnalyzer
)

from PySide6.QtCore import Qt, QTimer, Signal, QSize, QByteArray, QPointF
from PySide6.QtCore import QThread
from PySide6.QtGui import QPainter, QPen, QIcon, QPixmap, QFont, QColor, QPolygonF
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog,
    QMessageBox, QComboBox, QDoubleSpinBox,
    QListWidget, QListWidgetItem, QAbstractItemView, QGridLayout, QFrame,
    QPlainTextEdit
)


class SignalPlot(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.values = deque(maxlen=180)
        self.setMinimumHeight(120)

    def set_values(self, values):
        self.values = deque(values, maxlen=180)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#FFFFFF"))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        format_value = lambda value: (
            f"{value:,.3f}".rstrip("0").rstrip(".")
        )
        rect = self.rect().adjusted(85, 10, -10, -22)

        painter.setPen(QPen(QColor("#64748B"), 1))
        painter.drawRect(rect)

        if len(self.values) == 0:
            painter.setPen(QColor("#334155"))
            painter.drawText(
                rect, Qt.AlignmentFlag.AlignCenter,
                "Aștept valori de semnal DBC…"
            )
            return

        low, high = min(self.values), max(self.values)

        if len(self.values) == 1:
            x = rect.center().x()
            y = rect.center().y()
            painter.setPen(QPen(QColor("#087EA4"), 5))
            painter.drawPoint(x, y)
            painter.setPen(QColor("#172033"))
            painter.drawText(
                2, 0, 72, 20,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                format_value(high)
            )
            return

        if high == low:
            high = low + 1

        points = []
        for i, value in enumerate(self.values):
            x = rect.left() + i * rect.width() / (len(self.values) - 1)
            y = rect.bottom() - (value - low) * rect.height() / (high - low)
            points.append((int(x), int(y)))

        painter.setPen(QPen(QColor("#087EA4"), 2))
        polygon = QPolygonF([QPointF(x, y) for x, y in points])
        painter.drawPolyline(polygon)

        painter.setPen(QColor("#172033"))
        painter.drawText(
            2, 0, 72, 20,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            format_value(high)
        )
        painter.drawText(
            2, self.height() - 22, 72, 20,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            format_value(low)
        )
class CANLogCompareWorker(QThread):
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, file_a, file_b, parent=None):
        super().__init__(parent)
        self.file_a = file_a
        self.file_b = file_b

    def run(self):
        try:
            result = CANLogDiff.compare(self.file_a, self.file_b)
            self.completed.emit(result)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class CANAdvancedPanel(QWidget):
    playback_message = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.database = None
        self.logger = None
        self.reader = None
        self.compare_worker = None
        self.previous_playback_timestamp = None
        self.playback_active = False
        self.counts = defaultdict(int)
        self.last_timestamps = {}
        self.intervals = defaultdict(lambda: deque(maxlen=200))
        self.signal_history = defaultdict(lambda: deque(maxlen=180))
        self.error_count = 0
        self.total_count = 0
        self.health_analyzer = CANHealthAnalyzer()
        self.cycle_monitor = DBCMessageCycleMonitor()
        self.signal_dashboard = SignalDashboardData()
        self.error_analyzer = CANErrorFrameAnalyzer()
        self.cycle_results = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(2, 2, 2, 2)

        self.toggle = QPushButton("CAN Advanced")
        self.toggle.setCheckable(True)
        self.toggle.setIcon(self._chevron_icon(False))
        self.toggle.setIconSize(QSize(16, 16))
        self.toggle.setStyleSheet(
            "text-align: left; padding: 7px 12px; font-family: Arial; font-size: 14px; font-weight: 700;"
        )
        root.addWidget(self.toggle)

        self.body = QWidget()
        layout = QVBoxLayout(self.body)

        self._add_section_header(layout, "PLAYBACK & RECORDING", "playback")
        buttons = QHBoxLayout()
        self.record_button = QPushButton("Înregistrează ASC/BLF")
        self.record_button.setProperty("canRole", "success")
        self.stop_record_button = QPushButton("Oprește înregistrarea")
        self.stop_record_button.setProperty("canRole", "danger")
        self.open_button = QPushButton("Deschide ASC/BLF")
        self.open_button.setProperty("canRole", "primary")
        self.stop_play_button = QPushButton("Oprește redarea")
        self.stop_play_button.setProperty("canRole", "warning")

        for button in (
            self.record_button, self.stop_record_button,
            self.open_button, self.stop_play_button
        ):
            buttons.addWidget(button)
        layout.addLayout(buttons)

        speed_row = QHBoxLayout()
        speed_row.addWidget(QLabel("Viteză redare:"))
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.1, 10.0)
        self.speed.setSingleStep(0.1)
        self.speed.setValue(1.0)
        self.speed.setSuffix("x")
        self.speed.setMinimumWidth(110)
        self.speed.setMinimumHeight(36)
        self.speed.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.speed.setStyleSheet(
            'QDoubleSpinBox { font-family: "Menlo", monospace; '
            "font-size: 14px; padding: 3px 10px; }"
        )
        self.speed.lineEdit().setStyleSheet(
            'font-family: "Menlo", monospace; font-size: 14px; '
            "padding: 0px 8px; border: none; "
            "background: transparent;"
        )
        speed_row.addWidget(self.speed)
        speed_row.addStretch()
        layout.addLayout(speed_row)

        self.status = QLabel("Monitorizare activă")
        self.status.setProperty("canStatus", "info")
        layout.addWidget(self.status)

        self._add_section_header(layout, "DBC MESSAGES", "dbc_signals")
        self.dbc_table = QTableWidget(0, 5)
        self.dbc_table.setHorizontalHeaderLabels(
            ["ID", "Mesaj", "DLC", "Ciclu ms", "Cadre"]
        )
        self.dbc_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self._style_data_table(self.dbc_table)
        self.dbc_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.dbc_table)

        self._add_section_header(layout, "CAN TIMING ANALYSIS", "timing_pro")
        self.timing_table = QTableWidget(0, 4)
        self.timing_table.setHorizontalHeaderLabels(
            ["ID", "Hz", "Interval mediu ms", "Jitter ms"]
        )
        self.timing_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self._style_data_table(self.timing_table)
        self.timing_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.timing_table)

        signal_row = QHBoxLayout()
        signal_row.addWidget(QLabel("Semnal DBC:"))
        self.signal_selector = QComboBox()
        self.signal_selector.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px;"
        )
        signal_row.addWidget(self.signal_selector, 1)
        layout.addLayout(signal_row)

        self.plot = SignalPlot()
        layout.addWidget(self.plot)

        self.errors = QLabel("Cadre de eroare: 0")
        self.errors.setProperty("canStatus", "warning")
        layout.addWidget(self.errors)

        self._add_section_header(layout, "CAN BUS HEALTH", "health_score")
        self.health_label = QLabel("Scor: N/A")
        self.health_label.setProperty("canStatus", "info")
        layout.addWidget(self.health_label)

        self._add_section_header(layout, "CYCLE MONITORING", "cycle_monitor")
        self.cycle_table = QTableWidget(0, 5)
        self.cycle_table.setHorizontalHeaderLabels(
            ["ID", "Mesaj", "Așteptat ms", "Interval ms", "Stare"]
        )
        self.cycle_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self._style_data_table(self.cycle_table)
        layout.addWidget(self.cycle_table)

        self._add_section_header(layout, "ERROR ANALYSIS", "error_analysis")
        self.error_analysis_label = QLabel("Analiză cadre eroare: 0")
        layout.addWidget(self.error_analysis_label)
        self.error_details_button = QPushButton("Detalii cadre de eroare")
        self.error_details_button.setProperty("canRole", "primary")
        layout.addWidget(self.error_details_button)

        self.error_details_panel = QFrame()
        self.error_details_panel.setObjectName("errorDetailsPanel")
        self.error_details_panel.setStyleSheet(
            "QFrame#errorDetailsPanel {"
            "background: palette(alternate-base);"
            "border: 1px solid palette(mid);"
            "border-radius: 8px;}"
        )
        error_layout = QVBoxLayout(self.error_details_panel)
        error_layout.setContentsMargins(12, 10, 12, 10)
        error_layout.setSpacing(7)

        self.error_details_summary = QLabel("RAPORT CADRE DE EROARE")
        self.error_details_summary.setStyleSheet(
            "font-weight: 800; font-size: 12px; border: none;"
        )
        error_layout.addWidget(self.error_details_summary)

        self.error_details_breakdown = QLabel("")
        self.error_details_breakdown.setWordWrap(True)
        self.error_details_breakdown.setStyleSheet("border: none;")
        error_layout.addWidget(self.error_details_breakdown)

        self.error_details_table = QTableWidget(0, 5)
        self.error_details_table.setHorizontalHeaderLabels(
            ["TIMESTAMP", "CAN ID", "DLC", "DATA", "CHANNEL"]
        )
        self.error_details_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.error_details_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.error_details_table.setAlternatingRowColors(True)
        self.error_details_table.verticalHeader().setVisible(False)
        self.error_details_table.setWordWrap(False)
        self.error_details_table.setTextElideMode(
            Qt.TextElideMode.ElideRight
        )
        self.error_details_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.error_details_table.horizontalHeader().setStretchLastSection(True)
        self.error_details_table.setMaximumHeight(230)
        self.error_details_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        error_layout.addWidget(self.error_details_table)

        layout.addWidget(self.error_details_panel)
        self.error_details_panel.hide()

        self._add_section_header(layout, "DBC SIGNAL DASHBOARD", "dbc_signals")
        self.dashboard_selector = QListWidget()
        self.dashboard_selector.setMaximumHeight(130)
        self.dashboard_selector.setSelectionMode(
            QAbstractItemView.SelectionMode.NoSelection
        )
        layout.addWidget(self.dashboard_selector)

        self.dashboard_grid = QGridLayout()
        self.dashboard_plots = []
        for index in range(4):
            plot = SignalPlot()
            plot.setMinimumHeight(140)
            self.dashboard_plots.append(plot)
            self.dashboard_grid.addWidget(plot, index // 2, index % 2)
        layout.addLayout(self.dashboard_grid)

        self._add_section_header(layout, "LOG COMPARISON", "log_comparison")
        self.diff_button = QPushButton("Compară două loguri ASC/BLF")
        self.diff_button.setProperty("canRole", "primary")
        layout.addWidget(self.diff_button)

        self.diff_panel = QWidget()
        diff_layout = QVBoxLayout(self.diff_panel)
        diff_layout.setContentsMargins(0, 8, 0, 0)
        diff_layout.setSpacing(10)

        # Statistici
        stats_row = QHBoxLayout()
        stats_row.setSpacing(8)
        self.diff_stat_values = {}

        stat_definitions = [
            ("log_a", "LOG A"),
            ("log_b", "LOG B"),
            ("identical", "IDENTICE"),
            ("different", "DIFERENȚE"),
        ]

        for key, title in stat_definitions:
            card = QFrame()
            card.setObjectName("diffStatCard")
            card.setStyleSheet(
                "QFrame#diffStatCard {"
                "background: palette(alternate-base);"
                "border: 1px solid palette(mid);"
                "border-radius: 8px;"
                "}"
            )

            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(12, 9, 12, 9)
            card_layout.setSpacing(3)

            caption = QLabel(title)
            caption.setStyleSheet(
                "font-size: 10px; font-weight: 600;"
                "color: palette(text);"
                "border: none; background: transparent;"
            )

            value = QLabel("—")
            value.setStyleSheet(
                'font-family: "Menlo", monospace;'
                "font-size: 22px; font-weight: 700;"
                "color: palette(text);"
                "border: none; background: transparent;"
            )

            card_layout.addWidget(caption)
            card_layout.addWidget(value)
            stats_row.addWidget(card, 1)
            self.diff_stat_values[key] = value

        diff_layout.addLayout(stats_row)

        self.diff_summary = QLabel(
            "Selectează două loguri pentru a începe comparația."
        )
        self.diff_summary.setWordWrap(True)
        diff_layout.addWidget(self.diff_summary)

        # Tabel HEX
        self.diff_table = QTableWidget(0, 9)
        self.diff_table.setHorizontalHeaderLabels([
            "CAN ID", "TYPE", "DLC A", "DLC B",
            "LOG A · HEX", "LOG B · HEX",
            "COUNT A", "COUNT B", "STATUS"
        ])

        self.diff_table.setAlternatingRowColors(True)
        self.diff_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.diff_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.diff_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.diff_table.verticalHeader().setVisible(False)
        self.diff_table.horizontalHeader().setStretchLastSection(True)
        self.diff_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.diff_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.diff_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        self.diff_table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.ResizeToContents
        )
        self.diff_table.horizontalHeader().setSectionResizeMode(
            4, QHeaderView.ResizeMode.Stretch
        )
        self.diff_table.horizontalHeader().setSectionResizeMode(
            5, QHeaderView.ResizeMode.Stretch
        )

        self.diff_table.setMinimumHeight(64)
        self.diff_table.setMaximumHeight(240)
        self.diff_table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.diff_table.setStyleSheet(
            'QTableWidget::item {'
            'padding: 7px 8px;'
            'font-family: "Menlo", monospace;'
            'font-size: 12px;'
            '}'
            'QTableWidget::item:selected {'
            'background: palette(highlight);'
            '}'
        )

        diff_layout.addWidget(self.diff_table)
        layout.addWidget(self.diff_panel)


        root.addWidget(self.body)
        self.body.hide()
        self.setMaximumHeight(42)

        self.toggle.toggled.connect(self._toggle)
        self.record_button.clicked.connect(self.start_recording)
        self.stop_record_button.clicked.connect(self.stop_recording)
        self.open_button.clicked.connect(self.open_playback)
        self.stop_play_button.clicked.connect(self.stop_playback)

        self.record_button.setText("Pornește înregistrarea")
        self.open_button.setText("Pornește redarea (ASC/BLF)")
        self.stop_record_button.setEnabled(False)
        self.stop_play_button.setEnabled(False)
        self.signal_selector.currentIndexChanged.connect(self._update_plot)
        self.dashboard_selector.itemChanged.connect(self._update_dashboard_plots)
        self.diff_button.clicked.connect(self.compare_logs)
        self.error_details_button.clicked.connect(self.show_error_details)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._playback_step)

        self.analysis_timer = QTimer(self)
        self.analysis_timer.setInterval(500)
        self.analysis_timer.timeout.connect(self._check_silent_cycles)
        self.analysis_timer.start()

    def _add_section_header(self, layout, title, icon_name):
        icon_path = (
            Path(__file__).resolve().parent.parent
            / "assets" / "icons" / f"{icon_name}.svg"
        )
        header = QFrame()
        header.setObjectName("canAdvancedSectionHeader")
        row = QHBoxLayout(header)
        row.setContentsMargins(2, 8, 2, 6)
        row.setSpacing(10)

        icon_label = QLabel()
        icon_label.setFixedSize(24, 24)
        icon_label.setPixmap(QIcon(str(icon_path)).pixmap(22, 22))
        row.addWidget(icon_label)

        title_label = QLabel(title)
        title_label.setStyleSheet(
            "font-size: 12px; font-weight: 800; "
            "letter-spacing: 1px; border: none;"
        )
        row.addWidget(title_label)
        row.addStretch()

        header.setStyleSheet(
            "QFrame#canAdvancedSectionHeader {"
            "border-bottom: 1px solid palette(mid);}"
        )
        layout.addWidget(header)

    @staticmethod
    def _chevron_icon(expanded):
        path = (
            "M3 6 L9 12 L15 6" if expanded
            else "M6 3 L12 9 L6 15"
        )
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" '
            'width="18" height="18" viewBox="0 0 18 18">'
            f'<path d="{path}" fill="none" stroke="#91A4BA" '
            'stroke-width="2.2" stroke-linecap="round" '
            'stroke-linejoin="round"/>'
            "</svg>"
        )
        renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
        pixmap = QPixmap(18, 18)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        return QIcon(pixmap)

    @staticmethod
    def _style_data_table(table):
        font = QFont("Menlo", 12)
        table.setFont(font)
        table.horizontalHeader().setFont(font)
        table.setStyleSheet(
            'QTableWidget::item { padding: 4px 8px; '
            'font-family: "Menlo", monospace; font-size: 12px; }'
            'QHeaderView::section { padding: 5px 8px; '
            'font-family: "Menlo", monospace; font-size: 12px; }'
        )

    def _toggle(self, expanded):
        self.body.setVisible(expanded)
        self.toggle.setIcon(self._chevron_icon(expanded))
        self.setMaximumHeight(16777215 if expanded else 42)
        self.updateGeometry()

    def set_database(self, database):
        if database is self.database:
            return
        self.database = database
        self.signal_selector.clear()
        self.dashboard_selector.clear()
        self.signal_dashboard.clear()

        if database is None:
            self.dbc_table.setRowCount(0)
            return

        for definition in database.messages:
            for signal in definition.signals:
                signal_key = (definition.frame_id, signal.name)
                self.signal_selector.addItem(
                    f"0x{definition.frame_id:X} · "
                    f"{definition.name} · {signal.name}",
                    signal_key
                )
                item = QListWidgetItem(
                    f"0x{definition.frame_id:X} · "
                    f"{definition.name} · {signal.name}"
                )
                item.setData(Qt.ItemDataRole.UserRole, signal_key)
                item.setFlags(
                    item.flags() | Qt.ItemFlag.ItemIsUserCheckable
                )
                item.setCheckState(Qt.CheckState.Unchecked)
                self.dashboard_selector.addItem(item)

        if self.signal_selector.count():
            self.signal_selector.setCurrentIndex(0)

        self._update_dbc_table()
        self._update_plot()

    def observe_message(self, message, database=None, record=True):
        self.total_count += 1

        self.health_analyzer.observe(message)
        error_record = self.error_analyzer.observe(message)

        active_database = database if database is not None else self.database
        cycle_result = self.cycle_monitor.observe(message, active_database)
        if cycle_result:
            key = (cycle_result["id"], cycle_result["name"])
            self.cycle_results[key] = cycle_result
            if cycle_result["state"] == "LATE":
                self.health_analyzer.add_late()
            if cycle_result["missing"]:
                self.health_analyzer.add_missing(cycle_result["missing"])
            if not self.playback_active:
                self._refresh_analysis_status()

        if error_record and not self.playback_active:
            self._refresh_analysis_status()

        can_id = int(message.arbitration_id)
        extended = bool(message.is_extended_id)
        key = (can_id, extended)
        self.counts[key] += 1

        timestamp = float(message.timestamp or time.time())
        previous = self.last_timestamps.get(key)
        if previous is not None and timestamp >= previous:
            self.intervals[key].append(timestamp - previous)
        self.last_timestamps[key] = timestamp

        if getattr(message, "is_error_frame", False):
            self.error_count += 1
            self.errors.setText(f"Cadre de eroare: {self.error_count}")

        if record and self.logger is not None:
            try:
                self.logger.on_message_received(message)
            except Exception as exc:
                self.stop_recording()
                self.status.setText(
                    f"Eroare înregistrare: {exc}"
                )

        active_database = database if database is not None else self.database

        if active_database is not None:
            if active_database is not self.database:
                self.set_database(active_database)
            self._decode(message)

        refresh_interval = 50 if self.playback_active else 10
        if self.total_count % refresh_interval == 0:
            self._update_timing()
            self._update_dbc_table()
            self._refresh_analysis_status()

    def _fit_table_height(self, table):
        """Aplica politica comuna de compactare pentru tabel."""
        from can_module.compact_tables import fit_compact_table

        fit_compact_table(table, max_height=240, row_height=30)

    def _update_dbc_table(self):
        if self.database is None:
            return

        definitions = self.database.messages
        counts_by_id = defaultdict(int)
        intervals_by_id = defaultdict(list)

        for (can_id, _), count in self.counts.items():
            counts_by_id[can_id] += count

        for (can_id, _), samples in self.intervals.items():
            if samples:
                intervals_by_id[can_id].extend(samples)

        self.dbc_table.setUpdatesEnabled(False)
        try:
            self.dbc_table.setRowCount(len(definitions))

            for row, definition in enumerate(definitions):
                can_id = definition.frame_id
                cycle_time = definition.cycle_time

                if cycle_time is not None:
                    cycle_text = str(cycle_time)
                else:
                    samples = intervals_by_id.get(can_id, [])
                    cycle_text = (
                        f"{sum(samples) / len(samples) * 1000:.2f}"
                        if samples else "N/A"
                    )

                values = (
                    f"0x{can_id:X}",
                    definition.name,
                    str(definition.length),
                    cycle_text,
                    str(counts_by_id.get(can_id, 0))
                )

                for col, value in enumerate(values):
                    self.dbc_table.setItem(
                        row, col, QTableWidgetItem(value)
                    )
        finally:
            self.dbc_table.setUpdatesEnabled(True)

        self._fit_table_height(self.dbc_table)


    def _update_timing(self):
        entries = []
        for key, values in self.intervals.items():
            if not values:
                continue
            average = sum(values) / len(values)
            jitter = pstdev(values) * 1000 if len(values) > 1 else 0
            frequency = 1 / average if average > 0 else 0
            entries.append((key, frequency, average * 1000, jitter))

        self.timing_table.setRowCount(len(entries))
        for row, (key, hz, avg, jitter) in enumerate(entries):
            values = (f"0x{key[0]:X}", f"{hz:.2f}",
                      f"{avg:.2f}", f"{jitter:.2f}")
            for col, value in enumerate(values):
                self.timing_table.setItem(row, col, QTableWidgetItem(value))
        self._fit_table_height(self.timing_table)

    def _decode(self, message):
        if self.database is None:
            return
        try:
            definition = self.database.get_message_by_frame_id(
                int(message.arbitration_id)
            )
            if definition is None:
                return
            if bool(definition.is_extended_frame) != bool(message.is_extended_id):
                return
            values = definition.decode(
                bytes(message.data), decode_choices=False, scaling=True
            )
            for name, value in values.items():
                if isinstance(value, (int, float)):
                    self.signal_history[(definition.frame_id, name)].append(
                        float(value)
                    )
                    self.signal_dashboard.add(definition.frame_id, name, value)
            # Throttle graph repainting during playback, not message decoding.
            now = time.monotonic()
            last_refresh = getattr(self, "_last_plot_refresh", 0.0)
            if (
                not self.playback_active
                or now - last_refresh >= 0.05
            ):
                self._last_plot_refresh = now
                self._update_plot()

            # Dashboard plots update less frequently during playback.
            if not self.playback_active or self.total_count % 10 == 0:
                self._update_dashboard_plots()
        except Exception as exc:
            self.status.setText(f"Eroare decodificare DBC: {exc}")

    def _update_plot(self, *_):
        selection = self.signal_selector.currentData()
        self.plot.set_values(
            self.signal_history.get(selection, ()) if selection else ()
        )

    def start_recording(self):
        if self.logger is not None:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, "Salvează traficul CAN", "",
            "ASC (*.asc);;BLF (*.blf)"
        )
        if not filename:
            return
        if Path(filename).suffix.lower() not in (".asc", ".blf"):
            QMessageBox.warning(
                self, "Format invalid", "Folosește extensia .asc sau .blf."
            )
            return
        try:
            self.logger = can.Logger(filename, append=False)
            self.status.setText(f"Înregistrare: {Path(filename).name}")
            self.record_button.setEnabled(False)
            self.stop_record_button.setEnabled(True)
        except Exception as exc:
            self.logger = None
            QMessageBox.critical(self, "Eroare", str(exc))

    def stop_recording(self):
        if self.logger is not None:
            try:
                self.logger.stop()
            except Exception:
                pass
            self.logger = None
        self.status.setText("Înregistrare oprită")
        self.record_button.setEnabled(True)
        self.stop_record_button.setEnabled(False)

    def open_playback(self):
        self.stop_playback()
        filename, _ = QFileDialog.getOpenFileName(
            self, "Deschide înregistrare", "",
            "Înregistrări CAN (*.asc *.blf)"
        )
        if not filename:
            return
        try:
            self.reader = iter(can.LogReader(filename))
            self.playback_active = True
            self.open_button.setEnabled(False)
            self.stop_play_button.setEnabled(True)
            self.previous_playback_timestamp = None
            self.status.setText(f"Redare offline: {Path(filename).name}")
            self._playback_step()
        except Exception as exc:
            self.reader = None
            QMessageBox.critical(self, "Eroare redare", str(exc))

    def _playback_step(self):
        if self.reader is None:
            return
        try:
            message = next(self.reader)
        except StopIteration:
            self.stop_playback()
            self.status.setText("Redare terminată")
            return
        except Exception as exc:
            self.stop_playback()
            self.status.setText(f"Eroare redare: {exc}")
            return

        timestamp = float(message.timestamp or 0)
        delay = 1
        if self.previous_playback_timestamp is not None:
            delta = max(0, timestamp - self.previous_playback_timestamp)
            delay = max(
                1, min(60000, int(round(
                    delta * 1000 / self.speed.value()
                )))
            )
        self.previous_playback_timestamp = timestamp
        self.playback_message.emit(message)
        self.timer.start(delay)

    def stop_playback(self):
        was_playing = self.playback_active
        self.playback_active = False
        self.timer.stop()
        reader = self.reader
        self.reader = None
        if reader is not None:
            close = getattr(reader, "close", None)
            if close:
                try:
                    close()
                except Exception:
                    pass
        self.previous_playback_timestamp = None
        if was_playing:
            self._update_timing()
            self._update_dbc_table()
            self._refresh_analysis_status()
        self._update_plot()
        parent = self.parentWidget()
        if parent is not None and hasattr(parent, "_flush_playback_ui"):
            parent._flush_playback_ui()
        self.status.setText("Redare oprită")
        self.open_button.setEnabled(True)
        self.stop_play_button.setEnabled(False)

    def report_receiver_error(self, message):
        self.errors.setText(
            f"Cadre de eroare: {self.error_count} | "
            f"Eroare receiver: {message}"
        )

    def _check_silent_cycles(self):
        if self.playback_active or self.database is None:
            return
        results = self.cycle_monitor.check_silent_messages(
            self.database, time.time()
        )
        for result in results:
            key = (result["id"], result["name"])
            previous = self.cycle_results.get(key, {})
            if previous.get("state") != "MISSING":
                self.health_analyzer.add_missing()
            self.cycle_results[key] = result

        if results:
            self._refresh_analysis_status()

    def show_error_details(self):
        report = self.error_analyzer.report()

        self.error_details_summary.setText(
            f"RAPORT CADRE DE EROARE  |  TOTAL: {report['total']}  |  "
            f"ID-URI DISTINCTE: {len(report['by_id'])}"
        )

        by_id = ", ".join(
            f"0x{can_id:X}: {count}"
            for can_id, count in sorted(report["by_id"].items())
        ) or "Niciun ID detectat"

        by_channel = ", ".join(
            f"{channel}: {count}"
            for channel, count in report["by_channel"].items()
        ) or "Niciun canal raportat"

        self.error_details_breakdown.setText(
            f"Distribuție ID: {by_id}\n"
            f"Distribuție canal: {by_channel}\n"
            f"{report['note']}"
        )

        recent = list(report["recent"])[-20:]
        self.error_details_table.setRowCount(len(recent))

        for row, item in enumerate(recent):
            values = (
                f"{item['timestamp']:.6f}",
                f"0x{item['id']:X}",
                str(item["dlc"]),
                item["data"] or "-",
                str(item["channel"]),
            )
            for column, value in enumerate(values):
                self.error_details_table.setItem(
                    row, column, QTableWidgetItem(value)
                )

        was_visible = self.error_details_panel.isVisible()
        self.error_details_panel.setVisible(not was_visible)
        self.error_details_button.setText(
            "Detalii cadre de eroare"
            if was_visible else "Ascunde detaliile"
        )

    def _refresh_analysis_status(self):
        snapshot = self.health_analyzer.snapshot()
        score = snapshot["score"]
        self.health_label.setText(
            f"Scor: {score}/100" if score is not None else "Scor: N/A"
        )

        report = self.error_analyzer.report()
        self.error_analysis_label.setText(
            f"Cadre eroare: {report['total']} | "
            f"ID-uri distincte: {len(report['by_id'])}"
        )

        rows = []
        if self.database is not None:
            for definition in self.database.messages:
                key = (definition.frame_id, definition.name)
                result = self.cycle_results.get(key)
                cycle = getattr(definition, "cycle_time", None)

                if result is not None:
                    rows.append(result)
                elif cycle:
                    rows.append({
                        "id": definition.frame_id,
                        "name": definition.name,
                        "expected_ms": float(cycle),
                        "interval_ms": None,
                        "state": "AȘTEAPTĂ PRIMUL CADRU",
                    })
                else:
                    rows.append({
                        "id": definition.frame_id,
                        "name": definition.name,
                        "expected_ms": None,
                        "interval_ms": None,
                        "state": "DBC FĂRĂ CICLU",
                    })

        self.cycle_table.setRowCount(len(rows))
        for row, result in enumerate(rows):
            expected = result["expected_ms"]
            interval = result["interval_ms"]
            values = (
                f"0x{result['id']:X}",
                result["name"],
                f"{expected:.2f}" if expected is not None else "N/A",
                f"{interval:.2f}" if interval is not None else "N/A",
                result["state"],
            )
            for col, value in enumerate(values):
                self.cycle_table.setItem(
                    row, col, QTableWidgetItem(str(value))
                )

    def _update_dashboard_plots(self, *_):
        selected = []
        for index in range(self.dashboard_selector.count()):
            item = self.dashboard_selector.item(index)
            if item.checkState() == Qt.CheckState.Checked:
                selected.append(item)

        for index, plot in enumerate(self.dashboard_plots):
            if index < len(selected):
                item = selected[index]
                key = item.data(Qt.ItemDataRole.UserRole)
                plot.setToolTip(item.text())
                plot.set_values(self.signal_dashboard.get(*key))
                plot.show()
            else:
                plot.set_values([])
                plot.hide()

    @staticmethod
    def _hex_dlc(data):
        return len(str(data).split()) if data else 0

    def _render_diff_result(self, result):
        self.diff_stat_values["log_a"].setText(
            str(result["total_a"])
        )
        self.diff_stat_values["log_b"].setText(
            str(result["total_b"])
        )
        self.diff_stat_values["identical"].setText(
            str(result["identical_frames"])
        )
        self.diff_stat_values["different"].setText(
            str(result["only_a"] + result["only_b"])
        )

        removed = {}
        added = {}

        for item in result["removed_frames"]:
            removed.setdefault(item["id"], []).append(item)

        for item in result["added_frames"]:
            added.setdefault(item["id"], []).append(item)

        rows = []

        for can_id in sorted(set(removed) | set(added)):
            left = sorted(
                removed.get(can_id, []),
                key=lambda x: (x["data"], x["extended"])
            )
            right = sorted(
                added.get(can_id, []),
                key=lambda x: (x["data"], x["extended"])
            )

            count = max(len(left), len(right))

            for index in range(count):
                a = left[index] if index < len(left) else None
                b = right[index] if index < len(right) else None

                if a and b:
                    if a["data"] != b["data"]:
                        status = "MODIFIED"
                    elif a["extended"] != b["extended"]:
                        status = "FORMAT"
                    else:
                        status = "COUNT DIFF"
                elif a:
                    status = "REMOVED"
                else:
                    status = "ADDED"

                frame = a or b
                frame_type = (
                    "EXTENDED" if frame["extended"] else "STANDARD"
                )

                rows.append((
                    can_id,
                    frame_type,
                    self._hex_dlc(a["data"]) if a else 0,
                    self._hex_dlc(b["data"]) if b else 0,
                    a["data"] if a else "—",
                    b["data"] if b else "—",
                    a["count"] if a else 0,
                    b["count"] if b else 0,
                    status
                ))

        self.diff_table.setSortingEnabled(False)
        self.diff_table.setRowCount(len(rows))

        colors = {
            "MODIFIED": QColor("#F59E0B"),
            "FORMAT": QColor("#A78BFA"),
            "COUNT DIFF": QColor("#EAB308"),
            "REMOVED": QColor("#EF4444"),
            "ADDED": QColor("#3B82F6"),
        }

        for row_index, values in enumerate(rows):
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))

                if column == 0:
                    item.setText(f"0x{value:X}")

                if column in (4, 5):
                    item.setFont(QFont("Menlo", 14))
                elif column in (2, 3, 6, 7):
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignCenter
                    )

                if column == 8 and values[8] in colors:
                    item.setForeground(colors[values[8]])
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)

                self.diff_table.setItem(
                    row_index, column, item
                )

        self.diff_table.setSortingEnabled(True)

        if not rows:
            self.diff_summary.setText(
                "✓  No differences detected. "
                "Toate cadrele CAN sunt identice."
            )
        else:
            self.diff_summary.setText(
                f"Comparație finalizată · {len(rows)} grupuri de "
                f"diferențe · {result['only_a']} cadre eliminate · "
                f"{result['only_b']} cadre adăugate."
            )

        self.diff_table.resizeRowsToContents()

    def compare_logs(self):
        if (
            self.compare_worker is not None
            and self.compare_worker.isRunning()
        ):
            return

        file_a, _ = QFileDialog.getOpenFileName(
            self, "Alege primul log", "",
            "Loguri CAN (*.asc *.blf)"
        )
        if not file_a:
            return

        file_b, _ = QFileDialog.getOpenFileName(
            self, "Alege al doilea log", "",
            "Loguri CAN (*.asc *.blf)"
        )
        if not file_b:
            return

        self.diff_button.setEnabled(False)
        self.diff_summary.setText("Se compară logurile CAN în fundal...")

        worker = CANLogCompareWorker(file_a, file_b, self)
        self.compare_worker = worker
        worker.completed.connect(self._on_compare_completed)
        worker.failed.connect(self._on_compare_failed)
        worker.finished.connect(self._on_compare_worker_finished)
        worker.start()

    def _on_compare_completed(self, result):
        self._render_diff_result(result)
        self.diff_summary.setText(
            self.diff_summary.text()
            + "\nCompararea s-a încheiat."
        )

    def _on_compare_failed(self, error):
        self.diff_summary.setText(f"Eroare la comparare: {error}")
        self.diff_table.setRowCount(0)

    def _on_compare_worker_finished(self):
        self.diff_button.setEnabled(True)
        self.compare_worker = None


    def shutdown(self):
        worker = self.compare_worker
        if worker is not None and worker.isRunning():
            worker.wait()
        self.stop_playback()
        self.stop_recording()
