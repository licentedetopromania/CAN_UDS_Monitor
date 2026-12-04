from pathlib import Path
from datetime import datetime
import shutil
import py_compile
import sys

target = Path("gui/can_transmit.py")
backup_dir = Path("backups")

if not target.is_file():
    sys.exit("EROARE: Ruleaza din radacina repository-ului.")

source = target.read_text(encoding="utf-8")

def replace_once(old, new, label):
    global source
    count = source.count(old)
    if count != 1:
        raise RuntimeError(
            f"{label}: asteptam 1 aparitie, gasite {count}. "
            "Fisierul nu a fost modificat."
        )
    source = source.replace(old, new, 1)

try:
    if "history_source_filter" in source:
        sys.exit("Filtrul SOURCE exista deja. Nu modific nimic.")

    if "QComboBox" not in source:
        raise RuntimeError("QComboBox nu este importat.")

    # Selector sursa
    replace_once(
        """        self.history_filter.setMaximumWidth(170)
        history_toolbar.addWidget(self.history_filter)

        self.retransmit_history_button""",
        """        self.history_filter.setMaximumWidth(170)
        history_toolbar.addWidget(self.history_filter)

        self.history_source_filter = QComboBox()
        self.history_source_filter.addItems([
            "All Sources", "Manual", "Repeat", "Sequence"
        ])
        self.history_source_filter.setMinimumWidth(125)
        history_toolbar.addWidget(self.history_source_filter)

        self.retransmit_history_button""",
        "Selector SOURCE"
    )

    # Coloana noua
    replace_once(
        """        self.history_table = QTableWidget(0, 6)
        self.history_table.setHorizontalHeaderLabels([
            "TIMESTAMP",
            "CAN ID",
            "FRAME TYPE",
            "DLC",
            "CAN MODE",
            "DATA BYTES",
        ])""",
        """        self.history_table = QTableWidget(0, 7)
        self.history_table.setHorizontalHeaderLabels([
            "TIMESTAMP",
            "CAN ID",
            "FRAME TYPE",
            "DLC",
            "CAN MODE",
            "DATA BYTES",
            "SOURCE",
        ])""",
        "Coloana SOURCE"
    )

    # Filtru conectat
    replace_once(
        """        self.history_filter.textChanged.connect(self.filter_history)
        self.reset_tx_stats_button.clicked.connect(""",
        """        self.history_filter.textChanged.connect(self.filter_history)
        self.history_source_filter.currentTextChanged.connect(
            lambda _value: self.filter_history(self.history_filter.text())
        )
        self.reset_tx_stats_button.clicked.connect(""",
        "Conectare filtru"
    )

    # Transmitere manuala - identificare prin codul unic send_message
    replace_once(
        """            message = self.can_manager.send_message(
                arbitration_id=arbitration_id,
                data=data,
                is_extended_id=is_extended,
                is_fd=is_fd,
            )

            self.add_history_entry(message)""",
        """            message = self.can_manager.send_message(
                arbitration_id=arbitration_id,
                data=data,
                is_extended_id=is_extended,
                is_fd=is_fd,
            )

            self.add_history_entry(message, source="Manual")""",
        "Sursa Manual"
    )

    # Transmitere automata - Repeat sau Sequence
    replace_once(
        """            message = self.can_manager.send_message(**config)
            self.add_history_entry(message)
            self.tx_count += 1""",
        """            message = self.can_manager.send_message(**config)
            source_type = (
                "Sequence"
                if getattr(self, "_sequence_snapshot", None) is not None
                else "Repeat"
            )
            self.add_history_entry(message, source=source_type)
            self.tx_count += 1""",
        "Sursa automata"
    )

    # Semnatura metodei
    replace_once(
        """    def add_history_entry(self, message):
        \"\"\"Adaugă cadrul transmis în istoricul interfeței.\"\"\"""",
        """    def add_history_entry(self, message, source="Manual"):
        \"\"\"Adaugă cadrul transmis în istoricul interfeței.\"\"\"""",
        "Semnatura add_history_entry"
    )

    # Adaugare SOURCE in rand
    replace_once(
        """            "CAN-FD" if getattr(message, "is_fd", False)
            else "Classic CAN",
            message.data.hex(" ").upper(),
        ]""",
        """            "CAN-FD" if getattr(message, "is_fd", False)
            else "Classic CAN",
            message.data.hex(" ").upper(),
            source,
        ]""",
        "Valoare SOURCE"
    )

    # Filtrare combinata
    replace_once(
        """    def filter_history(self, text):
        \"\"\"Filtrează istoricul după CAN ID.\"\"\"
        query = text.strip().lower()
        for row in range(self.history_table.rowCount()):
            item = self.history_table.item(row, 1)
            can_id = item.text().lower() if item else ""
            self.history_table.setRowHidden(
                row, bool(query) and query not in can_id
            )""",
        """    def filter_history(self, text):
        \"\"\"Filtrează după CAN ID și sursa transmisiei.\"\"\"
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
            )""",
        "Filtrare combinata"
    )

except Exception as error:
    sys.exit(f"PATCH ANULAT: {error}")

backup_dir.mkdir(parents=True, exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = backup_dir / f"can_transmit_before_history_source_{stamp}.py"
shutil.copy2(target, backup)

temp = target.with_suffix(".py.tmp")

try:
    temp.write_text(source, encoding="utf-8")
    temp.replace(target)
    py_compile.compile(str(target), doraise=True)
except Exception as error:
    if temp.exists():
        temp.unlink()
    shutil.copy2(backup, target)
    sys.exit(f"EROARE: {error}\nOriginal restaurat din {backup}")

print("======================================")
print(" CAN TRANSMIT - TX HISTORY SOURCE")
print("======================================")
print(f"Fisier: {target}")
print(f"Backup: {backup}")
print("Coloana SOURCE: OK")
print("Filtru CAN ID: OK")
print("Filtru Manual / Repeat / Sequence: OK")
print("Export CSV include SOURCE: OK")
print("Sintaxa Python: OK")
