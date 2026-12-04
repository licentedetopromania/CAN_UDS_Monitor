from pathlib import Path
from datetime import datetime
import re
import shutil
import sys
import textwrap

target = Path("gui/uds_diagnostics.py")
if not target.exists():
    sys.exit("ERROR: Rulează din rădăcina proiectului.")

source = target.read_text(encoding="utf-8")
original = source

def replace_once(pattern, replacement, text, label, flags=re.MULTILINE | re.DOTALL):
    updated, count = re.subn(pattern, replacement, text, count=1, flags=flags)
    if count != 1:
        sys.exit(f"ERROR: Nu am identificat în siguranță: {label}. Fișierul nu a fost scris.")
    return updated

# 1. Două rânduri pentru controalele DTC.
if "# DTC_CONTROLS_TWO_ROWS_V5" not in source:
    pattern = (
        r"(?m)^([ \t]*)# DTC_CONTROLS_TWO_ROWS_V4[ \t]*\n"
        r"[\s\S]*?"
        r"^[ \t]*dtc_card_layout\.addLayout\(freeze_frame_controls\)[ \t]*$"
    )

    match = re.search(pattern, source)
    if not match:
        sys.exit("ERROR: Markerul DTC V4 sau finalul blocului nu a fost găsit. Nimic nu a fost modificat.")

    indent = match.group(1)
    block = '''
# DTC_CONTROLS_TWO_ROWS_V5

# ROW 1: Status filter and primary DTC actions.
dtc_controls.setSpacing(8)
dtc_controls.addWidget(QLabel("Status Filter:"))
dtc_controls.addWidget(self.status_mask_combo)
dtc_controls.addWidget(self.read_dtc_button)
dtc_controls.addWidget(self.clear_dtc_button)
dtc_controls.addStretch()

# ROW 2: History, report and snapshot tools.
freeze_frame_controls = QHBoxLayout()
freeze_frame_controls.setSpacing(8)
freeze_frame_controls.addWidget(self.dtc_history_button)
freeze_frame_controls.addWidget(self.export_dtc_report_button)
freeze_frame_controls.addSpacing(12)
freeze_frame_controls.addWidget(QLabel("Snapshot Record:"))
freeze_frame_controls.addWidget(self.freeze_frame_record_spin)
freeze_frame_controls.addWidget(self.read_dtc_freeze_frame_button)
freeze_frame_controls.addStretch()

dtc_card_layout.addLayout(dtc_controls)
dtc_card_layout.addLayout(freeze_frame_controls)'''
    block = textwrap.dedent(block).strip("\n")
    block = "\n".join(indent + line if line else "" for line in block.splitlines())
    source = source[:match.start()] + block + source[match.end():]

# 2. Coloane compacte pentru tabelul DTC.
if "dtc_column_widths = (92, 66, 110, 160, 180, 95, 110, 80)" not in source:
    pattern = (
        r"(?m)^([ \t]*)self\.dtc_table\.horizontalHeader\(\)\.setSectionResizeMode\("
        r"\s*QHeaderView\.ResizeMode\.Stretch\s*\)"
    )
    match = re.search(pattern, source)
    if not match:
        sys.exit("ERROR: Setarea Stretch a tabelului DTC nu a fost găsită.")

    indent = match.group(1)
    block = '''
dtc_header = self.dtc_table.horizontalHeader()
dtc_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
dtc_header.setStretchLastSection(False)

# Lățimi compacte, aproximativ 893 px în total.
dtc_column_widths = (92, 66, 110, 160, 180, 95, 110, 80)
for column, width in enumerate(dtc_column_widths):
    dtc_header.resizeSection(column, width)

self.dtc_table.setHorizontalScrollBarPolicy(
    Qt.ScrollBarPolicy.ScrollBarAsNeeded
)
self.dtc_table.setWordWrap(False)
self.dtc_table.setTextElideMode(Qt.TextElideMode.ElideRight)'''
    block = textwrap.dedent(block).strip("\n")
    block = "\n".join(indent + line if line else "" for line in block.splitlines())
    source = source[:match.start()] + block + source[match.end():]

