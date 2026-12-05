from pathlib import Path
from datetime import datetime
import difflib
import shutil
import sys

target = Path("gui/uds_diagnostics.py")
if not target.exists():
    sys.exit("Rulează scriptul din rădăcina proiectului.")

original = target.read_text(encoding="utf-8")
updated = original

def replace_once(old, new, label):
    global updated
    count = updated.count(old)
    if count != 1:
        sys.exit(f"Eroare la {label}: găsite {count} apariții.")
    updated = updated.replace(old, new, 1)

replace_once(
'''        live_data_layout.addWidget(self.live_data_interval_input)
        live_data_layout.addWidget(self.live_data_status_label)''',
'''        live_data_layout.addWidget(self.live_data_interval_input)

        self.live_data_export_button = QPushButton("Export CSV")
        self.live_data_export_button.clicked.connect(
            self.export_live_data_csv
        )
        live_data_layout.addWidget(self.live_data_export_button)
        live_data_layout.addWidget(self.live_data_status_label)''',
"butonul Export CSV"
)

replace_once(
'''        self._live_data_value_rows = {}
        self._live_data_last_seen = {}''',
'''        self._live_data_value_rows = {}
        self._live_data_last_seen = {}
        self._live_data_csv_history = []''',
"inițializarea istoricului CSV"
)

replace_once(
'''        interval = self.live_data_interval_input.value()
        self.live_data_plot.clear_history()''',
'''        interval = self.live_data_interval_input.value()
        self.live_data_plot.clear_history()
        self._live_data_csv_history.clear()
        self._live_data_last_seen.clear()''',
"resetarea istoricului la pornire"
)

replace_once(
'''        self.live_data_values_table.setItem(row, 4, state_item)

        self.live_data_plot.add_value(did, value)

    def _refresh_live_data_stale_states(self):''',
'''        self.live_data_values_table.setItem(row, 4, state_item)

        self._live_data_csv_history.append({
            "DID": f"{did:04X}",
            "Name": name,
            "Value": str(value),
            "Timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "State": "OK",
        })

        self.live_data_plot.add_value(did, value)

    def _refresh_live_data_stale_states(self):''',
"înregistrarea citirilor"
)

replace_once(
'''            if now - last_seen >= stale_after:
                state_item.setText("STALE")
                state_item.setForeground(QColor("#DC2626"))
            else:''',
'''            if now - last_seen >= stale_after:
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
            else:''',
"înregistrarea stării STALE"
)

replace_once(
'''    def _set_live_data_status(self, message, state="info"):''',
'''    def export_live_data_csv(self):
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
                f"Could not save CSV file:\\\\n{error}"
            )
            return

        self.log(
            f"Live Data CSV exported: {file_path} "
            f"({len(self._live_data_csv_history)} records)"
        )
        QMessageBox.information(
            self,
            "Export Live Data",
            f"Export completed successfully.\\\\n"
            f"Records: {len(self._live_data_csv_history)}"
        )

    def _set_live_data_status(self, message, state="info"):''',
"metoda de export CSV"
)

backup = Path("backups") / (
    f"uds_diagnostics_{datetime.now().strftime('%Y%m%d_%H%M%S')}.py"
)
backup.parent.mkdir(exist_ok=True)
shutil.copy2(target, backup)

patch_path = Path("patch/001_live_data_csv.patch")
diff = difflib.unified_diff(
    original.splitlines(True),
    updated.splitlines(True),
    fromfile="a/gui/uds_diagnostics.py",
    tofile="b/gui/uds_diagnostics.py",
)
patch_path.write_text("".join(diff), encoding="utf-8")

print(f"Backup: {backup}")
print(f"Patch: {patch_path}")
print("Patch generat cu succes.")
