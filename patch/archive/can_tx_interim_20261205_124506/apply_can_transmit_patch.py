from pathlib import Path
from datetime import datetime
import difflib
import os
import sys

source = Path("gui/can_transmit.py")

if not source.is_file():
    sys.exit("EROARE: Nu găsesc gui/can_transmit.py. Rulează scriptul din rădăcina proiectului.")

original = source.read_text(encoding="utf-8")
updated = original

def replace_once(old, new, description):
    global updated
    count = updated.count(old)
    if count != 1:
        raise RuntimeError(
            f"{description}: fragment găsit de {count} ori; era necesară o singură potrivire. "
            "Fișierul original nu a fost modificat."
        )
    updated = updated.replace(old, new, 1)
    print(f"[OK] {description}")

# 1. Preview: verifică managerul, conexiunea și CAN-FD.
replace_once(
    """            self._validate_payload_length(data, is_fd)

            preview = (
""",
    """            if self.can_manager is None:
                raise ValueError("CAN Manager nu este configurat.")
            if not self.can_manager.connected:
                raise ValueError("Magistrala CAN nu este conectată.")
            if is_fd and not getattr(
                self.can_manager, "can_fd_enabled", False
            ):
                raise ValueError(
                    "CAN-FD nu este activat pentru conexiunea curentă."
                )

            self._validate_payload_length(data, is_fd)

            preview = (
""",
    "Preview: verificări CAN și CAN-FD"
)

# 2. Reîmprospătează Preview-ul când este setat managerul CAN.
replace_once(
    """    def set_can_manager(self, can_manager):
        \"\"\"Setează managerul CAN utilizat pentru transmisie.\"\"\"
        self.can_manager = can_manager
""",
    """    def set_can_manager(self, can_manager):
        \"\"\"Setează managerul CAN utilizat pentru transmisie.\"\"\"
        self.can_manager = can_manager
        if hasattr(self, "manual_preview_label"):
            self._update_manual_preview()
""",
    "Actualizare Preview după setarea managerului CAN"
)

# 3. Confirmare înainte de Repeat nelimitat.
replace_once(
    """        self.repeat_limit = self.repeat_count.value()
        self.repeat_remaining = self.repeat_limit
""",
    """        self.repeat_limit = self.repeat_count.value()

        if self.repeat_limit == 0:
            reply = QMessageBox.question(
                self,
                "Confirmare Repeat nelimitat",
                "Repeat este setat pe nelimitat (0). "
                "Transmisia va continua până când o oprești manual. "
                "Dorești să continui?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return

        self.repeat_remaining = self.repeat_limit
""",
    "Confirmare Repeat nelimitat"
)

# 4. Oprește timerele la închiderea ferestrei.
replace_once(
    """    def eventFilter(self, watched, event):
        return super().eventFilter(watched, event)

    def apply_theme(self, colors):
""",
    """    def eventFilter(self, watched, event):
        return super().eventFilter(watched, event)

    def closeEvent(self, event):
        self.stop_automatic_tx()
        if hasattr(self, "tx_stats_timer"):
            self.tx_stats_timer.stop()
        super().closeEvent(event)

    def apply_theme(self, colors):
""",
    "Oprire timere la închiderea ferestrei"
)

# Verifică sintaxa înainte de orice scriere.
try:
    compile(updated, str(source), "exec")
except SyntaxError as error:
    sys.exit(f"EROARE de sintaxă: {error}. Originalul a rămas nemodificat.")

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup_dir = Path("backups")
patch_dir = Path("patch")
backup_dir.mkdir(exist_ok=True)
patch_dir.mkdir(exist_ok=True)

backup = backup_dir / f"can_transmit.py.{timestamp}.bak"
patch_file = patch_dir / f"can_transmit_{timestamp}.diff"

diff = difflib.unified_diff(
    original.splitlines(keepends=True),
    updated.splitlines(keepends=True),
    fromfile="gui/can_transmit.py (original)",
    tofile="gui/can_transmit.py (modificat)",
)

# Scrie backup-ul și patch-ul înainte de înlocuirea fișierului.
backup.write_text(original, encoding="utf-8")
patch_file.write_text("".join(diff), encoding="utf-8")

temporary = source.with_name(source.name + ".tmp")
try:
    temporary.write_text(updated, encoding="utf-8")
    os.replace(temporary, source)
except Exception:
    if temporary.exists():
        temporary.unlink()
    backup.unlink(missing_ok=True)
    patch_file.unlink(missing_ok=True)
    raise

print("\nPATCH APLICAT CU SUCCES.")
print(f"Fișier modificat: {source}")
print(f"Backup:          {backup}")
print(f"Patch:            {patch_file}")
print("\nVerificare sintaxă: OK")