# Elimină o eventuală lățime minimă forțată.
source = re.sub(
    r"(?m)^[ \t]*self\.dtc_table\.setMinimumWidth\([^\n]*\)[ \t]*\n",
    "",
    source,
)

# 3. Stil dinamic pentru fereastra DTC History.
if "window_bg = theme.get(" not in source:
    pattern = (
        r'(?m)^([ \t]*)dialog\.setStyleSheet\("""'
        r'[\s\S]*?'
        r'^[ \t]*"""\)'
    )
    match = re.search(pattern, source)
    if not match:
        sys.exit("ERROR: Stilul dialogului DTC History nu a fost identificat.")

    indent = match.group(1)
    block = '''
# Culori preluate din tema activă a aplicației.
theme = getattr(self, "_response_log_theme", {}) or {}
window_bg = theme.get("background", theme.get("panel", "#F3F6FA"))
panel_bg = theme.get("panel", "#FFFFFF")
text_color = theme.get("text", "#172033")
muted_color = theme.get("muted", "#64748B")
border_color = theme.get("secondary", "#CBD5E1")
primary_color = theme.get("primary", "#2563EB")

dialog.setStyleSheet(f"""
    QDialog {{
        background-color: {window_bg};
        color: {text_color};
    }}
    QLabel {{
        color: {text_color};
    }}
    QLabel#historyTitle {{
        color: {text_color};
        font-size: 21px;
        font-weight: 700;
    }}
    QLabel#historySubtitle {{
        color: {muted_color};
        font-size: 11px;
    }}
    QFrame#summaryCard {{
        background-color: {panel_bg};
        border: 1px solid {border_color};
        border-radius: 9px;
    }}
    QLabel#summaryValue {{
        color: {text_color};
        font-size: 22px;
        font-weight: 700;
    }}
    QLabel#summaryCaption {{
        color: {muted_color};
        font-size: 10px;
    }}
    QTableWidget {{
        background-color: {panel_bg};
        alternate-background-color: {window_bg};
        color: {text_color};
        border: 1px solid {border_color};
        gridline-color: {border_color};
        selection-background-color: {primary_color};
        selection-color: white;
    }}
    QHeaderView::section {{
        background-color: {window_bg};
        color: {text_color};
        border: none;
        border-bottom: 1px solid {border_color};
        padding: 9px 6px;
        font-weight: 600;
    }}
    QTextEdit {{
        background-color: {panel_bg};
        color: {text_color};
        border: 1px solid {border_color};
        border-radius: 7px;
        padding: 9px;
        font-size: 12px;
    }}
    QPushButton {{
        background-color: {primary_color};
        color: white;
        border: none;
        border-radius: 6px;
        padding: 8px 18px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        background-color: {primary_color};
    }}
""")'''
    block = textwrap.dedent(block).strip("\n")
    block = "\n".join(indent + line if line else "" for line in block.splitlines())
    source = source[:match.start()] + block + source[match.end():]

# Etichete secundare adaptate temei.
source = source.replace(
    '''          section_label.setStyleSheet(
              "font-size: 11px; font-weight: 700; color: #475569;"
          )''',
    '''          section_label.setStyleSheet(
              f"font-size: 11px; font-weight: 700; color: {muted_color};"
          )''',
    1,
)
source = source.replace(
    '''          details_title.setStyleSheet(
              "font-size: 11px; font-weight: 700; color: #475569;"
          )''',
    '''          details_title.setStyleSheet(
              f"font-size: 11px; font-weight: 700; color: {muted_color};"
          )''',
    1,
)

if source == original:
    print("INFO: Nu există modificări noi de aplicat.")
    sys.exit(0)

# Verifică sintaxa înainte de backup și scriere.
try:
    compile(source, str(target), "exec")
except SyntaxError as error:
    sys.exit(f"ERROR de sintaxă în patch, linia {error.lineno}: {error.msg}. Fișierul original este neatins.")

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup = Path("backups") / f"uds_diagnostics_{timestamp}_v5.bak"
backup.parent.mkdir(exist_ok=True)
shutil.copy2(target, backup)
target.write_text(source, encoding="utf-8")

print("SUCCESS: DTC V5 aplicat.")
print(f"Backup: {backup}")
print("Sintaxă Python: OK")
