import json
import time
import hashlib
import html
from pathlib import Path
from collections import defaultdict, Counter, deque

import can
from can_module.compact_tables import fit_compact_table

from PySide6.QtCore import Qt, QTimer, QThread, Signal
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QLabel,
    QAbstractScrollArea,
        QPushButton, QTableWidget, QTableWidgetItem, QTabWidget,
    QFileDialog, QMessageBox, QHeaderView
)


class CANSessionCompareWorker(QThread):
    completed = Signal(dict)
    failed = Signal(str)

    def __init__(self, file_a, file_b, parent=None):
        super().__init__(parent)
        self.file_a = file_a
        self.file_b = file_b

    @staticmethod
    def read_log(filename):
        counts = Counter()
        payloads = Counter()
        intervals = defaultdict(list)
        previous = {}
        total = 0

        reader = can.LogReader(filename)
        try:
            for msg in reader:
                total += 1
                key = (int(msg.arbitration_id), bool(msg.is_extended_id))
                data = bytes(msg.data).hex()
                counts[key] += 1
                payloads[(key, data)] += 1

                timestamp = float(msg.timestamp or 0)
                if key in previous and timestamp >= previous[key]:
                    intervals[key].append(timestamp - previous[key])
                previous[key] = timestamp
        finally:
            reader.stop()

        return {
            "total": total,
            "counts": counts,
            "payloads": payloads,
            "intervals": intervals,
        }

    def run(self):
        try:
            a = self.read_log(self.file_a)
            b = self.read_log(self.file_b)

            ids_a = set(a["counts"])
            ids_b = set(b["counts"])

            rows = []
            for key in sorted(ids_a | ids_b):
                ca = a["counts"].get(key, 0)
                cb = b["counts"].get(key, 0)
                rows.append({
                    "id": key[0],
                    "extended": key[1],
                    "count_a": ca,
                    "count_b": cb,
                    "difference": cb - ca,
                    "status": (
                        "MISSING IN B" if key not in ids_b else
                        "NEW IN B" if key not in ids_a else
                        "COUNT CHANGED" if ca != cb else "COUNT SAME"
                    ),
                })

            payload_keys = set(a["payloads"]) | set(b["payloads"])
            payload_changes = []
            for key in payload_keys:
                va = a["payloads"].get(key, 0)
                vb = b["payloads"].get(key, 0)
                if va != vb:
                    payload_changes.append({
                        "id": key[0][0],
                        "payload": key[1],
                        "count_a": va,
                        "count_b": vb,
                    })

            self.completed.emit({
                "total_a": a["total"],
                "total_b": b["total"],
                "rows": rows,
                "payload_changes": payload_changes[:1000],
                "missing_in_b": len(ids_a - ids_b),
                "new_in_b": len(ids_b - ids_a),
            })
        except Exception as exc:
            self.failed.emit(str(exc))


