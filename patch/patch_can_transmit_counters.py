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
    # Repeat: contor initial
    replace_once(
        """        self.repeat_limit = self.repeat_count.value()
        self.repeat_remaining = self.repeat_limit
        self._repeat_paused = False""",
        """        self.repeat_limit = self.repeat_count.value()
        self.repeat_remaining = self.repeat_limit
        self.repeat_sent_count = 0
        self._repeat_paused = False""",
        "Initializare contor Repeat"
    )

    # Repeat: blocheaza Start Sequence
    replace_once(
        """        self.repeat_start_button.setEnabled(False)
        self.repeat_pause_button.setEnabled(True)""",
        """        self.repeat_start_button.setEnabled(False)
        self.sequence_start_button.setEnabled(False)
        self.repeat_pause_button.setEnabled(True)""",
        "Blocare Sequence la pornirea Repeat"
    )

    # Repeat: afisare contor la pornire
    replace_once(
        """        self.repeat_status.setText("REPEAT STATUS: RUNNING")
        self.repeat_timer.start()""",
        """        repeat_total = (
            str(self.repeat_limit) if self.repeat_limit > 0 else "∞"
        )
        self.repeat_status.setText(
            f"REPEAT STATUS: RUNNING | SENT: 0/{repeat_total}"
        )
        self.repeat_timer.start()""",
        "Status initial Repeat"
    )

    # Repeat: actualizare contor dupa transmitere
    replace_once(
        """        if self.repeat_remaining > 0:
            self.repeat_remaining -= 1

        if self.repeat_remaining == 0 and self.repeat_limit > 0:""",
        """        self.repeat_sent_count += 1

        if self.repeat_remaining > 0:
            self.repeat_remaining -= 1

        repeat_total = (
            str(self.repeat_limit) if self.repeat_limit > 0 else "∞"
        )
        remaining_text = (
            str(self.repeat_remaining)
            if self.repeat_limit > 0 else "∞"
        )
        self.repeat_status.setText(
            f"REPEAT STATUS: RUNNING | "
            f"SENT: {self.repeat_sent_count}/{repeat_total} | "
            f"LEFT: {remaining_text}"
        )

        if self.repeat_remaining == 0 and self.repeat_limit > 0:""",
        "Contor Repeat la fiecare cadru"
    )

    replace_once(
        """            self.repeat_status.setText("REPEAT STATUS: COMPLETED")""",
        """            self.repeat_status.setText(
                f"REPEAT STATUS: COMPLETED | SENT: {self.repeat_sent_count}"
            )""",
        "Status final Repeat"
    )

    # Sequence: contor initial
    replace_once(
        """        self.sequence_index = 0
        self._sequence_paused = False""",
        """        self.sequence_index = 0
        self.sequence_sent_count = 0
        self._sequence_paused = False""",
        "Initializare contor Sequence"
    )

    # Sequence: blocheaza Start Repeat
    replace_once(
        """        self.sequence_start_button.setEnabled(False)
        self.sequence_pause_button.setEnabled(True)""",
        """        self.sequence_start_button.setEnabled(False)
        self.repeat_start_button.setEnabled(False)
        self.sequence_pause_button.setEnabled(True)""",
        "Blocare Repeat la pornirea Sequence"
    )

    # Sequence: status initial
    replace_once(
        """        self.sequence_status.setText("SEQUENCE STATUS: RUNNING")
        self._sequence_tick()""",
        """        self.sequence_status.setText(
            f"SEQUENCE STATUS: RUNNING | SENT: 0/{len(snapshot)}"
        )
        self._sequence_tick()""",
        "Status initial Sequence"
    )

    # Sequence: status dupa fiecare cadru transmis
    replace_once(
        """        self.sequence_index += 1
        self.sequence_progress.setValue(self.sequence_index)
        self.sequence_timer.start(frame["delay_ms"])""",
        """        self.sequence_index += 1
        self.sequence_sent_count += 1
        self.sequence_progress.setValue(self.sequence_index)
        self.sequence_status.setText(
            f"SEQUENCE STATUS: RUNNING | "
            f"SENT: {self.sequence_sent_count} | "
            f"STEP: {self.sequence_index}/{len(snapshot)}"
        )
        self.sequence_timer.start(frame["delay_ms"])""",
        "Contor Sequence la fiecare cadru"
    )

    replace_once(
        """                self.sequence_status.setText("SEQUENCE STATUS: COMPLETED")""",
        """                self.sequence_status.setText(
                    f"SEQUENCE STATUS: COMPLETED | "
                    f"SENT: {self.sequence_sent_count}"
                )""",
        "Status final Sequence"
    )

except Exception as error:
    sys.exit(f"PATCH ANULAT: {error}")

backup_dir.mkdir(parents=True, exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = backup_dir / f"can_transmit_before_counters_{stamp}.py"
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
print(" CAN TRANSMIT - COUNTERS")
print("======================================")
print(f"Fisier modificat: {target}")
print(f"Backup: {backup}")
print("Blocare transmitere automata simultana: OK")
print("Contor cadre Repeat: OK")
print("Contor cadre Sequence: OK")
print("Sintaxa Python: OK")
