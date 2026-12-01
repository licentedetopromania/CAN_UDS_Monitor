"""Interactive vehicle catalog backed by catalog.sqlite3."""

import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QComboBox, QGroupBox, QTableWidget,
    QTableWidgetItem, QHeaderView, QTextEdit
)


DATABASE_PATH = (
    Path(__file__).resolve().parent.parent
    / "data" / "vehicle_ecu" / "catalog.sqlite3"
)


class VehicleCatalogWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)

        self.setObjectName("vehicleCatalog")
        self.db_path = DATABASE_PATH

        root = QVBoxLayout(self)

        selectors = QGroupBox("Vehicle selection")
        selector_layout = QFormLayout(selectors)

        self.manufacturer_combo = QComboBox()
        self.model_combo = QComboBox()
        self.variant_combo = QComboBox()
        self.configuration_combo = QComboBox()

        for combo in (
            self.manufacturer_combo,
            self.model_combo,
            self.variant_combo,
            self.configuration_combo,
        ):
            combo.setMinimumHeight(42)
            combo.setStyleSheet("""
                QComboBox {
                    padding: 0px 26px 0px 12px;
                    min-height: 28px;
                }
            """)

        selector_layout.addRow("Manufacturer:", self.manufacturer_combo)
        selector_layout.addRow("Model:", self.model_combo)
        selector_layout.addRow("Variant:", self.variant_combo)
        selector_layout.addRow("Configuration:", self.configuration_combo)

        root.addWidget(selectors)

        self.status_label = QLabel("Select a manufacturer.")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        engine_group = QGroupBox("Engine information")
        engine_layout = QVBoxLayout(engine_group)

        self.engine_details = QTextEdit()
        self.engine_details.setReadOnly(True)
        self.engine_details.setMaximumHeight(125)
        engine_layout.addWidget(self.engine_details)

        root.addWidget(engine_group)

        ecu_group = QGroupBox("ECU and MCU information")
        ecu_layout = QVBoxLayout(ecu_group)

        self.ecu_table = QTableWidget(0, 6)
        self.ecu_table.setHorizontalHeaderLabels([
            "Role", "Supplier", "ECU model",
            "Identifier", "MCU manufacturer", "MCU model"
        ])
        self.ecu_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.ecu_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.ecu_table.setAlternatingRowColors(True)
        self.ecu_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.ecu_table.horizontalHeader().setStretchLastSection(True)

        ecu_layout.addWidget(self.ecu_table)
        root.addWidget(ecu_group, 1)

        self.manufacturer_combo.currentIndexChanged.connect(
            self.load_models
        )
        self.model_combo.currentIndexChanged.connect(
            self.load_variants
        )
        self.variant_combo.currentIndexChanged.connect(
            self.load_configurations
        )
        self.configuration_combo.currentIndexChanged.connect(
            self.load_configuration_details
        )

        self.load_manufacturers()

    def connect_db(self):
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def set_status(self, message):
        self.status_label.setText(message)

    def reset_combo(self, combo):
        combo.blockSignals(True)
        combo.clear()
        combo.blockSignals(False)

    def load_manufacturers(self):
        self.reset_combo(self.manufacturer_combo)

        try:
            with self.connect_db() as db:
                rows = db.execute("""
                    SELECT m.id, m.name
                    FROM manufacturers m
                    WHERE EXISTS (
                        SELECT 1 FROM vehicle_models vm
                        WHERE vm.manufacturer_id = m.id
                    )
                    ORDER BY m.name COLLATE NOCASE
                """).fetchall()

            self.manufacturer_combo.addItem("Select manufacturer", None)
            for row in rows:
                self.manufacturer_combo.addItem(
                    row["name"], row["id"]
                )

            self.set_status(
                f"{len(rows)} manufacturers with vehicle models available."
            )

        except Exception as exc:
            self.set_status(f"Catalog database error: {exc}")

    def load_models(self):
        self.reset_combo(self.model_combo)
        self.reset_combo(self.variant_combo)
        self.reset_combo(self.configuration_combo)
        self.clear_details()

        manufacturer_id = self.manufacturer_combo.currentData()
        if manufacturer_id is None:
            return

        try:
            with self.connect_db() as db:
                rows = db.execute("""
                    SELECT id, name
                    FROM vehicle_models
                    WHERE manufacturer_id = ?
                    ORDER BY name COLLATE NOCASE
                """, (manufacturer_id,)).fetchall()

            self.model_combo.addItem("Select model", None)
            for row in rows:
                self.model_combo.addItem(row["name"], row["id"])

            self.set_status(f"{len(rows)} models available.")

        except Exception as exc:
            self.set_status(f"Could not load models: {exc}")

    def load_variants(self):
        self.reset_combo(self.variant_combo)
        self.reset_combo(self.configuration_combo)
        self.clear_details()

        model_id = self.model_combo.currentData()
        if model_id is None:
            return

        try:
            with self.connect_db() as db:
                rows = db.execute("""
                    SELECT id, version, year_range_raw
                    FROM vehicle_variants
                    WHERE vehicle_model_id = ?
                    ORDER BY version COLLATE NOCASE, id
                """, (model_id,)).fetchall()

            self.variant_combo.addItem("Select variant", None)
            for row in rows:
                label = row["version"] or "Unspecified variant"
                if row["year_range_raw"]:
                    label += f" ({row['year_range_raw']})"
                self.variant_combo.addItem(label, row["id"])

            self.set_status(f"{len(rows)} variants available.")

        except Exception as exc:
            self.set_status(f"Could not load variants: {exc}")

    def load_configurations(self):
        self.reset_combo(self.configuration_combo)
        self.clear_details()

        variant_id = self.variant_combo.currentData()
        if variant_id is None:
            return

        try:
            with self.connect_db() as db:
                rows = db.execute("""
                    SELECT vc.id, vc.config_key, vc.engine_raw,
                           vc.power_kw
                    FROM vehicle_configurations vc
                    JOIN source_records sr
                      ON sr.id = vc.source_record_id
                    WHERE sr.vehicle_variant_id = ?
                    ORDER BY vc.config_key
                """, (variant_id,)).fetchall()

            self.configuration_combo.addItem(
                "Select configuration", None
            )

            for row in rows:
                label = row["config_key"]
                if row["engine_raw"]:
                    label += f" | {row['engine_raw']}"
                if row["power_kw"] is not None:
                    label += f" | {row['power_kw']} kW"

                self.configuration_combo.addItem(label, row["id"])

            self.set_status(
                f"{len(rows)} configurations available."
            )

        except Exception as exc:
            self.set_status(f"Could not load configurations: {exc}")

    def clear_details(self):
        self.engine_details.clear()
        self.ecu_table.setRowCount(0)

    def load_configuration_details(self):
        self.clear_details()

        configuration_id = self.configuration_combo.currentData()
        if configuration_id is None:
            return

        try:
            with self.connect_db() as db:
                config = db.execute("""
                    SELECT engine_raw, power_kw, raw_json,
                           source_record_id
                    FROM vehicle_configurations
                    WHERE id = ?
                """, (configuration_id,)).fetchone()

                engine_claims = db.execute("""
                    SELECT ec.engine_raw, ed.namespace,
                           ed.code, ed.name, ed.fuel_type
                    FROM engine_application_claims ec
                    LEFT JOIN engine_definitions ed
                      ON ed.id = ec.engine_definition_id
                    WHERE ec.configuration_id = ?
                """, (configuration_id,)).fetchall()

                ecu_claims = db.execute("""
                    SELECT ac.role_raw, ac.identifier_raw,
                           ed.id AS ecu_id,
                           ed.supplier, ed.model
                    FROM ecu_application_claims ac
                    LEFT JOIN ecu_definitions ed
                      ON ed.id = ac.ecu_definition_id
                    WHERE ac.configuration_id = ?
                    ORDER BY ac.role_raw, ed.supplier, ed.model
                """, (configuration_id,)).fetchall()

                self.ecu_table.setRowCount(len(ecu_claims))

                for index, claim in enumerate(ecu_claims):
                    ecu_id = claim["ecu_id"]

                    mcu_rows = []
                    identifiers = []

                    if ecu_id is not None:
                        mcu_rows = db.execute("""
                            SELECT DISTINCT md.manufacturer, md.model
                            FROM ecu_mcu_claims em
                            JOIN mcu_definitions md
                              ON md.id = em.mcu_definition_id
                            WHERE em.ecu_definition_id = ?
                            ORDER BY md.manufacturer, md.model
                        """, (ecu_id,)).fetchall()

                        identifiers = db.execute("""
                            SELECT identifier_raw
                            FROM ecu_identifiers
                            WHERE ecu_definition_id = ?
                              AND identifier_raw IS NOT NULL
                              AND identifier_raw != ''
                            ORDER BY identifier_raw
                        """, (ecu_id,)).fetchall()

                    identifier_values = [
                        item["identifier_raw"] for item in identifiers
                    ]
                    if claim["identifier_raw"]:
                        identifier_values.insert(
                            0, claim["identifier_raw"]
                        )

                    mcu_manufacturers = sorted({
                        item["manufacturer"] or ""
                        for item in mcu_rows
                    })
                    mcu_models = sorted({
                        item["model"] or ""
                        for item in mcu_rows
                    })

                    values = [
                        claim["role_raw"] or "—",
                        claim["supplier"] or "—",
                        claim["model"] or "—",
                        ", ".join(dict.fromkeys(identifier_values)) or "—",
                        ", ".join(mcu_manufacturers) or "—",
                        ", ".join(mcu_models) or "—",
                    ]

                    for column, value in enumerate(values):
                        self.ecu_table.setItem(
                            index, column, QTableWidgetItem(str(value))
                        )

            if config is None:
                self.set_status("Configuration not found.")
                return

            engine_lines = [
                f"Configuration engine: {config['engine_raw'] or 'Unknown'}",
                f"Power: {config['power_kw'] if config['power_kw'] is not None else 'Unknown'} kW",
            ]

            for claim in engine_claims:
                parts = [
                    claim["code"],
                    claim["name"],
                    claim["fuel_type"],
                ]
                details = " | ".join(
                    str(value) for value in parts if value
                )
                if details:
                    engine_lines.append("Engine definition: " + details)

            self.engine_details.setPlainText(
                "\n".join(engine_lines)
            )

            self.set_status(
                f"Configuration loaded. "
                f"{len(ecu_claims)} ECU application records."
            )

        except Exception as exc:
            self.set_status(
                f"Could not load configuration details: {exc}"
            )
