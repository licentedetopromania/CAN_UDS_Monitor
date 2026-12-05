from pathlib import Path
from datetime import datetime
import difflib
import shutil
import sys

target = Path("gui/uds_diagnostics.py")
if not target.exists():
    sys.exit("Rulează din rădăcina proiectului.")

original = target.read_text(encoding="utf-8")
updated = original

def replace_once(old, new, label):
    global updated
    count = updated.count(old)
    if count != 1:
        sys.exit(f"{label}: găsite {count} apariții, așteptam 1.")
    updated = updated.replace(old, new, 1)

pause_style = '''
            QPushButton {
                background-color: #D97706;
                color: white;
                border: 1px solid #B45309;
                border-radius: 6px;
                padding: 8px 14px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #B45309; }
            QPushButton:pressed { background-color: #92400E; }
            QPushButton:disabled { background-color: #64748B; }
        '''

resume_style = '''
            QPushButton {
                background-color: #2563EB;
                color: white;
                border: 1px solid #1D4ED8;
                border-radius: 6px;
                padding: 8px 14px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #1D4ED8; }
            QPushButton:pressed { background-color: #1E40AF; }
            QPushButton:disabled { background-color: #64748B; }
        '''

clear_style = '''
            QPushButton {
                background-color: #64748B;
                color: white;
                border: 1px solid #475569;
                border-radius: 6px;
                padding: 8px 14px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #475569; }
            QPushButton:pressed { background-color: #334155; }
            QPushButton:disabled { background-color: #94A3B8; }
        '''

replace_once(
'''        self.live_data_pause_button = QPushButton("Pause")
        self.live_data_pause_button.setEnabled(False)
        self.live_data_pause_button.clicked.connect(
            self.toggle_live_data_pause
        )

        self.live_data_clear_button = QPushButton("Clear History")
        self.live_data_clear_button.clicked.connect(
            self.clear_live_data_history
        )''',
'''        self.live_data_pause_button = QPushButton("Pause")
        self.live_data_pause_button.setEnabled(False)
        self.live_data_pause_button.setStyleSheet("""
''' + pause_style + '''
        """)
        self.live_data_pause_button.clicked.connect(
            self.toggle_live_data_pause
        )

        self.live_data_clear_button = QPushButton("Clear History")
        self.live_data_clear_button.setStyleSheet("""
''' + clear_style + '''
        """)
        self.live_data_clear_button.clicked.connect(
            self.clear_live_data_history
        )''',
"stilurile inițiale"
)

replace_once(
'''            self.live_data_pause_button.setText("Resume")
            self._set_live_data_status(''',
'''            self.live_data_pause_button.setText("Resume")
            self.live_data_pause_button.setStyleSheet("""
''' + resume_style + '''
            """)
            self._set_live_data_status(''',
"stilul Resume"
)

replace_once(
'''            self.live_data_pause_button.setText("Pause")
            self._set_live_data_status(''',
'''            self.live_data_pause_button.setText("Pause")
            self.live_data_pause_button.setStyleSheet("""
''' + pause_style + '''
            """)
            self._set_live_data_status(''',
"revenirea la stilul Pause"
)

backup = Path("backups") / (
    f"uds_diagnostics_{datetime.now().strftime('%Y%m%d_%H%M%S')}.py"
)
backup.parent.mkdir(exist_ok=True)
shutil.copy2(target, backup)

patch_path = Path("patch/001_live_data_button_styles.patch")
diff = difflib.unified_diff(
    original.splitlines(True),
    updated.splitlines(True),
    fromfile="a/gui/uds_diagnostics.py",
    tofile="b/gui/uds_diagnostics.py",
)
patch_path.write_text("".join(diff), encoding="utf-8")

print(f"Backup: {backup}")
print(f"Patch: {patch_path}")
print("Patch generat.")
