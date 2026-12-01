"""Shared visual theme for CAN Monitor panels."""

def apply_can_panel_theme(widget, colors):
    colors = colors or {}

    bg = colors.get("background", "#111827")
    panel = colors.get("panel", "#1F2937")
    header = colors.get("panel_header", "#263548")
    text = colors.get("text", "#E5EDF5")
    muted = colors.get("muted", "#94A3B8")
    primary = colors.get("primary", "#0891B2")
    secondary = colors.get("secondary", "#334155")
    success = colors.get("success", "#16A34A")
    warning = colors.get("warning", "#D97706")
    danger = colors.get("danger", "#DC2626")
    success_hover = colors.get("success_hover", "#15803D")
    warning_hover = colors.get("warning_hover", "#B45309")
    danger_hover = colors.get("danger_hover", "#B91C1C")

    light = bg.upper() == "#EEF2F7"
    success_bg = "#DCFCE7" if light else "#14532D"
    warning_bg = "#FEF3C7" if light else "#78350F"
    danger_bg = "#FEE2E2" if light else "#7F1D1D"
    info_bg = "#DBEAFE" if light else "#1E3A5F"
    status_text = "#172033" if light else "#FFFFFF"
    card = "#FFFFFF" if light else "#263548"
    border = "#D5DFEA" if light else "#35465B"
    hover = "#DCEAF5" if light else "#344B63"
    selected_text = "#FFFFFF"

    widget.setStyleSheet(f"""
        QWidget {{
            color: {text};
            font-family: "Segoe UI", "Arial", sans-serif;
            font-size: 12px;
        }}

        QGroupBox {{
            background-color: {panel};
            border: 1px solid {border};
            border-radius: 9px;
            margin-top: 13px;
            padding: 12px 8px 8px 8px;
            font-weight: 600;
        }}

        QGroupBox::title {{
            subcontrol-origin: margin;
            left: 12px;
            padding: 0 7px;
            color: {primary};
            font-size: 11px;
            font-weight: 700;
        }}

        QPushButton {{
            background-color: {header};
            color: {text};
            border: 1px solid {border};
            border-radius: 6px;
            padding: 7px 12px;
            min-height: 18px;
            font-weight: 600;
        }}

        QPushButton:hover {{
            background-color: {hover};
            border-color: {primary};
        }}

        QPushButton:pressed {{
            background-color: {primary};
            color: {selected_text};
        }}

        QPushButton:checked {{
            background-color: {primary};
            color: {selected_text};
            border-color: {primary};
        }}

        QPushButton:disabled {{
            color: {muted};
            background-color: {panel};
        }}

        QPushButton[canRole="primary"] {{
            background-color: {primary};
            color: #FFFFFF;
            border-color: {primary};
        }}
        QPushButton[canRole="primary"]:hover {{
            background-color: {hover};
            border-color: {primary};
        }}
        QPushButton[canRole="success"] {{
            background-color: {success};
            color: #FFFFFF;
            border-color: {success};
        }}
        QPushButton[canRole="success"]:hover {{
            background-color: {success_hover};
        }}
        QPushButton[canRole="warning"] {{
            background-color: {warning};
            color: #FFFFFF;
            border-color: {warning};
        }}
        QPushButton[canRole="warning"]:hover {{
            background-color: {warning_hover};
        }}
        QPushButton[canRole="danger"] {{
            background-color: {danger};
            color: #FFFFFF;
            border-color: {danger};
        }}
        QPushButton[canRole="danger"]:hover {{
            background-color: {danger_hover};
        }}

        QLabel[canStatus="success"],
        QLabel[canStatus="warning"],
        QLabel[canStatus="danger"],
        QLabel[canStatus="info"] {{
            border-radius: 9px;
            padding: 3px 9px;
            font-weight: 700;
        }}
        QLabel[canStatus="success"] {{
            background-color: {success_bg};
            color: {status_text};
            border: 1px solid {success};
        }}
        QLabel[canStatus="warning"] {{
            background-color: {warning_bg};
            color: {status_text};
            border: 1px solid {warning};
        }}
        QLabel[canStatus="danger"] {{
            background-color: {danger_bg};
            color: {status_text};
            border: 1px solid {danger};
        }}
        QLabel[canStatus="info"] {{
            background-color: {info_bg};
            color: {status_text};
            border: 1px solid {primary};
        }}



        QTabWidget::pane {{
            background-color: {panel};
            border: 1px solid {border};
            border-radius: 7px;
            top: -1px;
        }}

        QTabBar::tab {{
            background-color: {header};
            color: {muted};
            border: 1px solid {border};
            border-bottom: none;
            padding: 8px 13px;
            margin-right: 3px;
            border-top-left-radius: 6px;
            border-top-right-radius: 6px;
            font-weight: 600;
        }}

        QTabBar::tab:selected {{
            background-color: {panel};
            color: {primary};
            border-top: 2px solid {primary};
        }}

        QTabBar::tab:hover:!selected {{
            color: {text};
            background-color: {hover};
        }}

        QTableWidget, QTableView {{
            background-color: {panel};
            alternate-background-color: {card};
            color: {text};
            gridline-color: {border};
            border: 1px solid {border};
            border-radius: 6px;
            selection-background-color: {primary};
            selection-color: {selected_text};
        }}

        QHeaderView::section {{
            background-color: {header};
            color: {muted};
            border: none;
            border-bottom: 1px solid {border};
            border-right: 1px solid {border};
            padding: 7px 8px;
            font-weight: 700;
        }}

        QLineEdit, QTextEdit, QPlainTextEdit,
        QComboBox, QSpinBox, QDoubleSpinBox {{
            background-color: {card};
            color: {text};
            border: 1px solid {border};
            border-radius: 5px;
            padding: 6px 8px;
            selection-background-color: {primary};
        }}

        QLineEdit:focus, QTextEdit:focus,
        QComboBox:focus, QSpinBox:focus,
        QDoubleSpinBox:focus {{
            border: 1px solid {primary};
        }}

        QComboBox QAbstractItemView {{
            background-color: {panel};
            color: {text};
            selection-background-color: {primary};
            selection-color: {selected_text};
            border: 1px solid {border};
        }}

        QScrollBar:vertical {{
            background: {panel};
            width: 10px;
            margin: 2px;
        }}

        QScrollBar::handle:vertical {{
            background: {secondary};
            min-height: 24px;
            border-radius: 4px;
        }}

        QScrollBar::handle:vertical:hover {{
            background: {primary};
        }}

        QScrollBar:horizontal {{
            background: {panel};
            height: 10px;
            margin: 2px;
        }}

        QScrollBar::handle:horizontal {{
            background: {secondary};
            min-width: 24px;
            border-radius: 4px;
        }}

        QToolTip {{
            background-color: {header};
            color: {text};
            border: 1px solid {primary};
            padding: 5px;
        }}
    """)
