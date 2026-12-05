from pathlib import Path
import difflib
import sys

source = Path("gui/uds_diagnostics.py")
output = Path("patch/001_live_data_did_database.patch")

if not source.is_file():
    sys.exit("EROARE: gui/uds_diagnostics.py nu a fost găsit. Rulează din rădăcina proiectului.")

original = source.read_text(encoding="utf-8")
updated = original

def replace_once(old, new, label):
    global updated
    count = updated.count(old)
    if count != 1:
        sys.exit(f"OPRIT: fragmentul «{label}» apare de {count} ori; nu s-a modificat nimic.")
    updated = updated.replace(old, new, 1)

replace_once(
    "    QAbstractItemView,\n)",
    "    QAbstractItemView,\n    QListWidget,\n    QListWidgetItem,\n)",
    "importuri QListWidget",
)

replace_once(
'''    def set_metric(self, did):
        try:
            did = int(did)
        except (TypeError, ValueError):
            return

        if did in self.METRICS:
            self._selected_did = did
            self.update()

''',
'''    def set_metric(self, did):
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

''',
    "metoda set_metrics pentru grafic",
)

worker_start = updated.index("class _LiveDataWorker(QThread):")
worker_end = updated.index("\n\nclass UDSDiagnostics(QWidget):", worker_start)

new_worker = '''class _LiveDataWorker(QThread):
    value_updated = Signal(int, str)
    status_updated = Signal(str)

    def __init__(
        self, can_manager, interval_ms, p2_timeout,
        definitions, parent=None
    ):
        super().__init__(parent)
        self.can_manager = can_manager
        self.interval_ms = interval_ms
        self.p2_timeout = p2_timeout
        self.definitions = [dict(item) for item in definitions]

    @staticmethod
    def _decode_value(did, definition, data):
        data_format = str(definition.get("format", "HEX")).upper()
        length = int(definition.get("length", 0))

        if len(data) != length:
            return None

        if did == 0xF40C and len(data) == 2:
            return f"{int.from_bytes(data, 'big') / 4:.0f} RPM"

        if did == 0xF405 and len(data) == 1:
            return f"{data[0] - 40} °C"

        if did == 0xF40D and len(data) == 1:
            return f"{data[0]} km/h"

        if data_format == "ASCII":
            return data.decode("ascii", errors="replace").rstrip("\\x00")

        if data_format == "HEX":
            return data.hex(" ").upper()

        if data_format in ("UINT8", "UINT16", "UINT32"):
            expected = {"UINT8": 1, "UINT16": 2, "UINT32": 4}[data_format]
            if len(data) != expected:
                return None
            return str(int.from_bytes(data, "big"))

        return data.hex(" ").upper()

    def run(self):
        uds = UDSManager(
            can_manager=self.can_manager,
            tx_id=0x7E0,
            rx_id=0x7E8,
            p2_timeout=self.p2_timeout,
            max_response_time=15.0,
        )

        while not self.isInterruptionRequested():
            if not self.can_manager.connected:
                self.status_updated.emit("CAN disconnected")
                break

            for definition in self.definitions:
                if self.isInterruptionRequested():
                    break

                if not self.can_manager.connected:
                    self.status_updated.emit("CAN disconnected")
                    return

                did = int(definition["did"])
                description = str(definition.get("name", f"DID {did:04X}"))

                try:
                    response = uds.send_request(bytes([
                        0x22, (did >> 8) & 0xFF, did & 0xFF
                    ]))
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
                delay = min(100, remaining)
                self.msleep(delay)
                remaining -= delay
'''

updated = updated[:worker_start] + new_worker + updated[worker_end:]

replace_once(
'''        data_card_layout.addLayout(live_data_layout)

        # LIVE DATA HISTORY GRAPH
''',
'''        data_card_layout.addLayout(live_data_layout)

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

        self.live_data_values_table = QTableWidget(0, 3)
        self.live_data_values_table.setHorizontalHeaderLabels(
            ["DID", "Name", "Value"]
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
        self.live_data_values_table.setMaximumHeight(125)
        live_data_values_column.addWidget(self.live_data_values_table)

        live_data_database_layout.addLayout(live_data_did_column, 1)
        live_data_database_layout.addLayout(live_data_values_column, 2)
        data_card_layout.addLayout(live_data_database_layout)

        self._live_data_value_rows = {}

        # LIVE DATA HISTORY GRAPH
''',
    "zona de selecție și valori Live Data",
)

