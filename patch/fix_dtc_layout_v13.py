from pathlib import Path
from datetime import datetime
import shutil
import re
import sys

target = Path("gui/uds_diagnostics.py")

if not target.exists():
    sys.exit("ERROR: Fișierul nu există.")

source = target.read_text(encoding="utf-8")

# Identifică exact linia header = ..., fără să confunde dtc_header.
pattern = re.compile(
    r"(?m)^([ \t]*)header = self\.dtc_table\.horizontalHeader\(\)[ \t]*$"
)

matches = list(pattern.finditer(source))

if len(matches) != 1:
    sys.exit(
        f"ERROR: Așteptam o singură configurare secundară, "
        f"am găsit {len(matches)}. Fișierul nu a fost modificat."
    )

match = matches[0]
indent = match.group(1)

# Identifică începutul liniei verticalHeader care încheie blocul.
end_pattern = re.compile(
    r"(?m)^[ \t]*self\.dtc_table\.verticalHeader\(\)"
    r"\.setSectionResizeMode\("
)

end_match = end_pattern.search(source, match.end())

if not end_match:
    sys.exit("ERROR: Nu am găsit finalul blocului DTC.")

replacement_lines = [
    "header = self.dtc_table.horizontalHeader()",
    "header.setFont(hex_font)",
    "",
    "# Distribuie automat toate cele 8 coloane.",
    "header.setMinimumSectionSize(28)",
    "header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)",
    "header.setStretchLastSection(False)",
    "",
    "self.dtc_table.setHorizontalScrollBarPolicy(",
    "    Qt.ScrollBarPolicy.ScrollBarAlwaysOff",
    ")",
    "self.dtc_table.setWordWrap(False)",
    "self.dtc_table.setTextElideMode(Qt.TextElideMode.ElideRight)",
    "",
]

replacement = "".join(
    indent + line + "\n" if line else "\n"
    for line in replacement_lines
)

updated = source[:match.start()] + replacement + source[end_match.start():]

# Verificare: blocul nou nu trebuie să conțină lățimi fixe.
new_match = pattern.search(updated)
new_end = end_pattern.search(updated, new_match.end())
new_block = updated[new_match.start():new_end.start()]

if "resizeSection(" in new_block or "column_widths" in new_block:
    sys.exit("ERROR: Au rămas lățimi fixe în configurarea secundară.")

# Verifică sintaxa direct în memorie, înainte de orice scriere.
try:
    compile(updated, str(target), "exec")
except SyntaxError as exc:
    sys.exit(
        f"ERROR sintaxă la linia {exc.lineno}: {exc.msg}. "
        "Fișierul original nu a fost modificat."
    )

# Backup și salvare numai după toate verificările.
backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)

backup = backup_dir / (
    f"uds_diagnostics_{datetime.now():%Y%m%d_%H%M%S}_v13.bak"
)

shutil.copy2(target, backup)
target.write_text(updated, encoding="utf-8")

print("SUCCESS: Patch V13 aplicat.")
print("Configurarea secundară DTC a fost corectată.")
print("Toate cele 8 coloane folosesc Stretch.")
print("Scroll orizontal dezactivat.")
print(f"Backup: {backup}")
print("Sintaxă Python: OK")
