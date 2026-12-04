from pathlib import Path
import shutil
import subprocess
import sys
from datetime import datetime

TARGET = Path("gui/uds_diagnostics.py")
BACKUP_DIR = Path("backups")

if not TARGET.is_file():
    sys.exit("EROARE: gui/uds_diagnostics.py nu există.")

source = TARGET.read_text(encoding="utf-8")

if "_LiveDataWorker" in source:
    sys.exit("Live Data pare deja implementat. Nu modific nimic.")

BACKUP_DIR.mkdir(exist_ok=True)
backup = BACKUP_DIR / (
    f"uds_diagnostics_before_live_data_"
    f"{datetime.now().strftime('%Y%m%d_%H%M%S')}.py"
)
shutil.copy2(TARGET, backup)
print(f"Backup creat: {backup}")

def replace_once(old, new, description):
    global source
    count = source.count(old)
    if count != 1:
        raise RuntimeError(
            f"{description}: fragment găsit de {count} ori, "
            "în loc de exact o dată."
        )
    source = source.replace(old, new, 1)
    print(f"OK: {description}")

try:
    replace_once(
        "from PySide6.QtCore import Qt, QTimer, QSize, Signal, QRectF",
        "from PySide6.QtCore import Qt, QTimer, QSize, Signal, QRectF, QThread",
        "Import QThread",
    )

    replace_once(
        "    QLineEdit,\n)",
        "    QLineEdit,\n    QSpinBox,\n)",
        "Import QSpinBox",
    )

    worker = '''

class _LiveDataWorker(QThread):
    value_updated = Signal(int, str)
    status_updated = Signal(str)

    DIDS = (
        (0xF40C, "Engine RPM"),
        (0xF405, "Coolant Temperature"),
        (0xF40D, "Vehicle Speed"),
    )

    def __init__(self, can_manager, interval_ms, p2_timeout, parent=None):
        super().__init__(parent)
        self.can_manager = can_manager
        self.interval_ms = interval_ms
        self.p2_timeout = p2_timeout

    def run(self):
        uds = UDSManager(
            can_manager=self.can_manager,
            tx_id=0x7E0,
            rx_id=0x7E8,
            p2_timeout=self.p2_timeout,
        )

        while not self.isInterruptionRequested():
            if not self.can_manager.connected:
                self.status_updated.emit("CAN disconnected")
                break

            for did, description in self.DIDS:
                if self.isInterruptionRequested():
                    break

                if not self.can_manager.connected:
                    self.status_updated.emit("CAN disconnected")
                    return

                try:
                    response = uds.send_request(bytes([
                        0x22, (did >> 8) & 0xFF, did & 0xFF
                    ]))
                except RuntimeError as error:
                    if "tranzacție UDS activă" in str(error):
                        self.msleep(100)
                        continue

                    self.status_updated.emit(
                        f"{description}: {error}"
                    )
                    break
                except Exception as error:
                    self.status_updated.emit(
                        f"{description}: {error}"
                    )
                    break

                if not response or not response.get("positive"):
                    continue

                payload = response.get("payload", b"")
                if len(payload) < 3:
                    continue

                response_did = int.from_bytes(payload[:2], "big")
                if response_did != did:
                    continue

                data = payload[2:]

                if did == 0xF40C and len(data) == 2:
                    value = f"{int.from_bytes(data, 'big') / 4:.0f} RPM"
                elif did == 0xF405 and len(data) == 1:
                    value = f"{data[0] - 40} °C"
                elif did == 0xF40D and len(data) == 1:
                    value = f"{data[0]} km/h"
                else:
                    continue

                self.value_updated.emit(did, value)

            remaining = self.interval_ms
            while remaining > 0 and not self.isInterruptionRequested():
                delay = min(100, remaining)
                self.msleep(delay)
                remaining -= delay


'''

    replace_once(
        "class UDSDiagnostics(QWidget):",
        worker + "class UDSDiagnostics(QWidget):",
        "Worker Live Data",
    )

    replace_once(
        "        self.uds = None\n        self.security_seed = None",
        "        self.uds = None\n"
        "        self._live_data_worker = None\n"
        "        self._live_data_active = False\n"
        "        self._live_data_tester_was_active = False\n"
        "        self.security_seed = None",
        "Stare Live Data",
    )

    ui = '''
        # LIVE DATA CONTROLS
        live_data_layout = QHBoxLayout()
        live_data_layout.setSpacing(8)

        self.live_data_start_button = QPushButton("Start Live Data")
        self.live_data_stop_button = QPushButton("Stop Live Data")
        self.live_data_stop_button.setEnabled(False)

        self.live_data_interval_input = QSpinBox()
        self.live_data_interval_input.setRange(500, 10000)
        self.live_data_interval_input.setSingleStep(500)
        self.live_data_interval_input.setValue(2000)
        self.live_data_interval_input.setSuffix(" ms")

        self.live_data_status_label = QLabel("Live Data: Stopped")

        self.live_data_start_button.clicked.connect(self.start_live_data)
        self.live_data_stop_button.clicked.connect(self.stop_live_data)

        live_data_layout.addWidget(self.live_data_start_button)
        live_data_layout.addWidget(self.live_data_stop_button)
        live_data_layout.addWidget(self.live_data_interval_input)
        live_data_layout.addWidget(self.live_data_status_label)

        data_card_layout.addLayout(live_data_layout)

'''

    replace_once(
        "        data_card_layout.addLayout(ecu_values_layout)\n",
        "        data_card_layout.addLayout(ecu_values_layout)\n" + ui,
        "Controale Live Data în cardul ECU",
    )

    methods = '''

    # --------------------------------------------------
    # LIVE DATA - PERIODIC DID READING
    # --------------------------------------------------

    def start_live_data(self):
        if not self.can_manager.connected or self.can_manager.receiver is None:
            QMessageBox.warning(
                self, "Live Data", "Connect CAN before starting Live Data."
            )
            return

        if self._live_data_worker is not None and self._live_data_worker.isRunning():
            return

        self._live_data_tester_was_active = (
            self.tester_present_timer.isActive()
        )
        self.stop_automatic_tester_present(log_event=True)

        interval = self.live_data_interval_input.value()

        worker = _LiveDataWorker(
            self.can_manager,
            interval,
            self.ECU_RESPONSE_TIMEOUT_SECONDS,
            self,
        )
        worker.value_updated.connect(self._update_live_data_value)
        worker.status_updated.connect(self._update_live_data_status)
        worker.finished.connect(self._on_live_data_finished)

        self._live_data_worker = worker
        self._live_data_active = True

        self.live_data_start_button.setEnabled(False)
        self.live_data_stop_button.setEnabled(True)
        self.live_data_interval_input.setEnabled(False)
        self.live_data_status_label.setText("Live Data: Active")

        self.log(
            f"Live Data started; interval: {interval} ms."
        )
        worker.start()

    def stop_live_data(self):
        worker = self._live_data_worker

        if worker is None:
            return

        if worker.isRunning():
            worker.requestInterruption()
            if not worker.wait(6500):
                self.live_data_status_label.setText(
                    "Live Data: Waiting for UDS transaction"
                )
                return

        self._on_live_data_finished()

    def _on_live_data_finished(self):
        if not self._live_data_active:
            return

        worker = self._live_data_worker
        self._live_data_active = False
        self._live_data_worker = None

        self.live_data_start_button.setEnabled(
            self.can_manager.connected
        )
        self.live_data_stop_button.setEnabled(False)
        self.live_data_interval_input.setEnabled(True)
        self.live_data_status_label.setText("Live Data: Stopped")

        self.log("Live Data stopped.")

        if (
            self._live_data_tester_was_active
            and self.can_manager.connected
        ):
            self._live_data_tester_was_active = False
            self.toggle_automatic_tester_present()

    def _update_live_data_value(self, did, value):
        if did == 0xF40C:
            self.ecu_rpm_value_label.setText(
                f"Engine RPM: {value}"
            )
        elif did == 0xF405:
            self.ecu_temperature_value_label.setText(
                f"Coolant Temperature: {value}"
            )
        elif did == 0xF40D:
            self.ecu_speed_value_label.setText(
                f"Vehicle Speed: {value}"
            )

    def _update_live_data_status(self, message):
        self.live_data_status_label.setText(message)
        self.log(f"Live Data: {message}")

'''

    replace_once(
        "    def read_did(self, did, description):",
        methods + "    def read_did(self, did, description):",
        "Metode Live Data",
    )

    guard = '''        if self._live_data_active:
            self.log(
                "UDS command skipped: stop Live Data before "
                "sending another diagnostic request."
            )
            return None

'''

    replace_once(
        "    ):\n        uds = self.get_uds()\n",
        "    ):\n" + guard + "        uds = self.get_uds()\n",
        "Protecție comenzi manuale în timpul Live Data",
    )

    replace_once(
        "        if not enabled:\n            self.stop_automatic_tester_present(log_event=True)\n",
        "        if not enabled:\n"
        "            self.stop_live_data()\n"
        "            self.stop_automatic_tester_present(log_event=True)\n",
        "Oprire Live Data la deconectare",
    )

    replace_once(
        "        self.tester_present_timer.stop()\n"
        "        self.monitor_timer.stop()\n"
        "        self.roe_monitor_timer.stop()\n",
        "        self.stop_live_data()\n"
        "        self.tester_present_timer.stop()\n"
        "        self.monitor_timer.stop()\n"
        "        self.roe_monitor_timer.stop()\n",
        "Oprire Live Data la închiderea ferestrei",
    )

    TARGET.write_text(source, encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-m", "py_compile", str(TARGET)],
        capture_output=True, text=True,
    )
    if result.returncode:
        raise RuntimeError("py_compile a eșuat:\n" + result.stderr)

    result = subprocess.run(
        ["git", "diff", "--check"],
        capture_output=True, text=True,
    )
    if result.returncode:
        raise RuntimeError(
            "git diff --check a eșuat:\n" + result.stdout + result.stderr
        )

    print("\nSUCCESS: Live Data patch aplicat.")
    print(f"Backup: {backup}")
    print("py_compile: OK")
    print("git diff --check: OK")

except Exception as error:
    shutil.copy2(backup, TARGET)
    print(f"\nEROARE: {error}")
    print("Fișierul original a fost restaurat din backup.")
    sys.exit(1)
