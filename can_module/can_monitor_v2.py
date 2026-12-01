"""CAN Analytics - complementary CAN analytics."""

import json
import html
import math
import statistics
import time

from pathlib import Path
from collections import defaultdict, Counter, deque
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView,
    QSpinBox, QFileDialog, QMessageBox, QDoubleSpinBox
)


class CANMonitorV2Panel(QWidget):
    """Six complementary CAN analytics modules."""

    def __init__(self, parent=None):
        super().__init__(parent)

        self.manager = None
        self.bitrate = None
        self.data_bitrate = None
        self.fd_enabled = False

        self.frame_count = 0
        self.last_refresh = 0.0
        self.live_window = deque()
        self.load_history = deque(maxlen=300)
        self.traffic_history = deque(maxlen=300)

        self.ids = defaultdict(self._new_id_state)
        self.transitions = Counter()
        self.transition_intervals = defaultdict(
            lambda: deque(maxlen=300)
        )
        self.previous_global = None

        self.learning = False
        self.baseline_samples = defaultdict(self._new_baseline_state)
        self.baseline = {}

        self.baseline_path = (
            Path(__file__).resolve().parent.parent
            / "data" / "can_monitor_v2_baseline.json"
        )
        self._load_baseline()
        self._build_ui()

    @staticmethod
    def _new_id_state():
        return {
            "count": 0,
            "last": None,
            "intervals": deque(maxlen=2000),
            "dlcs": Counter(),
            "ones": [0] * 64,
            "bit_samples": 0,
            "estimated_bits": 0,
            "bytes": [Counter() for _ in range(64)],
        }

    @staticmethod
    def _new_baseline_state():
        return {
            "count": 0,
            "dlcs": Counter(),
            "intervals": [],
            "bytes": [Counter() for _ in range(64)],
        }

    @staticmethod
    def _key(message):
        return (
            f"{int(message.arbitration_id):X}"
            + (" EXT" if message.is_extended_id else " STD")
        )

    @staticmethod
    def _frame_bits(message):
        """Approximate frame length; not a wire-level measurement."""
        if getattr(message, "is_error_frame", False):
            return 0

        extended = bool(message.is_extended_id)
        fd = bool(getattr(message, "is_fd", False))
        remote = bool(getattr(message, "is_remote_frame", False))
        dlc = int(getattr(message, "dlc", 0) or 0)

        payload_bits = 0 if remote else dlc * 8
        base = 67 if extended else 47

        estimate = base + payload_bits
        estimate += math.ceil(estimate * 0.15)

        if fd:
            estimate += 25

        return estimate

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(5, 5, 5, 5)
        root.setSpacing(4)

        title = QLabel("CAN ANALYTICS")
        title.setStyleSheet("font-family:Arial;font-size:14px;font-weight:700;padding:5px;")
        title.setFixedHeight(title.sizeHint().height())
        root.addWidget(title)

        self.tabs = QTabWidget()
        from PySide6.QtWidgets import QSizePolicy
        self.tabs.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Maximum
        )
        self.tabs.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tabs.tabBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)
        root.addWidget(self.tabs)

        self._build_bus_tab()
        self._build_baseline_tab()
        self._build_bits_tab()
        self._build_timing_tab()
        self._build_topology_tab()
        self._build_report_tab()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._stabilize_analytics_tab_heights)
        self._analytics_compact_timer = QTimer(self)
        self._analytics_compact_timer.setInterval(300)
        self._analytics_compact_timer.timeout.connect(
            self._fit_analytics_tables
        )
        self._fit_analytics_tables()
        self._analytics_compact_timer.start()
        self._analytics_scroll_snapshot = None
        self.tabs.tabBar().installEventFilter(self)
        self.tabs.currentChanged.connect(self._restore_analytics_scroll)

        def report_analytics_geometry(index):
            page = self.tabs.widget(index)

            def report():
                print(
                    f"[CAN ANALYTICS] tab={self.tabs.tabText(index)} "
                    f"panel={self.height()} "
                    f"tabs={self.tabs.height()} "
                    f"page={page.height()} "
                    f"pageHint={page.sizeHint().height()} "
                    f"pageMin={page.minimumHeight()}",
                    flush=True
                )

            QTimer.singleShot(0, report)

        self.tabs.currentChanged.connect(report_analytics_geometry)
        QTimer.singleShot(
            500,
            lambda: report_analytics_geometry(self.tabs.currentIndex())
        )



    def eventFilter(self, watched, event):
        from PySide6.QtCore import QEvent, QPoint
        from PySide6.QtWidgets import QScrollArea

        if (
            hasattr(self, "tabs")
            and watched is self.tabs.tabBar()
            and event.type() == QEvent.Type.MouseButtonPress
        ):
            widget = self.parentWidget()
            while widget is not None:
                if isinstance(widget, QScrollArea):
                    content = widget.widget()
                    if content is not None:
                        bar = widget.verticalScrollBar()
                        tab_y = self.tabs.mapTo(content, QPoint(0, 0)).y()
                        self._analytics_scroll_snapshot = (
                            widget, bar.value(), tab_y
                        )
                    break
                widget = widget.parentWidget()

        return super().eventFilter(watched, event)

    def _restore_analytics_scroll(self, index):
        from PySide6.QtCore import QTimer, QPoint

        snapshot = self._analytics_scroll_snapshot
        if snapshot is None:
            return

        area, old_value, old_tab_y = snapshot

        def restore():
            content = area.widget()
            if content is None:
                return

            bar = area.verticalScrollBar()
            new_tab_y = self.tabs.mapTo(content, QPoint(0, 0)).y()

            target = old_value + new_tab_y - old_tab_y
            bar.setValue(max(0, min(target, bar.maximum())))

        QTimer.singleShot(0, restore)
        QTimer.singleShot(100, restore)
        QTimer.singleShot(250, restore)

    def _stabilize_analytics_tab_heights(self):
        """Permite taburilor Analytics sa-si adapteze inaltimea."""
        if not hasattr(self, "tabs"):
            return

        self.tabs.setMinimumHeight(0)
        for i in range(self.tabs.count()):
            page = self.tabs.widget(i)
            page.setMinimumHeight(0)
            page.updateGeometry()

    def _fit_analytics_tables(self):
        """Aplica politica comuna de compactare pentru tabelele Analytics."""
        from can_module.compact_tables import fit_compact_table

        for table in self.findChildren(QTableWidget):
            fit_compact_table(table, max_height=185)

    def _table(self, headers):
        table = QTableWidget(0, len(headers))
        table.setFont(QFont("Menlo", 14))
        table.setStyleSheet(
            "QTableWidget { font-family: Menlo, monospace; font-size: 14px; }"
            "QHeaderView::section { font-family: Menlo, monospace; "
            "font-size: 14px; font-weight: 600; padding: 6px; }"
        )
        table.horizontalHeader().setFont(QFont("Menlo", 14))
        table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignCenter
        )
        table.setHorizontalHeaderLabels(headers)
        table.setMinimumHeight(54)
        table.setMaximumHeight(185)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        table.horizontalHeader().setStretchLastSection(True)
        return table

    @staticmethod
    def _fill(table, rows):
        table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                table.setItem(row, col, item)

    def _build_bus_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Nominal bitrate:"))

        self.bitrate_input = QSpinBox()
        self.bitrate_input.setRange(0, 20000000)
        self.bitrate_input.setSingleStep(50000)
        self.bitrate_input.setValue(0)
        self.bitrate_input.setSuffix(" bit/s")
        self.bitrate_input.setSpecialValueText("UNKNOWN")
        self.bitrate_input.setObjectName("analyticsBitrateInput")
        self.bitrate_input.setMinimumHeight(42)
        self.bitrate_input.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.bitrate_input.setFont(QFont("Menlo", 14))
        self.bitrate_input.lineEdit().setTextMargins(12, 0, 12, 0)
        self.bitrate_input.setStyleSheet(
            "QSpinBox { font-family: Menlo, monospace; font-size: 14px; }"
        )
        self.bitrate_input.valueChanged.connect(
            self._bitrate_changed
        )
        controls.addWidget(self.bitrate_input)

        self.load_label = QLabel("BITRATE UNKNOWN")
        self.load_label.setProperty("canStatus", "warning")
        self.load_label.setStyleSheet(
            "font-size:18px;font-weight:700;padding:8px;"
        )
        controls.addWidget(self.load_label, 1)
        layout.addLayout(controls)

        self.load_note = QLabel(
            "Bus load is an estimate. A percentage is not shown "
            "until a nominal bitrate is known."
        )
        self.load_note.setWordWrap(True)
        layout.addWidget(self.load_note)

        self.bus_table = self._table([
            "CAN ID", "Frames", "Estimated bits",
            "Frames/s", "Mean interval ms"
        ])
        layout.addWidget(self.bus_table)
        self.tabs.addTab(page, QIcon(str(Path(__file__).resolve().parent.parent / "assets" / "icons" / "bus_load.svg")), "Bus Load")

    def _build_baseline_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)

        controls = QHBoxLayout()
        self.learn_button = QPushButton("Start Baseline Learning")
        self.learn_button.setProperty("canRole", "success")
        self.learn_button.clicked.connect(self._toggle_learning)
        controls.addWidget(self.learn_button)

        reset = QPushButton("Reset Baseline")
        reset.setProperty("canRole", "danger")
        reset.clicked.connect(self._reset_baseline)
        controls.addWidget(reset)

        self.learn_status = QLabel("Baseline ready")
        self.learn_status.setProperty("canStatus", "info")
        controls.addWidget(self.learn_status, 1)
        layout.addLayout(controls)

        self.baseline_table = self._table([
            "CAN ID", "Live frames", "Learned frames",
            "Live DLC", "Baseline DLC", "Status"
        ])
        layout.addWidget(self.baseline_table)
        self.tabs.addTab(page, QIcon(str(Path(__file__).resolve().parent.parent / "assets" / "icons" / "baseline.svg")), "Baseline")

    def _build_bits_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(QLabel(
            "Bit positions use byte order as received, with bit 0 "
            "representing the least-significant bit of byte 0."
        ))
        self.bits_table = self._table([
            "CAN ID", "Samples", "Constant 0",
            "Constant 1", "Variable", "Variable mask"
        ])
        layout.addWidget(self.bits_table)
        self.tabs.addTab(page, QIcon(str(Path(__file__).resolve().parent.parent / "assets" / "icons" / "bit_analysis.svg")), "Bit Analysis")

    def _build_timing_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Deadline (ms):"))
        self.deadline_input = QDoubleSpinBox()
        self.deadline_input.setRange(0.1, 1000000)
        self.deadline_input.setValue(100.0)
        self.deadline_input.setDecimals(2)
        self.deadline_input.setObjectName("analyticsDeadlineInput")
        self.deadline_input.setMinimumHeight(42)
        self.deadline_input.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.deadline_input.setFont(QFont("Menlo", 14))
        self.deadline_input.lineEdit().setTextMargins(12, 0, 12, 0)
        self.deadline_input.setStyleSheet(
            "QDoubleSpinBox { font-family: Menlo, monospace; font-size: 14px; }"
        )
        controls.addWidget(self.deadline_input)
        controls.addWidget(QLabel(
            "Deadline is a configurable reference, not an ECU specification."
        ))
        layout.addLayout(controls)

        self.timing_table = self._table([
            "CAN ID", "Frames", "Mean (ms)", "Median (ms)",
            "Jitter σ (ms)", "Min (ms)", "Max (ms)",
            "Deadline violations"
        ])
        layout.addWidget(self.timing_table)
        self.tabs.addTab(page, QIcon(str(Path(__file__).resolve().parent.parent / "assets" / "icons" / "timing_pro.svg")), "Timing Pro")

    def _build_topology_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        note = QLabel(
            "Observed temporal relationships between CAN IDs. "
            "These correlations do not establish physical ECU wiring."
        )
        note.setWordWrap(True)
        layout.addWidget(note)

        self.topology_table = self._table([
            "Previous ID", "Next ID", "Transitions",
            "Mean separation (ms)", "Relationship"
        ])
        layout.addWidget(self.topology_table)
        self.tabs.addTab(page, QIcon(str(Path(__file__).resolve().parent.parent / "assets" / "icons" / "topology.svg")), "Topology")

    def _build_report_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)

        layout.addWidget(QLabel(
            "Export the current V2 analysis, including timing, "
            "baseline, bit variation, bus-load history and topology."
        ))

        json_button = QPushButton("Export Advanced JSON Report")
        json_button.setProperty("canRole", "primary")
        json_button.clicked.connect(
            lambda: self._export_report("json")
        )
        layout.addWidget(json_button)

        html_button = QPushButton("Export Advanced HTML Report")
        html_button.setProperty("canRole", "success")
        html_button.clicked.connect(
            lambda: self._export_report("html")
        )
        layout.addWidget(html_button)

        self.report_status = QLabel("No report exported yet")
        self.report_status.setProperty("canStatus", "info")
        self.report_status.setWordWrap(True)
        layout.addWidget(self.report_status)
        layout.addStretch()
        self.report_status.setFont(QFont("Menlo", 14))
        self.report_status.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px; "
            "padding: 6px 12px;"
        )
        self.tabs.addTab(page, QIcon(str(Path(__file__).resolve().parent.parent / "assets" / "icons" / "advanced_report.svg")), "Advanced Report")

    def set_manager(self, manager):
        self.manager = manager
        if manager is None:
            return

        self.fd_enabled = bool(
            getattr(manager, "can_fd_enabled", False)
        )
        config = getattr(manager, "_connection_config", None) or {}
        self.data_bitrate = config.get("data_bitrate")

        value = getattr(manager, "bitrate", None)
        if value:
            self.bitrate = int(value)
            self.bitrate_input.blockSignals(True)
            self.bitrate_input.setValue(self.bitrate)
            self.bitrate_input.blockSignals(False)
        else:
            self.bitrate = None
            self.bitrate_input.setValue(0)

        self._update_load_label()

    def _bitrate_changed(self, value):
        self.bitrate = int(value) if value > 0 else None
        self._update_load_label()

    def _update_load_label(self):
        if not self.bitrate:
            self.load_label.setText("BITRATE UNKNOWN")
            self.load_note.setText(
                "Set the nominal bitrate to calculate estimated "
                "bus load. No percentage is fabricated."
            )
            return

        bits = sum(item[1] for item in self.live_window)
        load = bits / float(self.bitrate) * 100.0
        self.load_label.setText(
            f"ESTIMATED BUS LOAD: {load:.2f}%"
        )
        self.load_note.setText(
            f"Nominal bitrate: {self.bitrate:,} bit/s. "
            "This is an estimate using approximate frame length "
            "and stuffing allowance, not a physical-layer measurement."
        )

    def _load_baseline(self):
        try:
            if self.baseline_path.exists():
                self.baseline = json.loads(
                    self.baseline_path.read_text(encoding="utf-8")
                )
        except Exception:
            self.baseline = {}

    def _save_baseline(self):
        self.baseline_path.parent.mkdir(
            parents=True, exist_ok=True
        )
        payload = {}

        for key, state in self.baseline_samples.items():
            payload[key] = {
                "count": state["count"],
                "dlcs": dict(state["dlcs"]),
                "intervals": state["intervals"][-2000:],
                "bytes": [
                    dict(counter) for counter in state["bytes"]
                ],
            }

        self.baseline = payload
        self.baseline_path.write_text(
            json.dumps(payload, indent=2),
            encoding="utf-8"
        )

    def _toggle_learning(self):
        if not self.learning:
            self.learning = True
            self.baseline_samples.clear()
            self.learn_button.setText("Stop/Save Baseline")
            self.learn_status.setText("Learning live traffic...")
        else:
            self.learning = False
            self._save_baseline()
            self.learn_button.setText("Start Baseline Learning")
            self.learn_status.setText(
                f"Saved baseline for {len(self.baseline)} CAN IDs"
            )
            self._refresh_tables()

    def _reset_baseline(self):
        self.learning = False
        self.baseline_samples.clear()
        self.baseline.clear()

        if self.baseline_path.exists():
            self.baseline_path.unlink()

        self.learn_button.setText("Start Baseline Learning")
        self.learn_status.setText("Baseline reset")
        self._refresh_tables()

    def _baseline_status(self, key, state):
        baseline = self.baseline.get(key)
        if not baseline:
            return "NOT LEARNED"

        baseline_dlcs = {
            int(k) for k in baseline.get("dlcs", {})
        }
        live_dlcs = set(state["dlcs"])

        if live_dlcs - baseline_dlcs:
            return "DLC DEVIATION"

        base_intervals = baseline.get("intervals", [])
        live_intervals = list(state["intervals"])

        if len(base_intervals) >= 5 and len(live_intervals) >= 5:
            base_mean = statistics.mean(base_intervals)
            live_mean = statistics.mean(live_intervals)
            if base_mean > 0 and abs(live_mean - base_mean) / base_mean > 0.5:
                return "TIMING DEVIATION"

        return "NORMAL"

    def observe_message(self, message, live=True):
        if not live:
            return

        try:
            timestamp = float(message.timestamp)
            if not math.isfinite(timestamp):
                timestamp = time.monotonic()
        except Exception:
            timestamp = time.monotonic()

        key = self._key(message)
        state = self.ids[key]
        payload = bytes(message.data or b"")
        dlc = int(getattr(message, "dlc", len(payload)))

        state["count"] += 1
        state["dlcs"][dlc] += 1
        state["estimated_bits"] += self._frame_bits(message)

        interval = None
        if state["last"] is not None:
            interval = (timestamp - state["last"]) * 1000.0
            if 0 < interval < 600000:
                state["intervals"].append(interval)
        state["last"] = timestamp

        for byte_index, byte in enumerate(payload[:64]):
            state["bytes"][byte_index][byte] += 1
            for bit_index in range(8):
                if byte & (1 << bit_index):
                    state["ones"][byte_index * 8 + bit_index] += 1

        state["bit_samples"] += 1

        if self.learning:
            sample = self.baseline_samples[key]
            sample["count"] += 1
            sample["dlcs"][dlc] += 1
            if interval is not None and 0 < interval < 600000:
                sample["intervals"].append(interval)
            for byte_index, byte in enumerate(payload[:64]):
                sample["bytes"][byte_index][byte] += 1

        if self.previous_global is not None:
            previous_key, previous_time = self.previous_global
            separation = (timestamp - previous_time) * 1000.0
            if previous_key != key and 0 <= separation <= 1000:
                pair = (previous_key, key)
                self.transitions[pair] += 1
                self.transition_intervals[pair].append(separation)

        self.previous_global = (key, timestamp)

        bits = self._frame_bits(message)
        self.live_window.append((timestamp, bits))

        cutoff = timestamp - 1.0
        while self.live_window and self.live_window[0][0] < cutoff:
            self.live_window.popleft()

        self.frame_count += 1

        now = time.monotonic()
        if now - self.last_refresh >= 0.5:
            self.last_refresh = now
            self._refresh_tables()

    def _refresh_tables(self):
        bus_rows = []
        bit_rows = []
        timing_rows = []
        baseline_rows = []

        deadline = self.deadline_input.value()

        for key, state in sorted(self.ids.items()):
            intervals = list(state["intervals"])
            mean = statistics.mean(intervals) if intervals else None
            fps = 1000.0 / mean if mean and mean > 0 else 0.0

            bus_rows.append((
                key, state["count"], state["estimated_bits"],
                f"{fps:.2f}",
                f"{mean:.2f}" if mean is not None else "—"
            ))

            samples = state["bit_samples"]
            zero = one = variable = 0
            mask = 0

            for bit, ones in enumerate(state["ones"]):
                if ones == 0:
                    zero += 1
                elif ones == samples:
                    one += 1
                else:
                    variable += 1
                    mask |= 1 << bit

            bit_rows.append((
                key, samples, zero, one, variable,
                f"0x{mask:016X}"
            ))

            if intervals:
                mean = statistics.mean(intervals)
                jitter = (
                    statistics.pstdev(intervals)
                    if len(intervals) > 1 else 0.0
                )
                violations = sum(x > deadline for x in intervals)

                timing_rows.append((
                    key, state["count"],
                    f"{mean:.3f}",
                    f"{statistics.median(intervals):.3f}",
                    f"{jitter:.3f}",
                    f"{min(intervals):.3f}",
                    f"{max(intervals):.3f}",
                    violations
                ))

            baseline = self.baseline.get(key, {})
            baseline_rows.append((
                key,
                state["count"],
                baseline.get("count", 0),
                sorted(state["dlcs"].keys()),
                sorted(int(x) for x in baseline.get("dlcs", {})),
                self._baseline_status(key, state)
            ))

        self._fill(self.bus_table, bus_rows)
        self._fill(self.bits_table, bit_rows)
        self._fill(self.timing_table, timing_rows)
        self._fill(self.baseline_table, baseline_rows)

        topology_rows = []
        for (source, target), count in self.transitions.most_common(150):
            values = list(self.transition_intervals[(source, target)])
            average = statistics.mean(values) if values else 0
            topology_rows.append((
                source, target, count, f"{average:.2f}",
                "Temporal association"
            ))

        self._fill(self.topology_table, topology_rows)

        self._update_load_label()

        if self.bitrate:
            load = (
                sum(bits for _, bits in self.live_window)
                / self.bitrate * 100.0
            )
            self.load_history.append((time.time(), load))

        self.traffic_history.append(
            (time.time(), self.frame_count)
        )

        if self.learning:
            count = sum(
                x["count"] for x in self.baseline_samples.values()
            )
            self.learn_status.setText(
                f"Learning: {count} frames, "
                f"{len(self.baseline_samples)} IDs"
            )

    def _report_data(self):
        ids = {}

        for key, state in self.ids.items():
            values = list(state["intervals"])
            ids[key] = {
                "frames": state["count"],
                "estimated_bits": state["estimated_bits"],
                "dlcs": dict(state["dlcs"]),
                "mean_interval_ms": (
                    statistics.mean(values) if values else None
                ),
                "median_interval_ms": (
                    statistics.median(values) if values else None
                ),
                "jitter_stddev_ms": (
                    statistics.pstdev(values)
                    if len(values) > 1 else None
                ),
                "min_interval_ms": min(values) if values else None,
                "max_interval_ms": max(values) if values else None,
                "baseline_status": self._baseline_status(key, state),
                "variable_bit_positions": [
                    i for i in range(64)
                    if 0 < state["ones"][i] < state["bit_samples"]
                ],
            }

        topology = []
        for (source, target), count in self.transitions.most_common(300):
            values = list(self.transition_intervals[(source, target)])
            topology.append({
                "source": source,
                "target": target,
                "transitions": count,
                "mean_separation_ms": (
                    statistics.mean(values) if values else None
                ),
            })

        return {
            "generated_at": datetime.now().astimezone().isoformat(),
            "nominal_bitrate": self.bitrate,
            "data_bitrate": self.data_bitrate,
            "can_fd_enabled": self.fd_enabled,
            "bus_load_method": (
                "Approximate frame length with stuffing allowance"
            ),
            "bus_load_is_exact": False,
            "total_frames": self.frame_count,
            "baseline_ids": len(self.baseline),
            "learning_active": self.learning,
            "can_ids": ids,
            "observed_topology": topology,
            "bus_load_history": list(self.load_history),
            "traffic_history": list(self.traffic_history),
        }

    @staticmethod
    def _graph(points, title):
        if not points:
            return f"<h3>{html.escape(title)}</h3><p>No samples</p>"

        values = [float(x[1]) for x in points]
        maximum = max(values) or 1.0
        width, height = 760, 180
        coords = []

        for index, value in enumerate(values):
            x = 10 + index * (width - 20) / max(1, len(values) - 1)
            y = height - 10 - value / maximum * (height - 25)
            coords.append(f"{x:.1f},{y:.1f}")

        return (
            f"<h3>{html.escape(title)}</h3>"
            f'<svg viewBox="0 0 {width} {height}" '
            'style="width:100%;background:#101827">'
            f'<polyline points="{" ".join(coords)}" '
            'fill="none" stroke="#20bfe0" stroke-width="2"/>'
            '</svg>'
        )

    def _export_report(self, fmt):
        extension = "json" if fmt == "json" else "html"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export CAN Analytics Report",
            f"can_analytics_report.{extension}",
            "JSON (*.json)" if fmt == "json" else "HTML (*.html)"
        )
        if not path:
            return

        data = self._report_data()

        try:
            if fmt == "json":
                Path(path).write_text(
                    json.dumps(data, indent=2, default=str),
                    encoding="utf-8"
                )
            else:
                rows = []
                for key, item in data["can_ids"].items():
                    rows.append(
                        "<tr>"
                        f"<td>{html.escape(key)}</td>"
                        f"<td>{item['frames']}</td>"
                        f"<td>{item['estimated_bits']}</td>"
                        f"<td>{html.escape(str(item['mean_interval_ms']))}</td>"
                        f"<td>{html.escape(item['baseline_status'])}</td>"
                        "</tr>"
                    )

                topology_rows = []
                for item in data["observed_topology"]:
                    topology_rows.append(
                        "<tr>"
                        f"<td>{html.escape(item['source'])}</td>"
                        f"<td>{html.escape(item['target'])}</td>"
                        f"<td>{item['transitions']}</td>"
                        f"<td>{html.escape(str(item['mean_separation_ms']))}</td>"
                        "</tr>"
                    )

                report = f"""<!doctype html>
<html><head><meta charset="utf-8">
<title>CAN Analytics Report</title>
<style>
body{{font-family:Arial;background:#111827;color:#e5e7eb;padding:24px}}
table{{border-collapse:collapse;width:100%;margin:16px 0}}
td,th{{border:1px solid #374151;padding:8px;text-align:left}}
th{{background:#1f2937}}
</style></head><body>
<h1>CAN Analytics — Advanced Report</h1>
<p>Generated: {html.escape(data['generated_at'])}</p>
<p>Total frames: {data['total_frames']}</p>
<p>Nominal bitrate: {data['nominal_bitrate'] or 'UNKNOWN'}</p>
<p>Bus load is estimated, not an exact physical-layer measurement.</p>
{self._graph(data['bus_load_history'], 'Estimated bus load history')}
{self._graph(data['traffic_history'], 'Cumulative traffic history')}
<h2>CAN ID analysis</h2>
<table><tr><th>ID</th><th>Frames</th><th>Estimated bits</th>
<th>Mean interval ms</th><th>Baseline</th></tr>
{''.join(rows)}</table>
<h2>Observed communication relationships</h2>
<table><tr><th>Source</th><th>Next</th><th>Transitions</th>
<th>Mean separation (ms)</th></tr>
{''.join(topology_rows)}</table>
<p>Topology describes temporal associations, not verified physical ECU
connections. Timing and load values are based on received frames.</p>
</body></html>"""

                Path(path).write_text(report, encoding="utf-8")

            self.report_status.setText(f"Exported: {path}")
            message_box = QMessageBox(self)
            message_box.setIcon(QMessageBox.Icon.Information)
            message_box.setWindowTitle("CAN Analytics")
            message_box.setText("Report exported successfully.")
            message_box.setFont(QFont("Menlo", 14))
            message_box.setStyleSheet(
                "QLabel { font-family: Menlo, monospace; font-size: 14px; "
                "padding: 8px; }"
                "QPushButton { min-width: 90px; min-height: 30px; "
                "padding: 4px 12px; }"
            )
            message_box.exec()
        except Exception as error:
            QMessageBox.critical(
                self, "Export Error", str(error)
            )
