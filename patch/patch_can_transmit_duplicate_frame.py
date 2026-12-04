from pathlib import Path
from datetime import datetime
import ast
import shutil
import sys

target = Path("gui/can_transmit.py")

if not target.exists():
    sys.exit("ERROR: gui/can_transmit.py not found")

source = target.read_text(encoding="utf-8")

def replace_once(old, new, description):
    global source
    count = source.count(old)
    if count != 1:
        sys.exit(
            f"ERROR: {description}: expected 1 occurrence, found {count}. "
            "No changes made."
        )
    source = source.replace(old, new, 1)

# 1. Add the Duplicate button.
replace_once(
    '        self.sequence_remove_button = QPushButton("Remove Selected")\n'
    '        self.sequence_remove_button.setProperty("canRole", "danger")\n',
    '        self.sequence_remove_button = QPushButton("Remove Selected")\n'
    '        self.sequence_remove_button.setProperty("canRole", "danger")\n'
    '        self.sequence_duplicate_button = QPushButton("Duplicate Selected")\n'
    '        self.sequence_duplicate_button.setProperty("canRole", "success")\n',
    "Duplicate button declaration"
)

# 2. Add it to the toolbar.
replace_once(
    '            self.sequence_remove_button,\n'
    '            self.sequence_up_button,\n',
    '            self.sequence_remove_button,\n'
    '            self.sequence_duplicate_button,\n'
    '            self.sequence_up_button,\n',
    "Duplicate button toolbar"
)

# 3. Connect the button.
replace_once(
    '        self.sequence_remove_button.clicked.connect(\n'
    '            self.remove_sequence_frame\n'
    '        )\n',
    '        self.sequence_remove_button.clicked.connect(\n'
    '            self.remove_sequence_frame\n'
    '        )\n'
    '        self.sequence_duplicate_button.clicked.connect(\n'
    '            self.duplicate_sequence_frame\n'
    '        )\n',
    "Duplicate button signal"
)

# 4. Add the duplication method before remove_sequence_frame.
replace_once(
    '    def remove_sequence_frame(self):\n',
    '    def duplicate_sequence_frame(self):\n'
    '        row = self.sequence_table.currentRow()\n'
    '        if row < 0:\n'
    '            self.show_error("Select a sequence frame to duplicate.")\n'
    '            return\n'
    '\n'
    '        table = self.sequence_table\n'
    '        new_row = row + 1\n'
    '        values = []\n'
    '        for column in range(table.columnCount()):\n'
    '            item = table.item(row, column)\n'
    '            values.append(item.text() if item is not None else "")\n'
    '\n'
    '        table.insertRow(new_row)\n'
    '        for column, value in enumerate(values):\n'
    '            table.setItem(new_row, column, QTableWidgetItem(value))\n'
    '\n'
    '        table.setCurrentCell(new_row, 0)\n'
    '        table.selectRow(new_row)\n'
    '\n'
    '    def remove_sequence_frame(self):\n',
    "Duplicate method"
)

try:
    ast.parse(source)
except SyntaxError as exc:
    sys.exit(f"ERROR: Syntax validation failed: {exc}")

backup = Path("backups") / (
    "can_transmit_before_duplicate_"
    + datetime.now().strftime("%Y%m%d_%H%M%S")
    + ".py"
)
backup.parent.mkdir(parents=True, exist_ok=True)
shutil.copy2(target, backup)

target.write_text(source, encoding="utf-8")

print("Duplicate Selected added successfully.")
print(f"Backup: {backup}")
print("Python syntax: OK")
