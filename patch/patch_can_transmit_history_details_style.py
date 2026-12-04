from pathlib import Path
from datetime import datetime
import shutil
import ast
import sys

target = Path("gui/can_transmit.py")
source = target.read_text(encoding="utf-8")
updated = source

old_ui = '''        self.history_details_group = QGroupBox("SELECTED FRAME DETAILS")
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
'''

new_ui = '''        self.history_details_group = QGroupBox("FRAME INSPECTOR")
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
            self.history_details_layout.addWidget(
                card, row, column, row_span, column_span
            )
            self.history_detail_values[key] = value_label

        history_layout.addWidget(self.history_details_group)
'''

if updated.count(old_ui) != 1:
    sys.exit("PATCH ANULAT: nu am identificat exact panoul actual. Fisierul nu a fost modificat.")

updated = updated.replace(old_ui, new_ui, 1)

old_method = '''    def update_history_details(self):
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
'''

new_method = '''    def update_history_details(self):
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
'''

if updated.count(old_method) != 1:
    sys.exit("PATCH ANULAT: metoda update_history_details nu corespunde. Fisierul nu a fost modificat.")

updated = updated.replace(old_method, new_method, 1)

try:
    ast.parse(updated)
except SyntaxError as exc:
    sys.exit(f"PATCH ANULAT: eroare de sintaxa: {exc}")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
backup = backup_dir / (
    f"can_transmit_before_history_details_style_{datetime.now():%Y%m%d_%H%M%S}.py"
)

shutil.copy2(target, backup)
target.write_text(updated, encoding="utf-8")

print("======================================")
print(" TX HISTORY - DETAILS DESIGN")
print("======================================")
print(f"Backup: {backup}")
print("Carduri individuale: OK")
print("CAN ID evidentiat: OK")
print("Data Bytes monospace: OK")
print("Valori selectabile si copiabile: OK")
print("Layout adaptat pe coloane: OK")
print("Sintaxa Python: OK")