class CANIntelligencePanel(QWidget):
    """Analiză suplimentară CAN; nu înlocuiește Dashboard-ul existent."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.owner = parent

        self.signal_previous = {}
        self.signal_changes = deque(maxlen=2000)
        self.payload_counts = defaultdict(Counter)
        self.id_profiles = {}
        self.last_id_time = {}
        self.anomaly_rows = []
        self.compare_worker = None
        self.last_comparison = None
        self.total_frames = 0
        self.live_frames = 0
        self.playback_frames = 0

        self._build_ui()

        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(1000)
        self.refresh_timer.timeout.connect(self.refresh_anomalies)
        self.refresh_timer.start()

        self.compact_timer = QTimer(self)
        self.compact_timer.setInterval(300)
        self.compact_timer.timeout.connect(self._fit_intelligence_tables)
        self._fit_intelligence_tables()
        self.compact_timer.start()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(2)
        group = QGroupBox("  CAN INTELLIGENCE  ")
        group.setStyleSheet("QGroupBox::title { font-family: Arial; font-size: 14px; font-weight: 700; }")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(8, 5, 8, 5)
        layout.setSpacing(3)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.status_label = QLabel("Waiting for CAN traffic")
        self.status_label.setProperty("canStatus", "info")
        self.compare_button = QPushButton("Compare Sessions")
        self.compare_button.setProperty("canRole", "primary")
        self.report_button = QPushButton("Export Diagnostic Report")
        self.report_button.setProperty("canRole", "success")
        self.reset_button = QPushButton("Reset Analysis")
        self.reset_button.setProperty("canRole", "danger")

        toolbar.addWidget(self.status_label, 1)
        toolbar.addWidget(self.compare_button)
        toolbar.addWidget(self.report_button)
        toolbar.addWidget(self.reset_button)
        layout.addLayout(toolbar)

        self.tabs = QTabWidget()

        self.signal_table = self._make_table(
            ["TIME", "CAN ID", "SIGNAL", "PREVIOUS", "CURRENT", "UNIT"]
        )
        self.fingerprint_table = self._make_table(
            ["CAN ID", "PAYLOAD FINGERPRINT", "DLC", "OCCURRENCES"]
        )
        self.profile_table = self._make_table(
            ["CAN ID", "FRAMES", "DLC VALUES", "BYTE VARIATION", "AVG INTERVAL"]
        )

        for table in (self.fingerprint_table, self.profile_table):
            table.horizontalHeader().setSectionResizeMode(
                QHeaderView.ResizeMode.Stretch
            )
            table.horizontalHeader().setStretchLastSection(False)
        self.anomaly_table = self._make_table(
            ["TIME", "CAN ID", "TYPE", "SEVERITY", "STATUS", "DETAILS"]
        )
        self.anomaly_table.setWordWrap(False)
        self.anomaly_table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.anomaly_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.comparison_table = self._make_table(
            ["CAN ID", "SESSION A", "SESSION B", "DIFFERENCE", "STATUS"]
        )

        icon_dir = Path(__file__).resolve().parents[1] / "assets" / "icons"
        self.tabs.addTab(
            self.signal_table, QIcon(str(icon_dir / "signal_changes.svg")),
            "Signal Changes"
        )
        self.tabs.addTab(
            self.fingerprint_table, QIcon(str(icon_dir / "payload_fingerprints.svg")),
            "Payload Fingerprints"
        )
        self.tabs.addTab(
            self.profile_table, QIcon(str(icon_dir / "id_profiles.svg")),
            "ID Profiles"
        )
        self.tabs.addTab(
            self.anomaly_table, QIcon(str(icon_dir / "anomaly_timeline.svg")),
            "Anomaly Timeline"
        )
        self.tabs.addTab(
            self.comparison_table, QIcon(str(icon_dir / "session_comparison.svg")),
            "Session Comparison"
        )

        self.tabs.setMinimumHeight(0)
        self.tabs.setSizePolicy(
            self.tabs.sizePolicy().Policy.Expanding,
            self.tabs.sizePolicy().Policy.Maximum
        )
        group.setMinimumHeight(0)
        group.setSizePolicy(
            group.sizePolicy().Policy.Expanding,
            group.sizePolicy().Policy.Maximum
        )
        layout.addWidget(self.tabs)
        root.addWidget(group)

        self.compare_button.clicked.connect(self.compare_sessions)
        self.report_button.clicked.connect(self.export_report)
        self.reset_button.clicked.connect(self.reset_analysis)

    def _fit_intelligence_tables(self):
        tables = (
            self.signal_table,
            self.fingerprint_table,
            self.profile_table,
            self.anomaly_table,
            self.comparison_table,
        )
        for table in tables:
            fit_compact_table(
                table,
                max_height=185,
                min_height=54,
                row_height=23,
            )

    @staticmethod
    def _sort_table_column(table, column):
        header = table.horizontalHeader()
        current_section = header.sortIndicatorSection()
        current_order = header.sortIndicatorOrder()

        if current_section == column:
            order = (
                Qt.SortOrder.DescendingOrder
                if current_order == Qt.SortOrder.AscendingOrder
                else Qt.SortOrder.AscendingOrder
            )
        else:
            order = Qt.SortOrder.AscendingOrder

        header.setSortIndicator(column, order)
        table.sortItems(column, order)

    @staticmethod
    def _make_table(headers):
        table = QTableWidget(0, len(headers))
        table.setStyleSheet("font-family: Menlo, monospace; font-size: 14px;")
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(26)
        table.setMinimumHeight(54)
        table.setMaximumHeight(190)
        table.setSizeAdjustPolicy(
            QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored
        )
        table.setSizePolicy(
            table.sizePolicy().Policy.Expanding,
            table.sizePolicy().Policy.Preferred
        )
        table.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        header = table.horizontalHeader()
        header.setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )
        header.setStretchLastSection(True)
        header.setSortIndicatorShown(True)
        header.sectionClicked.connect(
            lambda column, target=table:
                CANIntelligencePanel._sort_table_column(target, column)
        )
        table.setSortingEnabled(False)
        return table

    @staticmethod
    def _put(table, values, color=None):
        row = table.rowCount()
        table.insertRow(row)
        for col, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter
            )
            if color:
                item.setForeground(QColor(color))
            table.setItem(row, col, item)

    @staticmethod
    def _can_id(message):
        return (
            int(message.arbitration_id),
            bool(message.is_extended_id),
        )

    @staticmethod
    def _id_text(key):
        return f"0x{key[0]:08X}" + (" EXT" if key[1] else "")


    def _periodicity_metrics(self, profile, min_samples=8):
        """Calculează periodicitatea CAN pe baza intervalelor dintre cadre."""
        import math
        from statistics import median

        if isinstance(profile, dict):
            raw_intervals = profile.get("intervals", ())
        else:
            raw_intervals = getattr(profile, "intervals", ())

        intervals = []
        for value in raw_intervals:
            try:
                value = float(value)
            except (TypeError, ValueError):
                continue
            if math.isfinite(value) and value > 0:
                intervals.append(value)

        count = len(intervals)
        if count < min_samples:
            return {
                "classification": "INSUFFICIENT DATA",
                "period": None,
                "jitter": None,
                "stability": None,
                "samples": count,
            }

        period = median(intervals)
        deviations = [abs(value - period) for value in intervals]
        jitter = median(deviations)
        tolerance = period * 0.10
        stable_count = sum(
            1 for value in intervals
            if abs(value - period) <= tolerance
        )
        stability = 100.0 * stable_count / count

        classification = (
            "PERIODIC" if stability >= 90.0 else "UNSTABLE"
        )

        return {
            "classification": classification,
            "period": period,
            "jitter": jitter,
            "stability": stability,
            "samples": count,
        }
    def observe_message(self, message, database=None, live=True):
        self.total_frames += 1
        if live:
            self.live_frames += 1
        else:
            self.playback_frames += 1

        key = self._can_id(message)
        data = bytes(message.data)
        timestamp = float(message.timestamp or time.time())
        payload = data.hex().upper()
        fingerprint = hashlib.sha256(
            bytes([len(data)]) + data
        ).hexdigest()[:16]

        # Payload fingerprinting
        self.payload_counts[key][fingerprint] += 1
        count = self.payload_counts[key][fingerprint]

        if count == 1 or count % 100 == 0:
            self._put(
                self.fingerprint_table,
                [
                    self._id_text(key), fingerprint,
                    len(data), count
                ],
            )

        # CAN ID behaviour profile
        profile = self.id_profiles.setdefault(key, {
            "count": 0,
            "dlcs": set(),
            "bytes": [set() for _ in range(64)],
            "intervals": deque(maxlen=500),
            "last": None,
        })
        profile["count"] += 1
        profile["dlcs"].add(len(data))

        for index, value in enumerate(data[:64]):
            profile["bytes"][index].add(value)

        previous_time = profile["last"]
        if previous_time is not None and timestamp >= previous_time:
            profile["intervals"].append(timestamp - previous_time)
        profile["last"] = timestamp

        self.last_id_time[key] = timestamp

        if profile["count"] == 1 or profile["count"] % 25 == 0:
            varied = sum(1 for values in profile["bytes"] if len(values) > 1)
            intervals = list(profile["intervals"])
            avg = (
                f"{sum(intervals) / len(intervals) * 1000:.2f} ms"
                if intervals else "—"
            )
            self._upsert_profile(
                key, profile, varied, avg
            )

        # DBC signal change detection
        if database is not None:
            try:
                definition = database.get_message_by_frame_id(
                    int(message.arbitration_id)
                )
                if (
                    definition is not None
                    and bool(definition.is_extended_frame)
                    == bool(message.is_extended_id)
                ):
                    decoded = definition.decode(
                        data, decode_choices=False, scaling=True
                    )
                    for name, value in decoded.items():
                        signal_key = (key, name)
                        old = self.signal_previous.get(signal_key)
                        self.signal_previous[signal_key] = value

                        if old is not None and old != value:
                            unit = ""
                            try:
                                signal_def = next(
                                    s for s in definition.signals
                                    if s.name == name
                                )
                                unit = signal_def.unit or ""
                            except Exception:
                                pass

                            event = {
                                "time": time.strftime(
                                    "%H:%M:%S", time.localtime(timestamp)
                                ),
                                "id": key[0],
                                "extended": key[1],
                                "signal": name,
                                "previous": old,
                                "current": value,
                                "unit": unit,
                            }
                            self.signal_changes.append(event)
                            self._put(
                                self.signal_table,
                                [
                                    event["time"], self._id_text(key),
                                    name, old, value, unit
                                ],
                                "#E5A33D",
                            )
            except Exception:
                pass

        if self.total_frames % 100 == 0:
            self.status_label.setText(
                f"Frames: {self.total_frames} | "
                f"Live: {self.live_frames} | "
                f"Playback: {self.playback_frames} | "
                f"IDs: {len(self.id_profiles)}"
            )

    def _upsert_profile(self, key, profile, varied, avg):
        row = -1
        target = self._id_text(key)
        for index in range(self.profile_table.rowCount()):
            item = self.profile_table.item(index, 0)
            if item and item.text() == target:
                row = index
                break

        values = [
            target, profile["count"],
            ", ".join(str(x) for x in sorted(profile["dlcs"])),
            varied, avg
        ]

        if row < 0:
            row = self.profile_table.rowCount()
            self.profile_table.insertRow(row)

        for col, value in enumerate(values):
            item = QTableWidgetItem(str(value))
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter
            )
            self.profile_table.setItem(row, col, item)

    def refresh_anomalies(self):
        anomalies = getattr(self.owner, "_can_anomalies", {})
        signature = tuple(
            (
                str(k), v.get("type"), v.get("severity"),
                v.get("status"), v.get("details"), v.get("detected")
            )
            for k, v in anomalies.items()
        )

        if signature == getattr(self, "_anomaly_signature", None):
            return

        self._anomaly_signature = signature
        self.anomaly_table.setRowCount(0)

        for anomaly in anomalies.values():
            key = anomaly.get("key", (0, False))
            self._put(
                self.anomaly_table,
                [
                    anomaly.get("detected", ""),
                    self._id_text(key),
                    anomaly.get("type", ""),
                    anomaly.get("severity", ""),
                    anomaly.get("status", ""),
                    anomaly.get("details", ""),
                ],
                "#E05D5D" if anomaly.get("severity") == "CRITICAL"
                else "#E5A33D",
            )
    def compare_sessions(self):
        if self.compare_worker and self.compare_worker.isRunning():
            return

        file_a, _ = QFileDialog.getOpenFileName(
            self, "Select session A", "", "CAN Logs (*.asc *.blf *.log)"
        )
        if not file_a:
            return

        file_b, _ = QFileDialog.getOpenFileName(
            self, "Select session B", "", "CAN Logs (*.asc *.blf *.log)"
        )
        if not file_b:
            return

        self.compare_button.setEnabled(False)
        self.status_label.setText("Comparing sessions in background...")

        worker = CANSessionCompareWorker(file_a, file_b, self)
        self.compare_worker = worker
        worker.completed.connect(self._comparison_done)
        worker.failed.connect(self._comparison_failed)
        worker.finished.connect(
            lambda: self.compare_button.setEnabled(True)
        )
        worker.start()

    def _comparison_done(self, result):
        self.last_comparison = result
        self.comparison_table.setRowCount(0)

        for row in result["rows"]:
            self._put(
                self.comparison_table,
                [
                    f"0x{row['id']:08X}",
                    row["count_a"],
                    row["count_b"],
                    row["difference"],
                    row["status"],
                ],
                "#E05D5D" if row["status"] == "MISSING IN B"
                else "#E5A33D" if row["status"] != "COUNT SAME"
                else None,
            )

        self.status_label.setText(
            f"Comparison complete: {result['total_a']} vs "
            f"{result['total_b']} frames; "
            f"{len(result['payload_changes'])} payload count changes."
        )

    def _comparison_failed(self, error):
        QMessageBox.critical(
            self, "Session comparison failed", error
        )
        self.status_label.setText("Comparison failed.")

    def _report_data(self):
        owner = self.owner
        anomalies = getattr(owner, "_can_anomalies", {})
        stats = getattr(owner, "_can_statistics", {})

        return {
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "summary": {
                "total_frames": self.total_frames,
                "live_frames": self.live_frames,
                "playback_frames": self.playback_frames,
                "profiled_can_ids": len(self.id_profiles),
                "signal_changes": len(self.signal_changes),
            },
            "signal_changes": list(self.signal_changes),
            "payload_fingerprints": {
                self._id_text(key): dict(counter)
                for key, counter in self.payload_counts.items()
            },
            "id_profiles": {
                self._id_text(key): {
                    "frames": value["count"],
                    "dlcs": sorted(value["dlcs"]),
                    "byte_variation": [
                        i for i, values in enumerate(value["bytes"])
                        if len(values) > 1
                    ],
                    "average_interval_seconds": (
                        sum(value["intervals"]) / len(value["intervals"])
                        if value["intervals"] else None
                    ),
                }
                for key, value in self.id_profiles.items()
            },
            "anomalies": [
                {
                    "type": a.get("type"),
                    "severity": a.get("severity"),
                    "status": a.get("status"),
                    "details": a.get("details"),
                    "detected": a.get("detected"),
                    "can_id": self._id_text(a.get("key", (0, False))),
                }
                for a in anomalies.values()
            ],
            "existing_can_statistics": {
                self._id_text(key): {
                    "count": value.get("count", 0),
                    "last_seen": value.get("last_seen"),
                }
                for key, value in stats.items()
            },
            "session_comparison": self.last_comparison,
        }

    def export_report(self):
        filename, selected = QFileDialog.getSaveFileName(
            self,
            "Export CAN diagnostic report",
            "can_diagnostic_report.html",
            "HTML Report (*.html);;JSON Report (*.json)",
        )
        if not filename:
            return

        data = self._report_data()
        path = Path(filename)

        try:
            if path.suffix.lower() == ".json":
                path.write_text(
                    json.dumps(data, indent=2, default=str),
                    encoding="utf-8",
                )
            else:
                encoded = json.dumps(
                    data, indent=2, default=str
                )
                page = (
                    "<!doctype html><html><head><meta charset='utf-8'>"
                    "<title>CAN Diagnostic Report</title>"
                    "<style>body{font-family:Arial;margin:30px}"
                    "pre{white-space:pre-wrap;background:#f3f4f6;"
                    "padding:18px;border-radius:8px}</style></head>"
                    "<body><h1>CAN Diagnostic Report</h1>"
                    "<p>Generated: "
                    + html.escape(data["generated_at"])
                    + "</p><pre>"
                    + html.escape(encoded)
                    + "</pre></body></html>"
                )
                path.write_text(page, encoding="utf-8")

            QMessageBox.information(
                self, "Report exported",
                f"Report saved:\n{path}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Export error", str(exc))

    def reset_analysis(self):
        answer = QMessageBox.question(
            self, "Reset CAN Intelligence",
            "Clear collected Intelligence data?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self.signal_previous.clear()
        self.signal_changes.clear()
        self.payload_counts.clear()
        self.id_profiles.clear()
        self.last_id_time.clear()
        self.total_frames = 0
        self.live_frames = 0
        self.playback_frames = 0
        self.last_comparison = None

        for table in (
            self.signal_table,
            self.fingerprint_table,
            self.profile_table,
            self.comparison_table,
        ):
            table.setRowCount(0)

        self._anomaly_signature = None
        self.refresh_anomalies()
        self.status_label.setText("Analysis reset.")
