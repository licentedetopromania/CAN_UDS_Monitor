#!/usr/bin/env python3
from pathlib import Path
from datetime import datetime
import difflib
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent

FILES = [
    "gui/can_transmit.py",
    "can_module/role_icons.py",
    "gui/uds_diagnostics.py",
]

STAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
BACKUP = ROOT / "backups" / f"hover_fix_{STAMP}"
PATCH = ROOT / "patch" / f"hover_fix_{STAMP}.patch"

def abort(message):
    print(f"\nABORT: {message}")
    sys.exit(1)

# Protect existing user modifications.
for filename in FILES:
    result = subprocess.run(
        ["git", "diff", "--quiet", "--", filename],
        cwd=ROOT
    )
    staged = subprocess.run(
        ["git", "diff", "--cached", "--quiet", "--", filename],
        cwd=ROOT
    )
    if result.returncode != 0 or staged.returncode != 0:
        abort(
            f"{filename} has existing Git changes. "
            "Nothing was modified."
        )

original = {}
updated = {}

for filename in FILES:
    path = ROOT / filename
    if not path.is_file():
        abort(f"Missing file: {filename}")
    original[filename] = path.read_text(encoding="utf-8")
    updated[filename] = original[filename]

# 1. CAN Transmit: identify ONLY the Manual Transmit button.
name_anchor = (
    "        self.transmit_button = QPushButton("
    '"Transmit CAN Frame")\n'
    "        self.transmit_button.setProperty("
    "'canRole', 'primary')\n"
)

name_replacement = name_anchor + (
    '        self.transmit_button.setObjectName('
    '"canTransmitManualButton")\n'
)

if "canTransmitManualButton" not in updated["gui/can_transmit.py"]:
    if updated["gui/can_transmit.py"].count(name_anchor) != 1:
        abort("Manual Transmit anchor not found exactly once.")
    updated["gui/can_transmit.py"] = (
        updated["gui/can_transmit.py"].replace(
            name_anchor, name_replacement, 1
        )
    )

# 2. SVG icon: give Manual Transmit a distinct hover color.
role_file = "can_module/role_icons.py"
role_anchor = (
    '    normal = normal_roles.get(role, text)\n'
    '\n'
    '    can_panel = False\n'
)

role_replacement = (
    '    normal = normal_roles.get(role, text)\n'
    '\n'
    '    # Manual CAN Transmit: keep SVG color synchronized with\n'
    '    # the primary button text hover color in both themes.\n'
    '    if name == "canTransmitManualButton":\n'
    '        hover = theme.get("primary", "#3B82F6")\n'
    '        pressed = normal\n'
    '        disabled = normal if role else muted\n'
    '        return normal, hover, pressed, disabled\n'
    '\n'
    '    can_panel = False\n'
)

if "name == \"canTransmitManualButton\"" not in updated[role_file]:
    if updated[role_file].count(role_anchor) != 1:
        abort("SVG color calculation anchor not found exactly once.")
    updated[role_file] = updated[role_file].replace(
        role_anchor, role_replacement, 1
    )

# 3. UDS Diagnostics: install a theme-aware hover style
# on generic buttons. Existing button-local styles remain intact.
uds_file = "gui/uds_diagnostics.py"

init_anchor = "        self.setup_ui()\n"
init_replacement = (
    "        self.setup_ui()\n"
    "        self._apply_button_hover_style(self._response_log_theme)\n"
)

if "_apply_button_hover_style(self._response_log_theme)" not in updated[uds_file]:
    if updated[uds_file].count(init_anchor) != 1:
        abort("UDS initialization anchor not found exactly once.")
    updated[uds_file] = updated[uds_file].replace(
        init_anchor, init_replacement, 1
    )

theme_anchor = (
    '    def apply_theme(self, colors):\n'
    '        """Aplică tema principală și componentelor Live Data."""\n'
    '        if not isinstance(colors, dict):\n'
    '            return\n'
)

theme_replacement = (
    '    def _apply_button_hover_style(self, colors):\n'
    '        """Theme-aware hover for UDS buttons without local styles."""\n'
    '        primary = colors.get("primary", "#2563EB")\n'
    '        self.setStyleSheet(f"""\n'
    '            QPushButton:hover:enabled {{\n'
    '                border: 1px solid {primary};\n'
    '                color: {primary};\n'
    '            }}\n'
    '        """)\n'
    '\n'
    '    def apply_theme(self, colors):\n'
    '        """Aplică tema principală și componentelor Live Data."""\n'
    '        if not isinstance(colors, dict):\n'
    '            return\n'
    '        self._apply_button_hover_style(colors)\n'
)

if "_apply_button_hover_style(self, colors)" not in updated[uds_file]:
    if updated[uds_file].count(theme_anchor) != 1:
        abort("UDS theme anchor not found exactly once.")
    updated[uds_file] = updated[uds_file].replace(
        theme_anchor, theme_replacement, 1
    )

# Ensure that all expected changes were actually generated.
for filename in FILES:
    if updated[filename] == original[filename]:
        abort(f"No changes generated for {filename}.")

# Validate Python syntax before touching original files.
for filename, source in updated.items():
    try:
        compile(source, filename, "exec")
    except SyntaxError as error:
        abort(f"Syntax validation failed in {filename}: {error}")

# Create timestamped backups.
for filename in FILES:
    destination = BACKUP / filename
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / filename, destination)

# Generate a real unified patch.
diff_lines = []
for filename in FILES:
    diff_lines.extend(difflib.unified_diff(
        original[filename].splitlines(keepends=True),
        updated[filename].splitlines(keepends=True),
        fromfile=f"a/{filename}",
        tofile=f"b/{filename}",
    ))

PATCH.write_text("".join(diff_lines), encoding="utf-8")

# Apply changes.
try:
    for filename in FILES:
        (ROOT / filename).write_text(
            updated[filename], encoding="utf-8"
        )

    check = subprocess.run(
        ["git", "diff", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if check.returncode:
        raise RuntimeError(check.stdout + check.stderr)

except Exception as error:
    for filename in FILES:
        shutil.copy2(BACKUP / filename, ROOT / filename)
    abort(f"Changes rolled back: {error}")

print("\n====================================")
print(" HOVER PATCH APPLIED SUCCESSFULLY")
print("====================================")
print(f"Backup: {BACKUP}")
print(f"Patch:  {PATCH}")
print("\nModified files:")
for filename in FILES:
    print(f"  - {filename}")
print("\nPython syntax: OK")
print("Git diff check: OK")
print("\nNo CAN transmission or UDS logic was changed.")
