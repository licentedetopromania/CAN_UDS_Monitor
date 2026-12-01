"""DBC validation and live CAN test scenarios for CAN Monitor."""

import math
from pathlib import Path
import time
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QLabel,
    QPushButton, QLineEdit, QTableWidget, QTableWidgetItem,
    QHeaderView, QPlainTextEdit, QTextEdit, QMessageBox, QFileDialog
)


class CANMonitorToolsPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.database = None
        self.theme_colors = None
        self.steps = []
        self.running = False
        self.current_step = 0
        self.deadline = None
        self.test_started = None
        self.test_started_at = None
        self.test_events = []
        self.last_test_result = None

        # CAN TEST CAMPAIGN MANAGER
        self.campaign_scenarios = []
        self.campaign_results = []
        self.campaign_running = False
        self.campaign_index = 0
        self._manual_steps = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 8, 0, 8)
        root.setSpacing(10)

        # DBC QUALITY VALIDATOR
        dbc_group = QGroupBox()
        dbc_group.setStyleSheet(
            "QGroupBox::title { font-family: Arial; font-size: 14px; font-weight: 700; }"
        )
        dbc_layout = QVBoxLayout(dbc_group)
        self._add_section_header(dbc_layout, "DBC QUALITY VALIDATOR", "dbc_validator")

        dbc_toolbar = QHBoxLayout()
        self.dbc_status = QLabel("No DBC loaded")
        self.dbc_status.setProperty("canStatus", "info")
        self.upload_dbc_button = QPushButton("Upload DBC")
        self.upload_dbc_button.setProperty("canRole", "primary")
        self.validate_button = QPushButton("Validate DBC")
        self.validate_button.setProperty("canRole", "success")
        self.validate_button.setEnabled(False)
        dbc_toolbar.addWidget(self.dbc_status, 1)
        dbc_toolbar.addWidget(self.upload_dbc_button)
        dbc_toolbar.addWidget(self.validate_button)
        dbc_layout.addLayout(dbc_toolbar)

        self.dbc_report = QTextEdit()
        self.dbc_report.setReadOnly(True)
        self.dbc_report.setStyleSheet(
            "font-family: Menlo, monospace;"
            "font-size: 14px;"
            "background-color: transparent;"
        )
        self.dbc_report.setMinimumHeight(240)
        self.dbc_report.setMaximumHeight(420)
        self.dbc_report.setPlaceholderText(
            "DBC validation results will appear here."
        )
        dbc_layout.addWidget(self.dbc_report)
        root.addWidget(dbc_group)

        self.validate_button.clicked.connect(self.validate_dbc)
        self.upload_dbc_button.clicked.connect(self._request_dbc_upload)

        # TEST SCENARIO MANAGER
        scenario_group = QGroupBox()
        scenario_group.setStyleSheet(
            "QGroupBox::title { font-family: Arial; font-size: 14px; font-weight: 700; }"
        )
        scenario_layout = QVBoxLayout(scenario_group)
        self._add_section_header(scenario_layout, "CAN TEST SCENARIO MANAGER", "test_scenario")

        fields = QHBoxLayout()
        self.id_input = QLineEdit()
        self.id_input.setPlaceholderText("CAN ID (e.g. 0x123)")
        self.data_input = QLineEdit()
        self.data_input.setPlaceholderText("Expected DATA (optional: 01 02 FF)")
        self.delay_input = QLineEdit()
        self.delay_input.setPlaceholderText("Max delay ms")
        self.delay_input.setText("1000")

        for field in (self.id_input, self.data_input, self.delay_input):
            field.setStyleSheet("font-family: Menlo, monospace; font-size: 14px;")

        fields.addWidget(self.id_input, 1)
        fields.addWidget(self.data_input, 2)
        fields.addWidget(self.delay_input, 1)
        scenario_layout.addLayout(fields)

        buttons = QHBoxLayout()
        self.add_step_button = QPushButton("Add Step")
        self.remove_step_button = QPushButton("Remove Selected")
        self.start_button = QPushButton("Start Test")
        self.start_button.setProperty("canRole", "success")
        self.stop_button = QPushButton("Stop Test")
        self.stop_button.setProperty("canRole", "danger")
        self.stop_button.setEnabled(False)
        self.save_scenario_button = QPushButton("Save Scenario")
        self.load_scenario_button = QPushButton("Load Scenario")
        self.export_csv_button = QPushButton("Export CSV")
        self.export_csv_button.setProperty("canRole", "primary")
        self.export_html_button = QPushButton("Export HTML")
        self.export_html_button.setProperty("canRole", "success")

        for button in (
            self.add_step_button, self.remove_step_button,
            self.start_button, self.stop_button,
            self.save_scenario_button, self.load_scenario_button,
            self.export_csv_button, self.export_html_button
        ):
            buttons.addWidget(button)
        scenario_layout.addLayout(buttons)

        self.steps_table = QTableWidget(0, 4)
        self.steps_table.setStyleSheet("font-family: Menlo, monospace; font-size: 14px;")
        self.steps_table.setHorizontalHeaderLabels(
            ["STEP", "CAN ID", "EXPECTED DATA", "MAX DELAY"]
        )
        self.steps_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.steps_table.verticalHeader().setVisible(False)
        self.steps_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.steps_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.steps_table.setMaximumHeight(180)
        scenario_layout.addWidget(self.steps_table)

        self.test_status = QLabel("TEST: IDLE")
        self.test_status.setProperty("canStatus", "info")
        self.test_status.setStyleSheet("font-weight: 700; padding: 4px;")
        scenario_layout.addWidget(self.test_status)

        self.test_report = QPlainTextEdit()
        self.test_report.setReadOnly(True)
        self.test_report.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px;"
        )
        self.test_report.setMaximumHeight(120)
        self.test_report.setPlaceholderText(
            "Test execution results will appear here."
        )
        scenario_layout.addWidget(self.test_report)

        root.addWidget(scenario_group)

        # CAN TEST CAMPAIGN MANAGER
        campaign_group = QGroupBox()
        campaign_group.setStyleSheet(
            "QGroupBox::title { font-family: Arial; font-size: 14px; font-weight: 700; }"
        )
        campaign_layout = QVBoxLayout(campaign_group)
        self._add_section_header(campaign_layout, "CAN TEST CAMPAIGN MANAGER", "test_campaign")

        campaign_buttons = QHBoxLayout()
        self.campaign_add_button = QPushButton("Add Scenario")
        self.campaign_remove_button = QPushButton("Remove Selected")
        self.campaign_save_button = QPushButton("Save Campaign")
        self.campaign_load_button = QPushButton("Load Campaign")
        self.campaign_start_button = QPushButton("Start Campaign")
        self.campaign_start_button.setProperty("canRole", "success")
        self.campaign_stop_button = QPushButton("Stop Campaign")
        self.campaign_stop_button.setProperty("canRole", "danger")
        self.campaign_stop_button.setEnabled(False)

        for button in (
            self.campaign_add_button, self.campaign_remove_button,
            self.campaign_save_button, self.campaign_load_button,
            self.campaign_start_button, self.campaign_stop_button
        ):
            campaign_buttons.addWidget(button)
        campaign_layout.addLayout(campaign_buttons)

        campaign_export_buttons = QHBoxLayout()
        self.campaign_csv_button = QPushButton("Export Campaign CSV")
        self.campaign_html_button = QPushButton("Export Campaign HTML")
        campaign_export_buttons.addWidget(self.campaign_csv_button)
        campaign_export_buttons.addWidget(self.campaign_html_button)
        campaign_layout.addLayout(campaign_export_buttons)

        self.campaign_table = QTableWidget(0, 3)
        self.campaign_table.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px;"
        )
        self.campaign_table.setHorizontalHeaderLabels(
            ["ORDER", "SCENARIO", "STEPS"]
        )
        self.campaign_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.campaign_table.verticalHeader().setVisible(False)
        self.campaign_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.campaign_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.campaign_table.setMaximumHeight(150)
        campaign_layout.addWidget(self.campaign_table)

        self.campaign_status = QLabel("CAMPAIGN: IDLE")
        self.campaign_status.setProperty("canStatus", "info")
        self.campaign_status.setStyleSheet("font-weight: 700; padding: 4px;")
        campaign_layout.addWidget(self.campaign_status)

        self.campaign_report = QPlainTextEdit()
        self.campaign_report.setReadOnly(True)
        self.campaign_report.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px;"
        )
        self.campaign_report.setMaximumHeight(130)
        self.campaign_report.setPlaceholderText(
            "Campaign execution results will appear here."
        )
        campaign_layout.addWidget(self.campaign_report)

        root.addWidget(campaign_group)

        self.campaign_add_button.clicked.connect(self.add_campaign_scenario)
        self.campaign_remove_button.clicked.connect(self.remove_campaign_scenario)
        self.campaign_save_button.clicked.connect(self.save_campaign)
        self.campaign_load_button.clicked.connect(self.load_campaign)
        self.campaign_start_button.clicked.connect(self.start_campaign)
        self.campaign_stop_button.clicked.connect(self.stop_campaign)
        self.campaign_csv_button.clicked.connect(self.export_campaign_csv)
        self.campaign_html_button.clicked.connect(self.export_campaign_html)

        self.add_step_button.clicked.connect(self.add_step)
        self.remove_step_button.clicked.connect(self.remove_step)
        self.start_button.clicked.connect(self.start_test)
        self.stop_button.clicked.connect(self.stop_test)
        self.save_scenario_button.clicked.connect(self.save_scenario)
        self.load_scenario_button.clicked.connect(self.load_scenario)
        self.export_csv_button.clicked.connect(self.export_test_csv)
        self.export_html_button.clicked.connect(self.export_test_html)

        self.timeout_timer = QTimer(self)
        self.timeout_timer.setInterval(50)
        self.timeout_timer.timeout.connect(self.check_timeout)

        self._compact_tools_timer = QTimer(self)
        self._compact_tools_timer.setInterval(300)
        self._compact_tools_timer.timeout.connect(
            self._fit_tools_tables
        )
        self._fit_tools_tables()
        self._compact_tools_timer.start()


    def _add_section_header(self, layout, title, icon_name):
        icon_path = (
            Path(__file__).resolve().parent.parent
            / "assets" / "icons" / f"{icon_name}.svg"
        )
        header = QHBoxLayout()
        header.setContentsMargins(2, 2, 2, 8)
        header.setSpacing(10)

        icon_label = QLabel()
        icon_label.setFixedSize(24, 24)
        icon_label.setPixmap(QIcon(str(icon_path)).pixmap(22, 22))
        header.addWidget(icon_label)

        title_label = QLabel(title)
        title_label.setStyleSheet(
            "font-size: 13px; font-weight: 800; "
            "letter-spacing: 1px; border: none;"
        )
        header.addWidget(title_label)
        header.addStretch()
        layout.insertLayout(0, header)

    def _fit_tools_tables(self):
        """Aplica politica comuna, pastrand limitele specifice Tools."""
        from can_module.compact_tables import fit_compact_table

        limits = {
            "steps_table": 180,
            "campaign_table": 150,
        }

        for name, maximum in limits.items():
            table = getattr(self, name, None)
            fit_compact_table(table, max_height=maximum)

    def _parse_campaign_steps(self, raw_steps):
        if not isinstance(raw_steps, list) or not raw_steps:
            raise ValueError("A scenario must contain at least one step.")

        loaded = []
        for item in raw_steps:
            can_id = int(item["can_id"])
            delay = int(item["delay_ms"])
            raw_data = item.get("data")
            data = bytes.fromhex(raw_data) if raw_data is not None else None

            if not 0 <= can_id <= 0x1FFFFFFF or delay <= 0:
                raise ValueError("Invalid CAN ID or delay in scenario.")
            if data is not None and len(data) > 64:
                raise ValueError("Payload exceeds 64 bytes.")

            loaded.append({
                "can_id": can_id,
                "data": data,
                "delay_ms": delay,
            })
        return loaded

    def _serialize_campaign_steps(self, steps):
        return [
            {
                "can_id": step["can_id"],
                "data": step["data"].hex() if step["data"] is not None else None,
                "delay_ms": step["delay_ms"],
            }
            for step in steps
        ]

    def refresh_campaign_table(self):
        self.campaign_table.setRowCount(len(self.campaign_scenarios))
        for index, scenario in enumerate(self.campaign_scenarios):
            values = [
                str(index + 1),
                scenario["name"],
                str(len(scenario["steps"])),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.campaign_table.setItem(index, column, item)

    def add_campaign_scenario(self):
        if self.campaign_running:
            return

        path, _ = QFileDialog.getOpenFileName(
            self, "Add Scenario to Campaign", "",
            "JSON Files (*.json)"
        )
        if not path:
            return

        try:
            import json
            with open(path, "r", encoding="utf-8") as file:
                payload = json.load(file)

            steps = self._parse_campaign_steps(payload.get("steps"))
            self.campaign_scenarios.append({
                "name": Path(path).stem,
                "steps": steps,
            })
            self.refresh_campaign_table()
            self.campaign_status.setText(
                f"CAMPAIGN: {len(self.campaign_scenarios)} scenarios loaded"
            )
        except Exception as exc:
            QMessageBox.warning(self, "Scenario error", str(exc))

    def remove_campaign_scenario(self):
        if self.campaign_running:
            return
        row = self.campaign_table.currentRow()
        if 0 <= row < len(self.campaign_scenarios):
            self.campaign_scenarios.pop(row)
            self.refresh_campaign_table()
            self.campaign_status.setText(
                f"CAMPAIGN: {len(self.campaign_scenarios)} scenarios loaded"
            )

    def save_campaign(self):
        if not self.campaign_scenarios:
            QMessageBox.information(self, "Empty campaign", "Add scenarios first.")
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Save CAN Test Campaign", "can_test_campaign.json",
            "JSON Files (*.json)"
        )
        if not path:
            return

        try:
            import json
            payload = {
                "version": 1,
                "scenarios": [
                    {
                        "name": scenario["name"],
                        "steps": self._serialize_campaign_steps(scenario["steps"]),
                    }
                    for scenario in self.campaign_scenarios
                ],
            }
            with open(path, "w", encoding="utf-8") as file:
                json.dump(payload, file, indent=2)
            QMessageBox.information(self, "Campaign saved", "Campaign saved successfully.")
        except Exception as exc:
            QMessageBox.warning(self, "Save error", str(exc))

    def load_campaign(self):
        if self.campaign_running:
            return

        path, _ = QFileDialog.getOpenFileName(
            self, "Load CAN Test Campaign", "",
            "JSON Files (*.json)"
        )
        if not path:
            return

        try:
            import json
            with open(path, "r", encoding="utf-8") as file:
                payload = json.load(file)

            if not isinstance(payload, dict) or not isinstance(payload.get("scenarios"), list):
                raise ValueError("Invalid campaign file.")

            scenarios = []
            for item in payload["scenarios"]:
                name = str(item.get("name", "Scenario")).strip() or "Scenario"
                steps = self._parse_campaign_steps(item.get("steps"))
                scenarios.append({"name": name, "steps": steps})

            if not scenarios:
                raise ValueError("Campaign contains no scenarios.")

            self.campaign_scenarios = scenarios
            self.refresh_campaign_table()
            self.campaign_status.setText(
                f"CAMPAIGN: {len(scenarios)} scenarios loaded"
            )
            QMessageBox.information(
                self, "Campaign loaded",
                f"Loaded {len(scenarios)} scenarios."
            )
        except Exception as exc:
            QMessageBox.warning(self, "Load error", str(exc))

    def start_campaign(self):
        if self.running or self.campaign_running:
            return
        if not self.campaign_scenarios:
            QMessageBox.information(
                self, "Empty campaign", "Add at least one scenario first."
            )
            return

        self._manual_steps = [
            {
                "can_id": step["can_id"],
                "data": step["data"],
                "delay_ms": step["delay_ms"],
            }
            for step in self.steps
        ]
        self.campaign_results = []
        self.campaign_index = 0
        self.campaign_running = True
        self.campaign_report.clear()
        self.campaign_report.appendPlainText(
            f"Campaign started: {len(self.campaign_scenarios)} scenarios"
        )
        self.campaign_status.setText("CAMPAIGN: RUNNING")
        self.campaign_start_button.setEnabled(False)
        self.campaign_stop_button.setEnabled(True)
        self._start_next_campaign_scenario()

    def _start_next_campaign_scenario(self):
        if not self.campaign_running:
            return

        if self.campaign_index >= len(self.campaign_scenarios):
            self.finish_campaign()
            return

        scenario = self.campaign_scenarios[self.campaign_index]
        self.steps = [
            {
                "can_id": step["can_id"],
                "data": step["data"],
                "delay_ms": step["delay_ms"],
            }
            for step in scenario["steps"]
        ]
        self.refresh_steps()
        self.campaign_report.appendPlainText(
            f"\n[{self.campaign_index + 1}/{len(self.campaign_scenarios)}] "
            f"Starting: {scenario['name']}"
        )
        self.start_test()

    def _campaign_test_finished(self):
        if not self.campaign_running or not self.last_test_result:
            return

        scenario = self.campaign_scenarios[self.campaign_index]
        result = dict(self.last_test_result)
        result["scenario"] = scenario["name"]
        self.campaign_results.append(result)

        self.campaign_report.appendPlainText(
            f"{scenario['name']}: {result['result']} — "
            f"{result['passed_steps']}/{result['total_steps']} steps passed"
        )

        self.campaign_index += 1
        QTimer.singleShot(300, self._start_next_campaign_scenario)

    def finish_campaign(self):
        self.campaign_running = False
        passed = sum(1 for item in self.campaign_results if item["result"] == "PASS")
        failed = sum(1 for item in self.campaign_results if item["result"] == "FAIL")
        stopped = sum(1 for item in self.campaign_results if item["result"] == "STOPPED")

        self.campaign_report.appendPlainText(
            "\n============================================\n"
            "CAMPAIGN COMPLETE\n"
            f"Scenarios: {len(self.campaign_results)}\n"
            f"Passed: {passed}\n"
            f"Failed: {failed}\n"
            f"Stopped: {stopped}\n"
            "============================================"
        )
        self.campaign_status.setText(
            f"CAMPAIGN: COMPLETE — {passed} PASS / {failed} FAIL"
        )
        self.campaign_start_button.setEnabled(True)
        self.campaign_stop_button.setEnabled(False)

        self.steps = self._manual_steps
        self.refresh_steps()

    def stop_campaign(self):
        if not self.campaign_running:
            return

        self.campaign_running = False
        if self.running:
            self.finish_test(
                "STOPPED",
                "Campaign stopped manually by user."
            )
            if self.last_test_result:
                result = dict(self.last_test_result)
                result["scenario"] = self.campaign_scenarios[
                    self.campaign_index
                ]["name"]
                self.campaign_results.append(result)

        self.campaign_report.appendPlainText("\nCAMPAIGN STOPPED BY USER")
        self.campaign_status.setText("CAMPAIGN: STOPPED")
        self.campaign_start_button.setEnabled(True)
        self.campaign_stop_button.setEnabled(False)
        self.steps = self._manual_steps
        self.refresh_steps()

    def export_campaign_csv(self):
        if not self.campaign_results:
            QMessageBox.information(
                self, "No campaign results", "Run a campaign first."
            )
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Export Campaign CSV", "can_campaign_results.csv",
            "CSV Files (*.csv)"
        )
        if not path:
            return

        try:
            import csv
            with open(path, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.writer(file)
                writer.writerow([
                    "Scenario", "Result", "Started", "Duration (s)",
                    "Total Steps", "Passed Steps", "Failed Steps", "Detail"
                ])
                for item in self.campaign_results:
                    writer.writerow([
                        item.get("scenario", ""),
                        item.get("result", ""),
                        item.get("started_at", ""),
                        item.get("duration_seconds", ""),
                        item.get("total_steps", ""),
                        item.get("passed_steps", ""),
                        item.get("failed_steps", ""),
                        item.get("detail", ""),
                    ])
            QMessageBox.information(self, "Export complete", "Campaign CSV exported.")
        except Exception as exc:
            QMessageBox.warning(self, "Export error", str(exc))

    def export_campaign_html(self):
        if not self.campaign_results:
            QMessageBox.information(
                self, "No campaign results", "Run a campaign first."
            )
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Export Campaign HTML", "can_campaign_report.html",
            "HTML Files (*.html)"
        )
        if not path:
            return

        try:
            from html import escape
            rows = []
            for item in self.campaign_results:
                rows.append(
                    "<tr>"
                    f"<td>{escape(str(item.get('scenario', '')))}</td>"
                    f"<td>{escape(str(item.get('result', '')))}</td>"
                    f"<td>{escape(str(item.get('started_at', '')))}</td>"
                    f"<td>{escape(str(item.get('duration_seconds', '')))}</td>"
                    f"<td>{escape(str(item.get('passed_steps', '')))}</td>"
                    f"<td>{escape(str(item.get('failed_steps', '')))}</td>"
                    f"<td>{escape(str(item.get('detail', '')))}</td>"
                    "</tr>"
                )

            html = (
                "<!doctype html><html><head><meta charset='utf-8'>"
                "<title>CAN Test Campaign Report</title>"
                "<style>body{font-family:Arial;margin:24px}"
                "table{border-collapse:collapse;width:100%}"
                "th,td{border:1px solid #bbb;padding:8px;text-align:left}"
                "th{background:#eee}</style></head><body>"
                "<h1>CAN Test Campaign Report</h1><table>"
                "<tr><th>Scenario</th><th>Result</th><th>Started</th>"
                "<th>Duration (s)</th><th>Passed</th><th>Failed</th>"
                "<th>Detail</th></tr>"
                + "".join(rows) +
                "</table></body></html>"
            )
            with open(path, "w", encoding="utf-8") as file:
                file.write(html)
            QMessageBox.information(self, "Export complete", "Campaign HTML exported.")
        except Exception as exc:
            QMessageBox.warning(self, "Export error", str(exc))

    def save_scenario(self):
        import json
        path, _ = QFileDialog.getSaveFileName(
            self, "Save CAN Scenario", "can_scenario.json",
            "JSON Files (*.json)"
        )
        if not path:
            return
        payload = {
            "version": 1,
            "steps": [
                {
                    "can_id": step["can_id"],
                    "data": step["data"].hex() if step["data"] is not None else None,
                    "delay_ms": step["delay_ms"],
                }
                for step in self.steps
            ],
        }
        try:
            with open(path, "w", encoding="utf-8") as file:
                json.dump(payload, file, indent=2)
            QMessageBox.information(self, "Scenario saved", "Scenario saved successfully.")
        except Exception as exc:
            QMessageBox.warning(self, "Save error", str(exc))

    def load_scenario(self):
        import json
        path, _ = QFileDialog.getOpenFileName(
            self, "Load CAN Scenario", "",
            "JSON Files (*.json)"
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as file:
                payload = json.load(file)
            if not isinstance(payload, dict) or not isinstance(payload.get("steps"), list):
                raise ValueError("Invalid scenario file.")
            loaded = []
            for item in payload["steps"]:
                can_id = int(item["can_id"])
                delay = int(item["delay_ms"])
                raw = item.get("data")
                data = bytes.fromhex(raw) if raw is not None else None
                if not 0 <= can_id <= 0x1FFFFFFF or delay <= 0:
                    raise ValueError("Invalid CAN ID or delay.")
                if data is not None and len(data) > 64:
                    raise ValueError("Payload exceeds 64 bytes.")
                loaded.append({"can_id": can_id, "data": data, "delay_ms": delay})
            if self.running:
                raise ValueError("Stop the running test before loading a scenario.")
            self.steps = loaded
            self.refresh_steps()
            QMessageBox.information(self, "Scenario loaded", f"Loaded {len(loaded)} steps.")
        except Exception as exc:
            QMessageBox.warning(self, "Load error", str(exc))

    def export_test_csv(self):
        import csv

        path, _ = QFileDialog.getSaveFileName(
            self, "Export Test CSV", "can_test_results.csv",
            "CSV Files (*.csv)"
        )
        if not path:
            return

        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as file:
                writer = csv.writer(file)

                writer.writerow(["CAN TEST EXECUTION REPORT"])
                writer.writerow(["Result", self.last_test_result.get("result", "N/A") if self.last_test_result else "N/A"])
                writer.writerow(["Started", self.last_test_result.get("started_at", "") if self.last_test_result else ""])
                writer.writerow(["Duration (s)", self.last_test_result.get("duration_seconds", "") if self.last_test_result else ""])
                writer.writerow(["Total steps", self.last_test_result.get("total_steps", "") if self.last_test_result else ""])
                writer.writerow(["Passed", self.last_test_result.get("passed_steps", "") if self.last_test_result else ""])
                writer.writerow(["Failed", self.last_test_result.get("failed_steps", "") if self.last_test_result else ""])
                writer.writerow(["Summary", self.last_test_result.get("detail", "") if self.last_test_result else ""])
                writer.writerow([])

                writer.writerow([
                    "Timestamp", "Step", "Result", "CAN ID",
                    "Payload", "Duration (ms)", "Details"
                ])

                for event in self.test_events:
                    writer.writerow([
                        event.get("timestamp", ""),
                        event.get("step", ""),
                        event.get("result", ""),
                        event.get("can_id", ""),
                        event.get("payload", ""),
                        event.get("duration_ms", ""),
                        event.get("detail", ""),
                    ])

            QMessageBox.information(
                self, "Export complete", "Detailed CSV report exported."
            )
        except Exception as exc:
            QMessageBox.warning(self, "Export error", str(exc))

    def export_test_html(self):
        import html

        path, _ = QFileDialog.getSaveFileName(
            self, "Export Test HTML", "can_test_report.html",
            "HTML Files (*.html)"
        )
        if not path:
            return

        try:
            result = self.last_test_result or {}
            status = html.escape(str(result.get("result", "N/A")))

            summary_rows = [
                ("Started", result.get("started_at", "")),
                ("Duration", f"{result.get('duration_seconds', 0)} seconds"),
                ("Total steps", result.get("total_steps", 0)),
                ("Passed", result.get("passed_steps", 0)),
                ("Failed", result.get("failed_steps", 0)),
                ("Details", result.get("detail", "")),
            ]

            summary_html = "".join(
                "<tr><th>" + html.escape(str(key)) + "</th><td>"
                + html.escape(str(value)) + "</td></tr>"
                for key, value in summary_rows
            )

            event_rows = ""
            for event in self.test_events:
                event_rows += "<tr>" + "".join(
                    "<td>" + html.escape(str(value)) + "</td>"
                    for value in (
                        event.get("timestamp", ""),
                        event.get("step", ""),
                        event.get("result", ""),
                        event.get("can_id", ""),
                        event.get("payload", ""),
                        event.get("duration_ms", ""),
                        event.get("detail", ""),
                    )
                ) + "</tr>"

            if not event_rows:
                event_rows = (
                    '<tr><td colspan="7">No execution events recorded.</td></tr>'
                )

            document = f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>CAN Test Report</title>
<style>
body {{ font-family: Menlo, monospace; font-size: 14px;
       background: #111827; color: #e5e7eb; padding: 24px; }}
h1, h2 {{ color: #60a5fa; }}
table {{ border-collapse: collapse; width: 100%; margin-bottom: 24px; }}
th, td {{ border: 1px solid #374151; padding: 9px; text-align: left; }}
th {{ background: #1f2937; }}
tr:nth-child(even) {{ background: #1f2937; }}
</style>
</head>
<body>
<h1>CAN Test Execution Report</h1>
<h2>Final result: {status}</h2>
<table>{summary_html}</table>
<h2>Step execution details</h2>
<table>
<thead><tr>
<th>Timestamp</th><th>Step</th><th>Result</th><th>CAN ID</th>
<th>Payload</th><th>Duration (ms)</th><th>Details</th>
</tr></thead>
<tbody>{event_rows}</tbody>
</table>
</body>
</html>"""

            with open(path, "w", encoding="utf-8") as file:
                file.write(document)

            QMessageBox.information(
                self, "Export complete", "Detailed HTML report exported."
            )
        except Exception as exc:
            QMessageBox.warning(self, "Export error", str(exc))

    def _apply_dbc_report_palette(self, colors):
        from PySide6.QtGui import QColor, QPalette

        palette = self.dbc_report.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor(colors["panel"]))
        palette.setColor(QPalette.ColorRole.Text, QColor(colors["text"]))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(colors["primary"]))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
        self.dbc_report.setPalette(palette)
        self.dbc_report.viewport().setPalette(palette)
        self.dbc_report.setAutoFillBackground(True)
        self.dbc_report.viewport().setAutoFillBackground(True)

    def apply_theme(self, colors):
        self.theme_colors = dict(colors)
        self._apply_dbc_report_palette(self.theme_colors)

        if self.database is not None:
            self.validate_dbc()

    def _request_dbc_upload(self):
        owner = self.parentWidget()
        while owner is not None:
            loader = getattr(owner, "load_dbc_file", None)
            if callable(loader):
                loader()
                return
            owner = owner.parentWidget()

    def set_database(self, database):
        self.database = database
        self.validate_button.setEnabled(database is not None)

        if database is None:
            self.dbc_status.setText("No DBC loaded")
            self.dbc_report.clear()
        else:
            owner = self.parentWidget()
            while owner is not None and not hasattr(owner, "dbc_file_path"):
                owner = owner.parentWidget()

            file_path = getattr(owner, "dbc_file_path", None)
            filename = Path(file_path).name if file_path else "DBC loaded"

            self.dbc_status.setText(
                f"{filename} | {len(database.messages)} messages"
            )
            self.validate_dbc()

    def validate_dbc(self):
        """Validate DBC structure and report severity levels."""
        if self.database is None:
            return

        errors = []
        warnings = []
        info = []
        messages = self.database.messages
        seen_ids = {}

        for msg in messages:
            frame_id = msg.frame_id
            label = f"{msg.name} (0x{frame_id:X})"

            if frame_id in seen_ids:
                errors.append(
                    f"{label}: duplicate CAN ID also used by {seen_ids[frame_id]}"
                )
            else:
                seen_ids[frame_id] = msg.name

            max_id = 0x1FFFFFFF if msg.is_extended_frame else 0x7FF
            if frame_id < 0 or frame_id > max_id:
                errors.append(f"{label}: CAN ID outside valid range")

            if msg.length < 0 or msg.length > 64:
                errors.append(f"{label}: invalid message length {msg.length}")
                continue
            elif msg.length > 8 and not getattr(msg, "is_fd", False):
                warnings.append(
                    f"{label}: length exceeds 8 bytes but message is not CAN FD"
                )

            if not msg.signals:
                info.append(f"{label}: message has no signals")

            names = set()
            occupied = {}

            for sig in msg.signals:
                sig_label = f"{label} / {sig.name}"

                if sig.name in names:
                    errors.append(f"{sig_label}: duplicate signal name")
                names.add(sig.name)

                if sig.length <= 0:
                    errors.append(f"{sig_label}: signal length must be positive")
                    continue

                if sig.start < 0 or sig.start >= msg.length * 8:
                    errors.append(f"{sig_label}: start bit outside message")
                    continue

                if sig.byte_order == "little_endian":
                    positions = range(sig.start, sig.start + sig.length)
                else:
                    positions = []
                    bit = sig.start
                    for _ in range(sig.length):
                        positions.append(bit)
                        bit = bit + 15 if bit % 8 == 0 else bit - 1

                invalid_position = False
                for bit in positions:
                    if bit < 0 or bit >= msg.length * 8:
                        errors.append(
                            f"{sig_label}: signal bit {bit} outside message"
                        )
                        invalid_position = True
                        break
                    if bit in occupied:
                        errors.append(
                            f"{sig_label}: overlaps signal {occupied[bit]} at bit {bit}"
                        )
                        invalid_position = True
                        break
                    occupied[bit] = sig.name

                factor = getattr(sig, "scale", 1)
                offset = getattr(sig, "offset", 0)

                try:
                    factor = float(factor)
                    if not math.isfinite(factor):
                        raise ValueError()
                    if factor == 0:
                        warnings.append(f"{sig_label}: scale factor is zero")
                except (TypeError, ValueError, OverflowError):
                    errors.append(f"{sig_label}: invalid scale factor")

                try:
                    offset = float(offset)
                    if not math.isfinite(offset):
                        raise ValueError()
                except (TypeError, ValueError, OverflowError):
                    errors.append(f"{sig_label}: invalid offset")

                minimum = getattr(sig, "minimum", None)
                maximum = getattr(sig, "maximum", None)

                try:
                    if minimum is not None:
                        minimum = float(minimum)
                        if not math.isfinite(minimum):
                            raise ValueError()
                    if maximum is not None:
                        maximum = float(maximum)
                        if not math.isfinite(maximum):
                            raise ValueError()
                    if minimum is not None and maximum is not None:
                        if minimum > maximum:
                            errors.append(
                                f"{sig_label}: minimum is greater than maximum"
                            )
                except (TypeError, ValueError, OverflowError):
                    errors.append(f"{sig_label}: invalid minimum/maximum value")

                if not invalid_position and sig.length > 32:
                    info.append(
                        f"{sig_label}: signal width is {sig.length} bits"
                    )

        from html import escape

        message_count = len(messages)
        signal_count = sum(len(m.signals) for m in messages)

        # Report colors follow the active application theme.
        theme_colors = (
            getattr(self, "theme_colors", None)
            or getattr(self.window(), "theme_colors", {})
        )

        is_light = (
            theme_colors.get("background", "").upper() == "#EEF2F7"
        )

        if is_light:
            report_background = "#FFFFFF"
            report_text = "#18283B"
            report_muted = "#60738A"
            report_metrics_background = "#E3EBF4"
            report_border = "#D3DDE8"
            report_error = "#B42318"
            report_warning = "#9A5B00"
            report_info = "#087EA4"
            report_footer = "#60738A"
        else:
            # Keep the existing Dark appearance unchanged.
            report_background = "#111827"
            report_text = "#e5e7eb"
            report_muted = "#9ca3af"
            report_metrics_background = "#1f2937"
            report_border = "#e5e7eb"
            report_error = "#f87171"
            report_warning = "#fbbf24"
            report_info = "#60a5fa"
            report_footer = "#6b7280"

        if errors:
            result_text = "VALIDATION FAILED"
            result_color = "#dc2626"
            result_detail = "Structural errors were detected. Review the details below."
        elif warnings:
            result_text = "VALIDATION WITH WARNINGS"
            result_color = "#d97706"
            result_detail = "No structural errors, but some items need attention."
        else:
            result_text = "DBC VALID"
            result_color = "#16a34a"
            result_detail = "No structural errors or warnings detected."

        def issue_section(title, items, color):
            if not items:
                return ""
            rows = "".join(
                f'<div style="padding:7px 10px; border-bottom:1px solid {report_border};">'
                f'{escape(str(item))}</div>'
                for item in items
            )
            return (
                f'<h3 style="color:{color}; margin:20px 0 8px 0;">'
                f'{title} ({len(items)})</h3>'
                f'<div style="border:1px solid {report_border}; border-radius:6px;">'
                f'{rows}</div>'
            )

        report_html = f"""
        <html>
        <body style="
            font-family:Menlo,monospace;
            font-size:14px;
            color:{report_text};
            background:{report_background};
            margin:12px;
        ">
          <div style="font-size:18px; font-weight:bold; margin-bottom:5px;">
            DBC QUALITY VALIDATOR
          </div>
          <div style="color:{report_muted}; margin-bottom:18px;">
            Structural validation report
          </div>

          <div style="
              color:{result_color};
              padding:14px;
              border-radius:7px;
              margin-bottom:18px;
              font-weight:bold;
          ">
            {result_text}
            <div style="font-size:12px; font-weight:normal; margin-top:7px;">
              {result_detail}
            </div>
          </div>

          <table width="100%" cellspacing="5" cellpadding="10"
                 style="text-align:center; margin-bottom:15px;">
            <tr style="background:{report_metrics_background};">
              <td><b>{message_count}</b><br/><span style="color:{report_muted};">MESSAGES</span></td>
              <td><b>{signal_count}</b><br/><span style="color:{report_muted};">SIGNALS</span></td>
              <td><b style="color:{report_error};">{len(errors)}</b><br/><span style="color:{report_muted};">ERRORS</span></td>
              <td><b style="color:{report_warning};">{len(warnings)}</b><br/><span style="color:{report_muted};">WARNINGS</span></td>
              <td><b style="color:{report_info};">{len(info)}</b><br/><span style="color:{report_muted};">INFO</span></td>
            </tr>
          </table>

          {issue_section("ERRORS", errors, report_error)}
          {issue_section("WARNINGS", warnings, report_warning)}
          {issue_section("INFORMATION", info, report_info)}

          <div style="color:{report_footer}; margin-top:22px; font-size:11px;">
            CAN UDS Monitor · DBC validation
          </div>
        </body>
        </html>
        """

        self.dbc_report.setHtml(report_html)
        self._apply_dbc_report_palette(theme_colors)
        self.dbc_report.setStyleSheet(
            f"QTextEdit {{"
            f"font-family: Menlo, monospace;"
            f"font-size: 14px;"
            f"color: {report_text};"
            f"background-color: {report_background};"
            f"selection-background-color: {report_info};"
            f"selection-color: #FFFFFF;"
            f"}}"
        )

        if errors:
            self.dbc_status.setText(
                f"FAIL: {len(errors)} errors, {len(warnings)} warnings, {len(info)} info"
            )
            self.dbc_status.setStyleSheet("color: #dc2626; font-weight: bold;")
        elif warnings:
            self.dbc_status.setText(
                f"WARNING: {len(warnings)} warnings, {len(info)} info"
            )
            self.dbc_status.setStyleSheet("color: #d97706; font-weight: bold;")
        else:
            self.dbc_status.setText(
                f"PASS: 0 errors, 0 warnings, {len(info)} info"
            )
            self.dbc_status.setStyleSheet("color: #16a34a; font-weight: bold;")

    def add_step(self):
        try:
            can_id = int(self.id_input.text().strip(), 0)
            delay = int(self.delay_input.text().strip())
            if can_id < 0 or can_id > 0x1FFFFFFF:
                raise ValueError("CAN ID outside valid range")
            if delay <= 0:
                raise ValueError("Delay must be greater than zero")

            raw_data = self.data_input.text().strip()
            data = None
            if raw_data:
                cleaned = raw_data.replace(",", " ").replace("0x", "")
                data = bytes.fromhex(cleaned)
                if len(data) > 64:
                    raise ValueError("Expected data cannot exceed 64 bytes")

            self.steps.append({
                "can_id": can_id,
                "data": data,
                "delay_ms": delay,
            })
            self.refresh_steps()
            self.id_input.clear()
            self.data_input.clear()

        except Exception as exc:
            QMessageBox.warning(self, "Invalid test step", str(exc))

    def remove_step(self):
        row = self.steps_table.currentRow()
        if row < 0 or row >= len(self.steps):
            return
        if self.running:
            return
        self.steps.pop(row)
        self.refresh_steps()

    def refresh_steps(self):
        self.steps_table.setRowCount(len(self.steps))
        for index, step in enumerate(self.steps):
            values = [
                str(index + 1),
                f"0x{step['can_id']:X}",
                step["data"].hex(" ").upper() if step["data"] is not None else "ANY",
                f"{step['delay_ms']} ms",
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.steps_table.setItem(index, column, item)

    def start_test(self):
        if not self.steps:
            QMessageBox.information(
                self, "No test steps", "Add at least one test step first."
            )
            return

        self.running = True
        self.current_step = 0
        self.test_started = time.monotonic()
        self.test_started_at = datetime.now().astimezone().isoformat(timespec="seconds")
        self.test_events = []
        self.step_started = time.monotonic()
        self.deadline = time.monotonic() + self.steps[0]["delay_ms"] / 1000
        self.test_report.clear()
        self.test_report.appendPlainText(
            f"Test started: {len(self.steps)} steps"
        )
        self.test_status.setText("TEST: RUNNING — waiting for step 1")
        self.start_button.setEnabled(False)
        self.add_step_button.setEnabled(False)
        self.remove_step_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.timeout_timer.start()

    def stop_test(self):
        if not self.running:
            return
        self.finish_test(
            "STOPPED",
            "Test stopped manually before all steps were completed."
        )

    def check_timeout(self):
        if not self.running or self.deadline is None:
            return
        if time.monotonic() > self.deadline:
            step = self.current_step + 1
            expected = self.steps[self.current_step]
            self.finish_test(
                "FAIL",
                f"Step {step}: timeout waiting for CAN ID "
                f"0x{expected['can_id']:X}"
            )

    def observe_message(self, message, live=True):
        if not live or not self.running:
            return

        if self.current_step >= len(self.steps):
            return

        expected = self.steps[self.current_step]
        if int(message.arbitration_id) != expected["can_id"]:
            return

        actual_data = bytes(message.data)
        expected_data = expected["data"]

        if expected_data is not None and actual_data != expected_data:
            self.finish_test(
                "FAIL",
                f"Step {self.current_step + 1}: payload mismatch for "
                f"0x{expected['can_id']:X}; expected "
                f"{expected_data.hex(' ').upper()}, got "
                f"{actual_data.hex(' ').upper()}"
            )
            return

        step_number = self.current_step + 1
        step_duration = (time.monotonic() - self.step_started) * 1000
        payload_text = actual_data.hex(" ").upper()

        self._record_test_event(
            step_number, "PASS", expected["can_id"],
            payload_text, step_duration, "Expected message received"
        )

        self.test_report.appendPlainText(
            f"PASS step {step_number}: "
            f"0x{expected['can_id']:X}, DATA={payload_text}, "
            f"duration={step_duration:.1f} ms"
        )

        self.current_step += 1
        if self.current_step >= len(self.steps):
            self.finish_test("PASS", "All test steps completed successfully.")
            return

        next_step = self.steps[self.current_step]
        self.step_started = time.monotonic()
        self.deadline = (
            time.monotonic() + next_step["delay_ms"] / 1000
        )
        self.test_status.setText(
            f"TEST: RUNNING — waiting for step {self.current_step + 1}"
        )

    def _record_test_event(
        self, step, result, can_id, payload, duration_ms, detail
    ):
        from datetime import datetime

        self.test_events.append({
            "timestamp": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "step": step,
            "result": result,
            "can_id": f"0x{can_id:X}" if can_id is not None else "",
            "payload": payload or "",
            "duration_ms": round(duration_ms, 2),
            "detail": detail,
        })

    def finish_test(self, result, detail):
        self.running = False
        self.timeout_timer.stop()
        self.deadline = None

        now = time.monotonic()
        duration = now - self.test_started if self.test_started is not None else 0

        if result != "PASS" and self.current_step < len(self.steps):
            expected = self.steps[self.current_step]
            self._record_test_event(
                self.current_step + 1, result, expected["can_id"], "",
                (now - getattr(self, "step_started", now)) * 1000, detail
            )

        passed = sum(1 for event in self.test_events if event["result"] == "PASS")
        failed = sum(1 for event in self.test_events if event["result"] == "FAIL")

        self.last_test_result = {
            "result": result,
            "started_at": self.test_started_at,
            "duration_seconds": round(duration, 3),
            "total_steps": len(self.steps),
            "passed_steps": passed,
            "failed_steps": failed,
            "completed_steps": passed,
            "detail": detail,
        }

        self.test_report.appendPlainText(
            f"\n{'=' * 44}\n"
            f"FINAL RESULT: {result}\n"
            f"Started: {self.test_started_at}\n"
            f"Duration: {duration:.3f} seconds\n"
            f"Total steps: {len(self.steps)}\n"
            f"Passed: {passed}\n"
            f"Failed: {failed}\n"
            f"Detail: {detail}\n"
            f"{'=' * 44}"
        )

        self.test_status.setText(
            f"TEST: {result} — {passed}/{len(self.steps)} steps passed — {duration:.2f}s"
        )

        color = "#16a34a" if result == "PASS" else "#dc2626" if result == "FAIL" else "#d97706"
        self.test_status.setStyleSheet(
            f"color: {color}; font-weight: bold; padding: 4px;"
        )

        self.start_button.setEnabled(True)
        self.add_step_button.setEnabled(True)
        self.remove_step_button.setEnabled(True)
        self.stop_button.setEnabled(False)

        if self.campaign_running:
            self._campaign_test_finished()
