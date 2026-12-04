from pathlib import Path
from datetime import datetime
import shutil
import ast
import sys

target = Path("gui/can_transmit.py")
source = target.read_text(encoding="utf-8")
updated = source

def replace_once(old, new, description):
    global updated
    count = updated.count(old)
    if count != 1:
        sys.exit(
            f"PATCH ANULAT: {description}: "
            f"asteptam 1 aparitie, gasite {count}. Fisierul nu a fost modificat."
        )
    updated = updated.replace(old, new, 1)

# 1. Panoul de detalii sub tabel
replace_once(
    "        history_layout.addWidget(self.history_table, 1)\n",
    """        history_layout.addWidget(self.history_table, 1)

        self.history_details_group = QGroupBox("SELECTED FRAME DETAILS")
        self.history_details_layout = QVBoxLayout(
            self.history_details_group
        )
        self.history_details_label = QLabel(
            "Select a frame from TX History to view its details."
        )
        self.history_details_label.setWordWrap(True)
        self.history_details_layout.addWidget(
            self.history_details_label
        )
        history_layout.addWidget(self.history_details_group)
""",
    "Pozitia panoului de detalii"
)

# 2. Actualizare automata la selectarea unui rand
replace_once(
    "        self.history_filter.textChanged.connect(self.filter_history)\n",
    """        self.history_filter.textChanged.connect(self.filter_history)
        self.history_table.itemSelectionChanged.connect(
            self.update_history_details
        )
""",
    "Conectarea selectiei din istoric"
)

# 3. Metoda care afiseaza detaliile selectate
replace_once(
    "    def load_selected_history_frame(self):\n",
    '''    def update_history_details(self):
        """Afiseaza detaliile cadrului selectat din TX History."""
        row = self.history_table.currentRow()

        if row < 0:
            self.history_details_label.setText(
                "Select a frame from TX History to view its details."
            )
            return

        columns = [
            ("TIMESTAMP", 0),
            ("CAN ID", 1),
            ("FRAME TYPE", 2),
            ("DLC", 3),
            ("CAN MODE", 4),
            ("DATA BYTES", 5),
            ("SOURCE", 6),
        ]

        details = []
        for label, column in columns:
            item = self.history_table.item(row, column)
            value = item.text() if item is not None else "N/A"
            if not value:
                value = "N/A"
            details.append(f"{label}: {value}")

        self.history_details_label.setText("\\\\n".join(details))

    def load_selected_history_frame(self):
''',
    "Metoda update_history_details"
)

# 4. Resetam preview-ul dupa stergerea istoricului
replace_once(
    "        if reply == QMessageBox.Yes:\n            self.history_table.setRowCount(0)\n",
    """        if reply == QMessageBox.Yes:
            self.history_table.setRowCount(0)
            self.update_history_details()
""",
    "Resetarea preview-ului la Clear History"
)

# Validare inainte de backup si scriere
try:
    ast.parse(updated)
except SyntaxError as exc:
    sys.exit(f"PATCH ANULAT: eroare de sintaxa: {exc}")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
backup = backup_dir / (
    f"can_transmit_before_history_details_{datetime.now():%Y%m%d_%H%M%S}.py"
)

shutil.copy2(target, backup)
target.write_text(updated, encoding="utf-8")

print("======================================")
print(" CAN TRANSMIT - HISTORY DETAILS")
print("======================================")
print(f"Fisier: {target}")
print(f"Backup: {backup}")
print("Panou detalii sub tabel: OK")
print("Actualizare la selectarea randului: OK")
print("Timestamp / CAN ID / Frame Type: OK")
print("DLC / CAN Mode / Data Bytes / Source: OK")
print("Reset preview la Clear History: OK")
print("Sintaxa Python: OK")
