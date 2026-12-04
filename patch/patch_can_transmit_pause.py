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
original = source

def replace_once(old, new, label):
    global source
    count = source.count(old)
    if count != 1:
        raise RuntimeError(
            f"{label}: asteptam 1 aparitie, gasite {count}. "
            "Nu s-a modificat fisierul."
        )
    source = source.replace(old, new, 1)

try:
    if "self.repeat_pause_button" in source:
        sys.exit("Pause/Resume exista deja. Nu modific nimic.")

    # 1. Stari interne
    replace_once(
        "        self.repeat_timer = QTimer(self)",
        """        self._repeat_paused = False
        self._sequence_paused = False
        self._repeat_remaining_ms = 0
        self._sequence_remaining_ms = 0
        self._repeat_resume_pending = False

        self.repeat_timer = QTimer(self)""",
        "Initializare timer"
    )

    # 2. Butoane Repeat
    replace_once(
        """        self.repeat_stop_button = QPushButton("Stop")
        self.repeat_stop_button.setProperty("canRole", "danger")
        self.repeat_stop_button.setEnabled(False)

        for button in (
            self.repeat_start_button, self.repeat_stop_button
        ):""",
        """        self.repeat_pause_button = QPushButton("Pause")
        self.repeat_resume_button = QPushButton("Resume")
        self.repeat_pause_button.setEnabled(False)
        self.repeat_resume_button.setEnabled(False)

        self.repeat_stop_button = QPushButton("Stop")
        self.repeat_stop_button.setProperty("canRole", "danger")
        self.repeat_stop_button.setEnabled(False)

        for button in (
            self.repeat_start_button,
            self.repeat_pause_button,
            self.repeat_resume_button,
            self.repeat_stop_button
        ): """.rstrip(),
        "Butoane Repeat"
    )

    # 3. Butoane Sequence
    replace_once(
        """        self.sequence_start_button = QPushButton("Start Sequence")
        self.sequence_start_button.setProperty("canRole", "success")
        self.sequence_stop_button = QPushButton("Stop Sequence")
        self.sequence_stop_button.setProperty("canRole", "danger")
        self.sequence_stop_button.setEnabled(False)
        sequence_run.addWidget(self.sequence_start_button)
        sequence_run.addWidget(self.sequence_stop_button)""",
        """        self.sequence_start_button = QPushButton("Start Sequence")
        self.sequence_start_button.setProperty("canRole", "success")

        self.sequence_pause_button = QPushButton("Pause")
        self.sequence_resume_button = QPushButton("Resume")
        self.sequence_pause_button.setEnabled(False)
        self.sequence_resume_button.setEnabled(False)

        self.sequence_stop_button = QPushButton("Stop Sequence")
        self.sequence_stop_button.setProperty("canRole", "danger")
        self.sequence_stop_button.setEnabled(False)

        sequence_run.addWidget(self.sequence_start_button)
        sequence_run.addWidget(self.sequence_pause_button)
        sequence_run.addWidget(self.sequence_resume_button)
        sequence_run.addWidget(self.sequence_stop_button)""",
        "Butoane Sequence"
    )

    # 4. Conectare butoane
    replace_once(
        """        self.repeat_start_button.clicked.connect(self.start_repeat)
        self.repeat_stop_button.clicked.connect(self.stop_automatic_tx)""",
        """        self.repeat_start_button.clicked.connect(self.start_repeat)
        self.repeat_pause_button.clicked.connect(self.pause_repeat)
        self.repeat_resume_button.clicked.connect(self.resume_repeat)
        self.repeat_stop_button.clicked.connect(self.stop_automatic_tx)""",
        "Conectare Repeat"
    )

    replace_once(
        """        self.sequence_start_button.clicked.connect(self.start_sequence)
        self.sequence_stop_button.clicked.connect(self.stop_automatic_tx)""",
        """        self.sequence_start_button.clicked.connect(self.start_sequence)
        self.sequence_pause_button.clicked.connect(self.pause_sequence)
        self.sequence_resume_button.clicked.connect(self.resume_sequence)
        self.sequence_stop_button.clicked.connect(self.stop_automatic_tx)""",
        "Conectare Sequence"
    )

    # 5. Start Repeat
    replace_once(
        """        self.repeat_limit = self.repeat_count.value()
        self.repeat_remaining = self.repeat_limit
        self.repeat_timer.setInterval(self.repeat_interval.value())
        self.repeat_start_button.setEnabled(False)
        self.repeat_stop_button.setEnabled(True)""",
        """        self.repeat_limit = self.repeat_count.value()
        self.repeat_remaining = self.repeat_limit
        self._repeat_paused = False
        self._repeat_remaining_ms = 0
        self._repeat_resume_pending = False
        self.repeat_timer.setInterval(self.repeat_interval.value())
        self.repeat_start_button.setEnabled(False)
        self.repeat_pause_button.setEnabled(True)
        self.repeat_resume_button.setEnabled(False)
        self.repeat_stop_button.setEnabled(True)""",
        "Start Repeat"
    )

    # 6. Repeat Pause/Resume
    replace_once(
        """    def _repeat_tick(self):
        if not self.repeat_timer.isActive():
            return

        snapshot = getattr(self, "_repeat_frame_snapshot", None)""",
        """    def pause_repeat(self):
        if self._repeat_paused or not self.repeat_timer.isActive():
            return

        self._repeat_remaining_ms = max(
            1, self.repeat_timer.remainingTime()
        )
        self.repeat_timer.stop()
        self._repeat_paused = True

        self.repeat_pause_button.setEnabled(False)
        self.repeat_resume_button.setEnabled(True)
        self.repeat_status.setText("REPEAT STATUS: PAUSED")

    def resume_repeat(self):
        if not self._repeat_paused:
            return

        if self.can_manager is None or not self.can_manager.connected:
            self.show_error("Conexiunea CAN nu este disponibila.")
            self.stop_automatic_tx()
            self.repeat_status.setText("REPEAT STATUS: ERROR")
            return

        remaining = max(1, self._repeat_remaining_ms)
        self._repeat_paused = False
        self._repeat_remaining_ms = 0
        self._repeat_resume_pending = True

        self.repeat_timer.start(remaining)
        self.repeat_pause_button.setEnabled(True)
        self.repeat_resume_button.setEnabled(False)
        self.repeat_status.setText("REPEAT STATUS: RUNNING")

    def _repeat_tick(self):
        if not self.repeat_timer.isActive() or self._repeat_paused:
            return

        if self._repeat_resume_pending:
            self._repeat_resume_pending = False
            self.repeat_timer.setInterval(self.repeat_interval.value())

        snapshot = getattr(self, "_repeat_frame_snapshot", None)""",
        "Metode Repeat Pause/Resume"
    )

    # 7. Start Sequence
    replace_once(
        """        self.sequence_index = 0
        self.sequence_progress.setRange(0, len(snapshot))
        self.sequence_progress.setValue(0)
        self.sequence_start_button.setEnabled(False)
        self.sequence_stop_button.setEnabled(True)""",
        """        self.sequence_index = 0
        self._sequence_paused = False
        self._sequence_remaining_ms = 0
        self.sequence_progress.setRange(0, len(snapshot))
        self.sequence_progress.setValue(0)
        self.sequence_start_button.setEnabled(False)
        self.sequence_pause_button.setEnabled(True)
        self.sequence_resume_button.setEnabled(False)
        self.sequence_stop_button.setEnabled(True)""",
        "Start Sequence"
    )

    # 8. Sequence Pause/Resume
    replace_once(
        """    def _sequence_tick(self):
        snapshot = getattr(self, "_sequence_snapshot", None)""",
        """    def pause_sequence(self):
        if self._sequence_paused or not self.sequence_timer.isActive():
            return

        self._sequence_remaining_ms = max(
            1, self.sequence_timer.remainingTime()
        )
        self.sequence_timer.stop()
        self._sequence_paused = True

        self.sequence_pause_button.setEnabled(False)
        self.sequence_resume_button.setEnabled(True)
        self.sequence_status.setText("SEQUENCE STATUS: PAUSED")

    def resume_sequence(self):
        if not self._sequence_paused:
            return

        if self.can_manager is None or not self.can_manager.connected:
            self.show_error("Conexiunea CAN nu este disponibila.")
            self.stop_automatic_tx()
            self.sequence_status.setText("SEQUENCE STATUS: ERROR")
            return

        remaining = max(1, self._sequence_remaining_ms)
        self._sequence_paused = False
        self._sequence_remaining_ms = 0

        self.sequence_timer.start(remaining)
        self.sequence_pause_button.setEnabled(True)
        self.sequence_resume_button.setEnabled(False)
        self.sequence_status.setText("SEQUENCE STATUS: RUNNING")

    def _sequence_tick(self):
        if self._sequence_paused:
            return

        snapshot = getattr(self, "_sequence_snapshot", None)""",
        "Metode Sequence Pause/Resume"
    )

    # 9. Stop complet, inclusiv din stare PAUSED
    replace_once(
        """    def stop_automatic_tx(self):
        repeat_was_active = self.repeat_timer.isActive()
        sequence_was_active = self.sequence_timer.isActive()

        self.repeat_timer.stop()
        self.sequence_timer.stop()
        self._repeat_frame_snapshot = None
        self._sequence_snapshot = None

        self.repeat_start_button.setEnabled(True)
        self.repeat_stop_button.setEnabled(False)
        self.sequence_start_button.setEnabled(True)
        self.sequence_stop_button.setEnabled(False)

        if repeat_was_active:
            self.repeat_status.setText("REPEAT STATUS: STOPPED")

        if sequence_was_active:
            self.sequence_status.setText("SEQUENCE STATUS: STOPPED")""",
        """    def stop_automatic_tx(self):
        repeat_was_active = (
            self.repeat_timer.isActive()
            or self._repeat_paused
            or getattr(self, "_repeat_frame_snapshot", None) is not None
        )
        sequence_was_active = (
            self.sequence_timer.isActive()
            or self._sequence_paused
            or getattr(self, "_sequence_snapshot", None) is not None
        )

        self.repeat_timer.stop()
        self.sequence_timer.stop()

        self._repeat_frame_snapshot = None
        self._sequence_snapshot = None
        self._repeat_paused = False
        self._sequence_paused = False
        self._repeat_remaining_ms = 0
        self._sequence_remaining_ms = 0
        self._repeat_resume_pending = False

        self.repeat_start_button.setEnabled(True)
        self.repeat_pause_button.setEnabled(False)
        self.repeat_resume_button.setEnabled(False)
        self.repeat_stop_button.setEnabled(False)

        self.sequence_start_button.setEnabled(True)
        self.sequence_pause_button.setEnabled(False)
        self.sequence_resume_button.setEnabled(False)
        self.sequence_stop_button.setEnabled(False)

        if repeat_was_active:
            self.repeat_status.setText("REPEAT STATUS: STOPPED")

        if sequence_was_active:
            self.sequence_status.setText("SEQUENCE STATUS: STOPPED")""",
        "Stop Automatic TX"
    )

except Exception as error:
    sys.exit(f"PATCH ANULAT: {error}")

# Backup numai dupa ce toate blocurile au fost validate.
backup_dir.mkdir(parents=True, exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = backup_dir / f"can_transmit_before_pause_{stamp}.py"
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
print(" CAN TRANSMIT PAUSE / RESUME")
print("======================================")
print(f"Fisier modificat: {target}")
print(f"Backup: {backup}")
print("Repeat: Pause / Resume / Stop")
print("Sequence: Pause / Resume / Stop")
print("Sintaxa Python: OK")
