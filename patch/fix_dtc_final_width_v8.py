from pathlib import Path
from datetime import datetime
import shutil
import py_compile
import sys

target = Path("gui/uds_diagnostics.py")
if not target.exists():
    sys.exit("ERROR: Fișierul nu există.")

source = target.read_text(encoding="utf-8")

start_marker = "          # DTC_TABLE_LAYOUT_PATCH_V2"
end_marker = "          self.dtc_table.verticalHeader().setSectionResizeMode("

start = source.find(start_marker)
end = source.find(end_marker, start)

if start < 0 or end < 0:
    sys.exit("ERROR: Nu am găsit blocul DTC. Fișierul nu a fost modificat.")

end_line = source.find("\n", end)
if end_line < 0:
    end_line = len(source)

new_block = """          # DTC_TABLE_LAYOUT_PATCH_V8
          # Configurare compacta, fara scroll orizontal.
          self.dtc_table.setFont(hex_font)
          self.dtc_table.setWordWrap(False)
          self.dtc_table.setTextElideMode(Qt.TextElideMode.ElideRight)
          self.dtc_table.setMinimumHeight(190)
          self.dtc_table.setMaximumHeight(360)

          self.dtc_table.setHorizontalScrollBarPolicy(
              Qt.ScrollBarPolicy.ScrollBarAlwaysOff
          )
          self.dtc_table.setVerticalScrollBarPolicy(
              Qt.ScrollBarPolicy.ScrollBarAsNeeded
          )

          header = self.dtc_table.horizontalHeader()
          header.setFont(hex_font)
          header.setMinimumSectionSize(42)
          header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)

          # Primele 7 coloane au latimi compacte.
          compact_widths = (70, 50, 72, 82, 72, 62, 72)
          for column, width in enumerate(compact_widths):
              header.resizeSection(column, width)

          # Severity ocupa automat spatiul ramas.
          header.setStretchLastSection(True)

          self.dtc_table.verticalHeader().setSectionResizeMode(
              QHeaderView.ResizeMode.ResizeToContents
          )
"""

updated = source[:start] + new_block + source[end_line:]

check = Path("/tmp/uds_diagnostics_v8_check.py")
check.write_text(updated, encoding="utf-8")

try:
    py_compile.compile(str(check), doraise=True)
except py_compile.PyCompileError as exc:
    sys.exit(f"ERROR sintaxa: {exc}")

backup = Path("backups") / (
    f"uds_diagnostics_{datetime.now():%Y%m%d_%H%M%S}_v8.bak"
)
backup.parent.mkdir(exist_ok=True)
shutil.copy2(target, backup)

target.write_text(updated, encoding="utf-8")

print("SUCCESS: Patch V8 aplicat.")
print("Scroll orizontal: dezactivat.")
print("Coloane compacte; Severity se adapteaza automat.")
print(f"Backup: {backup}")
print("Sintaxa Python: OK")
