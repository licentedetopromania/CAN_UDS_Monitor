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
    replace_once(
        """        self.statistics_layout.addLayout(stats_grid)
        self.statistics_layout.addStretch()""",
        """        self.statistics_layout.addLayout(stats_grid)

        stats_actions = QHBoxLayout()
        stats_actions.addStretch()
        self.reset_tx_stats_button = QPushButton("Reset Statistics")
        self.reset_tx_stats_button.setMinimumHeight(34)
        stats_actions.addWidget(self.reset_tx_stats_button)
        self.statistics_layout.addLayout(stats_actions)
        self.statistics_layout.addStretch()""",
        "Buton Reset Statistics"
    )

    replace_once(
        """        self.history_filter.textChanged.connect(self.filter_history)""",
        """        self.history_filter.textChanged.connect(self.filter_history)
        self.reset_tx_stats_button.clicked.connect(
            self.reset_tx_statistics
        )""",
        "Conectare Reset Statistics"
    )

    replace_once(
        """        self.repeat_start_button.setEnabled(False)
        self.sequence_start_button.setEnabled(False)
        self.repeat_pause_button.setEnabled(True)""",
        """        self.repeat_start_button.setEnabled(False)
        self.sequence_start_button.setEnabled(False)
        self.reset_tx_stats_button.setEnabled(False)
        self.repeat_pause_button.setEnabled(True)""",
        "Blocare reset la Repeat"
    )

    replace_once(
        """        self.sequence_start_button.setEnabled(False)
        self.repeat_start_button.setEnabled(False)
        self.sequence_pause_button.setEnabled(True)""",
        """        self.sequence_start_button.setEnabled(False)
        self.repeat_start_button.setEnabled(False)
        self.reset_tx_stats_button.setEnabled(False)
        self.sequence_pause_button.setEnabled(True)""",
        "Blocare reset la Sequence"
    )

    replace_once(
        """        self.sequence_stop_button.setEnabled(False)

        if repeat_was_active:""",
        """        self.sequence_stop_button.setEnabled(False)
        self.reset_tx_stats_button.setEnabled(True)

        if repeat_was_active:""",
        "Reactivare reset dupa Stop"
    )

    replace_once(
        """    def _refresh_tx_statistics(self):
        if not hasattr(self, "tx_frames_value"):
            return""",
        """    def reset_tx_statistics(self):
        # Nu resetam statisticile in timpul unei transmisii automate.
        if (
            self.repeat_timer.isActive()
            or self.sequence_timer.isActive()
            or self._repeat_paused
            or self._sequence_paused
        ):
            return

        self.tx_count = 0
        self.tx_errors = 0
        self.tx_validation_errors = 0
        self.tx_started_at = datetime.now()
        self._refresh_tx_statistics()

        self.status_label.setText("TX statistics reset.")
        self.status_label.setStyleSheet(
            "font-family: Menlo, monospace; font-size: 14px; "
            "color: #4CAF50; padding: 4px 8px; font-weight: 600;"
        )

    def _refresh_tx_statistics(self):
        if not hasattr(self, "tx_frames_value"):
            return""",
        "Metoda reset statistici"
    )

except Exception as error:
    sys.exit(f"PATCH ANULAT: {error}")

backup_dir.mkdir(parents=True, exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = backup_dir / f"can_transmit_before_reset_stats_{stamp}.py"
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
print(" CAN TRANSMIT - RESET STATISTICS")
print("======================================")
print(f"Fisier: {target}")
print(f"Backup: {backup}")
print("Buton Reset Statistics: OK")
print("Protectie in timpul transmisiei automate: OK")
print("Reset contoare si uptime: OK")
print("Sintaxa Python: OK")
