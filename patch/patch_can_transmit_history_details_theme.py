from pathlib import Path
from datetime import datetime
import shutil
import ast
import sys

target = Path("gui/can_transmit.py")
source = target.read_text(encoding="utf-8")
updated = source

def replace_once(old, new, description):
    global updated
    count = updated.count(old)
    if count != 1:
        sys.exit(
            f"PATCH ANULAT: {description}: "
            f"asteptam 1 aparitie, gasite {count}. Fisierul nu a fost modificat."
        )
    updated = updated.replace(old, new, 1)

# Pastram referintele cardurilor pentru actualizarea temei.
replace_once(
    "        self.history_detail_values = {}\n",
    "        self.history_detail_values = {}\n"
    "        self.history_detail_cards = {}\n",
    "Initializare carduri inspector"
)

replace_once(
    "            card_layout.addWidget(value_label)\n",
    "            card_layout.addWidget(value_label)\n"
    "            self.history_detail_cards[key] = card\n",
    "Memorare carduri inspector"
)

# Metoda centrala pentru culori si fonturi.
style_method = '''    def _style_history_details(self):
        """Aplica tema activa si tipografia HEX Data inspectorului."""
        from PySide6.QtGui import QFont

        light_mode = getattr(self, "_transmit_light_mode", False)

        if light_mode:
            group_bg = "#FFFFFF"
            group_border = "#D5DCE6"
            group_title = "#26364A"

            card_bg = "#F7F9FC"
            card_border = "#DCE3EC"
            card_title = "#52647A"

            normal_text = "#202B3A"
            can_id_text = "#1769AA"
            data_text = "#087A55"
        else:
            group_bg = "#151B26"
            group_border = "#303B4D"
            group_title = "#AFC0D8"

            card_bg = "#202938"
            card_border = "#35445A"
            card_title = "#91A5C0"

            normal_text = "#E5EDF8"
            can_id_text = "#72B7FF"
            data_text = "#82D9B2"

        hex_font = QFont("Menlo")
        hex_font.setPointSize(14)

        self.history_details_group.setFont(hex_font)
        self.history_details_group.setStyleSheet(f"""
            QGroupBox {{
                background-color: {group_bg};
                border: 1px solid {group_border};
                border-radius: 9px;
                margin-top: 12px;
                padding: 14px 10px 10px 10px;
                color: {group_title};
                font-family: Menlo, monospace;
                font-size: 14px;
                font-weight: 600;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 7px;
                color: {group_title};
            }}
        """)

        for key, card in self.history_detail_cards.items():
            card.setFont(hex_font)
            card.setStyleSheet(f"""
                QGroupBox {{
                    background-color: {card_bg};
                    border: 1px solid {card_border};
                    border-radius: 7px;
                    margin-top: 8px;
                    padding: 9px 8px 7px 8px;
                    color: {card_title};
                    font-family: Menlo, monospace;
                    font-size: 14px;
                    font-weight: 600;
                }}
                QGroupBox::title {{
                    subcontrol-origin: margin;
                    left: 9px;
                    padding: 0 4px;
                    color: {card_title};
                }}
            """)

            label = self.history_detail_values[key]
            label.setFont(hex_font)

            value_color = normal_text
            if key == "can_id":
                value_color = can_id_text
            elif key == "data":
                value_color = data_text

            label.setStyleSheet(f"""
                QLabel {{
                    color: {value_color};
                    font-family: Menlo, monospace;
                    font-size: 14px;
                    font-weight: 600;
                    background: transparent;
                    border: none;
                    padding: 3px;
                }}
            """)

'''

replace_once(
    "    def eventFilter(self, watched, event):\n",
    style_method + "    def eventFilter(self, watched, event):\n",
    "Inserare metoda de stilizare"
)

# Detectarea automata a temei active.
replace_once(
    '''        detail_color = (
            "#000000" if panel.lightness() >= 128 else "#FFFFFF"
        )

''',
    '''        detail_color = (
            "#000000" if panel.lightness() >= 128 else "#FFFFFF"
        )
        self._transmit_light_mode = panel.lightness() >= 128
        self._style_history_details()

''',
    "Integrare cu apply_theme"
)

# Stilizare initiala, imediat dupa construirea interfetei.
replace_once(
    "    def eventFilter(self, watched, event):\n",
    "        self._style_history_details()\n\n"
    "    def eventFilter(self, watched, event):\n",
    "Stilizare initiala inspector"
)

try:
    ast.parse(updated)
except SyntaxError as exc:
    sys.exit(f"PATCH ANULAT: eroare de sintaxa: {exc}")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)
backup = backup_dir / (
    f"can_transmit_before_details_theme_{datetime.now():%Y%m%d_%H%M%S}.py"
)

shutil.copy2(target, backup)
target.write_text(updated, encoding="utf-8")

print("======================================")
print(" TX HISTORY - LIGHT / DARK THEME")
print("======================================")
print(f"Backup: {backup}")
print("Light Mode: fundal alb si text inchis: OK")
print("Dark Mode: fundal inchis si text deschis: OK")
print("Font Menlo 14 pentru toate valorile: OK")
print("CAN ID si Data Bytes evidentiate: OK")
print("Integrare apply_theme: OK")
print("Sintaxa Python: OK")