replace_once(
'''        self.live_data_graph_combo = QComboBox()
        self.live_data_graph_combo.addItem("Engine RPM", 0xF40C)
        self.live_data_graph_combo.addItem("Coolant Temperature", 0xF405)
        self.live_data_graph_combo.addItem("Vehicle Speed", 0xF40D)

        self.live_data_plot = _LiveDataPlot()
''',
'''        self.live_data_graph_combo = QComboBox()

        self.live_data_plot = _LiveDataPlot()
''',
    "combo grafic dinamic",
)

replace_once(
'''        interval = self.live_data_interval_input.value()
        self.live_data_plot.clear_history()

        worker = _LiveDataWorker(
            self.can_manager,
            interval,
            self.ECU_RESPONSE_TIMEOUT_SECONDS,
            self,
        )
''',
'''        definitions = self._selected_live_data_definitions()
        if not definitions:
            QMessageBox.warning(
                self, "Live Data", "Select at least one DID to monitor."
            )
            return

        interval = self.live_data_interval_input.value()
        self.live_data_plot.clear_history()

        worker = _LiveDataWorker(
            self.can_manager,
            interval,
            self.ECU_RESPONSE_TIMEOUT_SECONDS,
            definitions,
            self,
        )
''',
    "pornire worker cu DID-urile selectate",
)

replace_once(
'''        self.live_data_interval_input.setEnabled(False)
        self._set_live_data_status("Live Data: Active", "active")
''',
'''        self.live_data_interval_input.setEnabled(False)
        self.live_data_did_list.setEnabled(False)
        self._set_live_data_status("Live Data: Active", "active")
''',
    "dezactivare listă în timpul citirii",
)

replace_once(
'''        self.live_data_interval_input.setEnabled(True)
        self._set_live_data_status("Live Data: Stopped", "stopped")
''',
'''        self.live_data_interval_input.setEnabled(True)
        self.live_data_did_list.setEnabled(True)
        self._set_live_data_status("Live Data: Stopped", "stopped")
''',
    "reactivare listă după citire",
)

replace_once(
'''    def _update_live_data_value(self, did, value):
        self._mark_session_activity()
        if did == 0xF40C:
            self.ecu_rpm_value_label.setText(
                f"Engine RPM: {value}"
            )
        elif did == 0xF405:
            self.ecu_temperature_value_label.setText(
                f"Coolant Temperature: {value}"
            )
        elif did == 0xF40D:
            self.ecu_speed_value_label.setText(
                f"Vehicle Speed: {value}"
            )

        self.live_data_plot.add_value(did, value)

''',
'''    def _update_live_data_value(self, did, value):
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
            self.live_data_values_table.setItem(
                row, 0, QTableWidgetItem(f"{did:04X}")
            )
            self.live_data_values_table.setItem(
                row, 1, QTableWidgetItem(name)
            )

        self.live_data_values_table.setItem(
            row, 2, QTableWidgetItem(str(value))
        )
        self.live_data_plot.add_value(did, value)

''',
    "actualizare valori Live Data",
)

replace_once(
'''    def refresh_did_database_table(self):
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

''',
'''    def refresh_did_database_table(self):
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

''',
    "refresh DID database și sincronizare Live Data",
)

diff = difflib.unified_diff(
    original.splitlines(keepends=True),
    updated.splitlines(keepends=True),
    fromfile="a/gui/uds_diagnostics.py",
    tofile="b/gui/uds_diagnostics.py",
)

patch_text = "".join(diff)
if not patch_text:
    sys.exit("Nu au rezultat modificări.")

output.write_text(patch_text, encoding="utf-8")
print(f"Patch generat: {output}")
print(f"Linii modificate: {len(patch_text.splitlines())}")
print("Fișierul original NU a fost modificat.")
