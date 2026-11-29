from pathlib import Path
from datetime import datetime
import shutil
import sys
import py_compile

files = [
    Path("gui/can_monitor.py"),
    Path("gui/can_transmit.py"),
    Path("gui/main_window.py"),
]

for path in files:
    if not path.exists():
        sys.exit(f"EROARE: Nu găsesc {path}")

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backups = {}

for path in files:
    backup = path.with_name(path.name + f".backup_dashboard_{stamp}")
    shutil.copy2(path, backup)
    backups[path] = backup
    print(f"Backup: {backup}")

def replace_once(content, old, new, filename):
    count = content.count(old)
    if count != 1:
        raise RuntimeError(
            f"{filename}: fragmentul trebuie să existe o singură dată; găsit: {count}"
        )
    return content.replace(old, new, 1)

try:
    # 1. CAN Monitor: semnal pentru mesajele RX
    p = Path("gui/can_monitor.py")
    s = p.read_text()

    s = replace_once(
        s,
        "    counters_updated = Signal(int, int)\n",
        "    counters_updated = Signal(int, int)\n"
        "    dashboard_message = Signal(object)\n",
        str(p),
    )

    s = replace_once(
        s,
        "        if not self.should_display_message(message):\n"
        "            self.update_traffic_status()\n"
        "            return False\n",
        "        if not self.should_display_message(message):\n"
        "            self.update_traffic_status()\n"
        "            return False\n\n"
        "        self.dashboard_message.emit(message)\n",
        str(p),
    )

    p.write_text(s)

    # 2. CAN Transmit: emite mesajul transmis, nu doar un semnal gol
    p = Path("gui/can_transmit.py")
    s = p.read_text()

    s = replace_once(
        s,
        "    frame_transmitted = Signal()\n",
        "    frame_transmitted = Signal(object)\n",
        str(p),
    )

    s = replace_once(
        s,
        "            self.frame_transmitted.emit()\n",
        "            self.frame_transmitted.emit(message)\n",
        str(p),
    )

    p.write_text(s)

    # 3. MainWindow: conectare RX și afișare în Dashboard
    p = Path("gui/main_window.py")
    s = p.read_text()

    s = replace_once(
        s,
        "        self.can_monitor.counters_updated.connect(\n"
        "            self.update_dashboard_can_counters\n"
        "        )\n",
        "        self.can_monitor.counters_updated.connect(\n"
        "            self.update_dashboard_can_counters\n"
        "        )\n"
        "        self.can_monitor.dashboard_message.connect(\n"
        "            lambda message: self.add_dashboard_traffic(message, \"RX\")\n"
        "        )\n",
        str(p),
    )

    old_methods = (
        "    def update_dashboard_can_counters(self, received, displayed):\n"
        "        self.frames_card.value_label.setText(str(received))\n\n"
        "    def update_dashboard_transmitted(self):\n"
        "        self.transmitted_count += 1\n"
        "        self.transmitted_card.value_label.setText(\n"
        "            str(self.transmitted_count)\n"
        "        )\n"
    )

    new_methods = (
        "    def add_dashboard_traffic(self, message, direction):\n"
        "        from PySide6.QtWidgets import QTableWidgetItem\n\n"
        "        table = self.traffic_table\n"
        "        if table.rowCount() >= 1000:\n"
        "            table.removeRow(0)\n\n"
        "        row = table.rowCount()\n"
        "        table.insertRow(row)\n\n"
        "        values = [\n"
        "            f\"{message.timestamp:.3f}\",\n"
        "            f\"{message.arbitration_id:08X}\",\n"
        "            str(message.dlc),\n"
        "            message.data.hex(\" \").upper(),\n"
        "            direction,\n"
        "        ]\n\n"
        "        for column, value in enumerate(values):\n"
        "            table.setItem(row, column, QTableWidgetItem(value))\n\n"
        "        table.scrollToBottom()\n\n"
        "    def update_dashboard_can_counters(self, received, displayed):\n"
        "        self.frames_card.value_label.setText(str(received))\n\n"
        "    def update_dashboard_transmitted(self, message):\n"
        "        self.transmitted_count += 1\n"
        "        self.transmitted_card.value_label.setText(\n"
        "            str(self.transmitted_count)\n"
        "        )\n"
        "        self.add_dashboard_traffic(message, \"TX\")\n"
    )

    s = replace_once(s, old_methods, new_methods, str(p))
    p.write_text(s)

    # Verificare sintaxă
    for path in files:
        py_compile.compile(str(path), doraise=True)
        print(f"Sintaxă OK: {path}")

    print("\nMODIFICARE APLICATĂ CU SUCCES.")

except Exception as error:
    print(f"\nEROARE: {error}")
    print("Restaurare automată din backup...")
    for path, backup in backups.items():
        shutil.copy2(backup, path)
        print(f"Restaurat: {path}")
    sys.exit(1)
