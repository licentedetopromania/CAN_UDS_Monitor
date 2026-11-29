
"""
DTC Description Database.

Provides isolated lookup functionality for OBD-II and UDS diagnostic
trouble codes. It does not modify ECU communication or DTC management.

Database priority:
    1. Selected manufacturer database
    2. Standard OBD-II or standard UDS database

Demo UDS entries are isolated and are never returned by normal lookups.
"""

import json
import sqlite3
from pathlib import Path
from typing import Optional


DATABASE_DIR = Path(__file__).resolve().parent.parent / "data" / "dtc"
CATALOG_DATABASE_PATH = (
    Path(__file__).resolve().parent.parent
    / "data" / "vehicle_ecu" / "catalog.sqlite3"
)


class DTCDatabase:
    """Loads and searches diagnostic trouble code descriptions."""

    MANUFACTURERS = {
        "BMW": ("WBA", "WBS", "WBY", "WBX", "5UX"),
        "MERCEDES-BENZ": ("WDB", "WDD", "W1K", "W1N", "4JG"),
        "AUDI": ("WAU", "TRU", "WUA"),
        "VOLKSWAGEN": ("WVW", "WVG", "1VW", "3VW"),
        "MINI": ("WMW",),
        "PORSCHE": ("WP0", "WP1"),
        "LEXUS": ("JTH",),
        "TOYOTA": ("JTD",),
        "HONDA": ("JHM",),
        "ACURA": ("JH4",),
        "MAZDA": ("JM1",),
        "MITSUBISHI": ("JA3",),
        "SUZUKI": ("JS2",),
        "KIA": ("KNA",),
        "FORD": ("1FA", "1FT", "1FM", "WF0"),
        "TESLA": ("5YJ", "7SA"),
        "BYD": ("LGX",),
        "VOLVO": ("YV1", "YV4"),
        "JAGUAR": ("SAJ",),
        "LAND-ROVER": ("SAL",),
        "BENTLEY": ("SCB",),
        "FERRARI": ("ZFF",),
        "MASERATI": ("ZAM",),
        "LAMBORGHINI": ("ZHW",),
        "RENAULT": ("VF1",),
        "PEUGEOT": ("VF3",),
        "ALFA-ROMEO": ("ZAR",),
        "OPEL": ("W0L",),
    }

    DATABASE_FILES = {
        "standard_obd2": "standard_obd2.json",
        "standard_uds": "standard_uds.json",
        "demo_uds": "demo_uds.json",

        "BMW": "bmw.json",
        "MERCEDES-BENZ": "mercedes.json",
        "AUDI": "audi.json",
        "VOLKSWAGEN": "volkswagen.json",
        "MINI": "mini.json",
        "SMART": "smart.json",
        "SKODA": "skoda.json",
        "SEAT": "seat.json",
        "CUPRA": "cupra.json",
        "PORSCHE": "porsche.json",
        "OPEL": "opel.json",
        "PEUGEOT": "peugeot.json",
        "CITROEN": "citroen.json",
        "DS": "ds.json",
        "RENAULT": "renault.json",
        "DACIA": "dacia.json",
        "FIAT": "fiat.json",
        "ALFA-ROMEO": "alfa_romeo.json",
        "LANCIA": "lancia.json",
        "MASERATI": "maserati.json",
        "FERRARI": "ferrari.json",
        "LAMBORGHINI": "lamborghini.json",
        "VOLVO": "volvo.json",
        "SAAB": "saab.json",
        "JAGUAR": "jaguar.json",
        "LAND-ROVER": "land_rover.json",
        "BENTLEY": "bentley.json",
        "ROLLS-ROYCE": "rolls_royce.json",
        "ASTON-MARTIN": "aston_martin.json",
        "TOYOTA": "toyota.json",
        "LEXUS": "lexus.json",
        "HONDA": "honda.json",
        "ACURA": "acura.json",
        "NISSAN": "nissan.json",
        "INFINITI": "infiniti.json",
        "MAZDA": "mazda.json",
        "MITSUBISHI": "mitsubishi.json",
        "SUBARU": "subaru.json",
        "SUZUKI": "suzuki.json",
        "HYUNDAI": "hyundai.json",
        "KIA": "kia.json",
        "GENESIS": "genesis.json",
        "FORD": "ford.json",
        "LINCOLN": "lincoln.json",
        "CHEVROLET": "chevrolet.json",
        "CADILLAC": "cadillac.json",
        "GMC": "gmc.json",
        "BUICK": "buick.json",
        "CHRYSLER": "chrysler.json",
        "JEEP": "jeep.json",
        "DODGE": "dodge.json",
        "RAM": "ram.json",
        "TESLA": "tesla.json",
        "BYD": "byd.json",
        "MG": "mg.json",
        "GEELY": "geely.json",
        "MERCURY": "mercury.json",
        "SATURN": "saturn.json",
        "OLDSMOBILE": "oldsmobile.json",
        "PONTIAC": "pontiac.json",
        "PLYMOUTH": "plymouth.json",
        "GEO": "geo.json",
    }

    STANDARD_DATABASES = {
        "standard_obd2",
        "standard_uds",
    }

    DEMO_DATABASES = {
        "demo_uds",
    }

    def __init__(self, database_dir: Optional[Path] = None):
        self.database_dir = Path(database_dir or DATABASE_DIR)
        self.catalog_database_path = CATALOG_DATABASE_PATH
        self.databases = {}
        self.load_databases()

    @staticmethod
    def normalize_manufacturer(manufacturer: Optional[str]) -> Optional[str]:
        """Normalize manufacturer names and common separators."""
        if not isinstance(manufacturer, str):
            return None

        value = manufacturer.strip().upper()

        if not value:
            return None

        value = value.replace("_", "-").replace(" ", "-")

        aliases = {
            "MERCEDES": "MERCEDES-BENZ",
            "MERCEDESBENZ": "MERCEDES-BENZ",
            "ALFA ROMEO": "ALFA-ROMEO",
            "ALFAROMEO": "ALFA-ROMEO",
            "LANDROVER": "LAND-ROVER",
            "ROLLS ROYCE": "ROLLS-ROYCE",
            "ROLLSROYCE": "ROLLS-ROYCE",
            "ASTON MARTIN": "ASTON-MARTIN",
            "ASTONMARTIN": "ASTON-MARTIN",
        }

        return aliases.get(value, value)

    def load_databases(self):
        """Load all available JSON databases."""
        loaded = {}

        for database_name, filename in self.DATABASE_FILES.items():
            file_path = self.database_dir / filename

            if not file_path.is_file():
                loaded[database_name] = {}
                continue

            try:
                with file_path.open("r", encoding="utf-8") as file:
                    data = json.load(file)

                if not isinstance(data, dict):
                    raise ValueError(
                        "Database root must be a JSON object"
                    )

                loaded[database_name] = data

            except (json.JSONDecodeError, OSError, ValueError) as error:
                raise ValueError(
                    f"Unable to load DTC database '{file_path}': {error}"
                ) from error

        # Load Volkswagen Autodiag2 as a separate fallback source.
        autodiag_path = self.database_dir / "volkswagen_autodiag2.json"
        autodiag_entries = {}
        if autodiag_path.is_file():
            with autodiag_path.open("r", encoding="utf-8") as file:
                payload = json.load(file)
            if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
                raise ValueError(f"Invalid Autodiag2 database format: {autodiag_path}")
            for record in payload["records"]:
                if not isinstance(record, dict):
                    continue
                code = str(record.get("code") or "").strip().upper()
                if not code:
                    continue
                entry = dict(record)
                entry["description"] = record.get("description") or record.get("definition") or "No description available"
                entry["manufacturer"] = "VOLKSWAGEN"
                autodiag_entries.setdefault(code, entry)
        loaded["VOLKSWAGEN_AUTODIAG2"] = autodiag_entries

        self.databases = loaded

    @classmethod
    def identify_manufacturer(cls, vin: str) -> Optional[str]:
        """
        Identify a manufacturer using the configured VIN prefixes.

        Only explicitly configured prefixes are used. Unknown VINs
        are not assigned to a manufacturer by guesswork.
        """
        if not isinstance(vin, str):
            return None

        normalized_vin = vin.strip().upper()

        if len(normalized_vin) != 17:
            return None

        if any(character in normalized_vin for character in "IOQ"):
            return None

        if not normalized_vin.isalnum():
            return None

        # Prefer the longest matching prefix if prefixes overlap.
        manufacturers = sorted(
            cls.MANUFACTURERS.items(),
            key=lambda item: max(map(len, item[1])),
            reverse=True,
        )

        for manufacturer, prefixes in manufacturers:
            if normalized_vin.startswith(prefixes):
                return manufacturer

        return None

    @staticmethod
    def normalize_code(code) -> Optional[str]:
        """
        Normalize an OBD-II or 3-byte UDS DTC representation.

        OBD-II: P0123, C0123, B0123, U0123
        UDS:    six hexadecimal characters, e.g. 123456
        """
        if isinstance(code, bool):
            return None

        if isinstance(code, int):
            if 0 <= code <= 0xFFFFFF:
                return f"{code:06X}"
            return None

        if not isinstance(code, str):
            return None

        normalized = code.strip().upper().replace(" ", "")

        if normalized.startswith("0X"):
            normalized = normalized[2:]

        if (
            len(normalized) == 6
            and all(
                character in "0123456789ABCDEF"
                for character in normalized
            )
        ):
            return normalized

        if (
            len(normalized) == 5
            and normalized[0] in "PCBU"
            and normalized[1] in "0123456789"
            and all(
                character in "0123456789ABCDEF"
                for character in normalized[2:]
            )
        ):
            return normalized

        return None

    def _find_entry(self, database_name: str, code: str):
        """Find a code, tolerating lowercase JSON keys."""
        database = self.databases.get(database_name, {})

        entry = database.get(code)

        if entry is not None:
            return entry

        for stored_code, stored_entry in database.items():
            if isinstance(stored_code, str):
                if stored_code.strip().upper() == code:
                    return stored_entry

        return None

    @staticmethod
    def _build_result(
        code: str,
        manufacturer: Optional[str],
        database_name: str,
        entry: dict,
    ) -> dict:
        """Build a consistent result while preserving source metadata."""
        description = entry.get("description") or entry.get("definition")

        if not isinstance(description, str) or not description.strip():
            description = "No description available"

        result = {
            "code": code,
            "manufacturer": manufacturer,
            "database": database_name,
            "found": True,
            "description": description,
            "system": entry.get("system") or "Unknown",
            "component": entry.get("component") or "Unknown",
            "severity": entry.get("severity") or "Unknown",
            "recommendation": (
                entry.get("recommendation")
                or "No recommendation available"
            ),
        }

        # Keep provenance available to the GUI and future reporting.
        for field in (
            "source",
            "source_url",
            "reference",
            "year",
            "source_file",
            "variants",
            "applicability",
            "definition",
            "subsystem",
            "category",
            "mil",
            "protocol",
            "standard",
            "evidence",
            "related_code",
            "detection_condition",
            "causes",
            "repairs",
            "created",
            "updated",
        ):
            if field in entry:
                result[field] = entry[field]

        return result

    def _find_autodiag2_catalog_entry(self, code: str):
        """Search the supplemental Autodiag2 SQLite DTC catalog."""
        database_path = self.catalog_database_path

        if not database_path.is_file():
            return None

        try:
            with sqlite3.connect(str(database_path)) as connection:
                connection.row_factory = sqlite3.Row
                rows = connection.execute(
                    """
                    SELECT code, description, system, component,
                           severity, recommendation, manufacturer,
                           source_name, source_file, source_url,
                           reference, license, notes, raw_json
                    FROM dtc_definitions
                    WHERE brand = 'Autodiag2' AND code = ?
                    ORDER BY id
                    """,
                    (code,),
                ).fetchall()
        except sqlite3.Error:
            return None

        if not rows:
            return None

        candidates = []
        for row in rows:
            try:
                raw_data = json.loads(row["raw_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                raw_data = {}

            if not isinstance(raw_data, dict):
                raw_data = {}

            candidates.append({
                "description": row["description"] or "",
                "ecu_manufacturer": row["manufacturer"],
                "source_file": row["source_file"],
                "source_url": row["source_url"],
                "raw_data": raw_data,
            })

        descriptions = {
            item["description"].strip().casefold()
            for item in candidates
            if item["description"].strip()
        }
        ambiguous = len(descriptions) > 1

        first = rows[0]
        if ambiguous:
            description = (
                "Multiple Autodiag2 definitions exist for this code. "
                "Identify the ECU before selecting a definition."
            )
            recommendation = (
                "Identify the ECU and compare candidate definitions."
            )
        else:
            description = first["description"] or "No description available"
            recommendation = first["recommendation"] or ""
            if recommendation.strip() in ("", "[]", "null", "None"):
                recommendation = "No recommendation available"

        return {
            "code": code,
            "manufacturer": None,
            "database": "AUTODIAG2_SQLITE",
            "found": True,
            "description": description,
            "system": first["system"] or "Unknown",
            "component": first["component"] or "Unknown",
            "severity": first["severity"] or "Unknown",
            "recommendation": recommendation,
            "source": first["source_name"] or "Autodiag2",
            "source_name": first["source_name"] or "Autodiag2",
            "source_file": first["source_file"],
            "source_url": first["source_url"],
            "reference": first["reference"],
            "license": first["license"],
            "notes": first["notes"],
            "ecu_manufacturer": first["manufacturer"],
            "candidates": candidates if ambiguous else [],
            "ambiguous": ambiguous,
        }

    def lookup(
        self,
        code,
        manufacturer: Optional[str] = None,
        vin: Optional[str] = None,
        database_type: Optional[str] = None,
    ) -> dict:
        """
        Look up a DTC description.

        Normal lookup:
            OEM database first, then the matching standard database.

        Explicit database_type:
            standard_obd2, standard_uds, demo_uds, oem,
            or a manufacturer database key.

        Demo data is never included in normal lookups.
        """
        normalized_code = self.normalize_code(code)

        if normalized_code is None:
            return self._unknown_result(code)

        selected_manufacturer = self.normalize_manufacturer(
            manufacturer
        )

        if selected_manufacturer not in self.DATABASE_FILES:
            selected_manufacturer = None

        if selected_manufacturer is None and vin:
            selected_manufacturer = self.identify_manufacturer(vin)

        is_obd_code = (
            len(normalized_code) == 5
            and normalized_code[0] in "PCBU"
            and normalized_code[1].isdigit()
        )

        standard_database = (
            "standard_obd2" if is_obd_code else "standard_uds"
        )

        search_order = []

        if database_type is not None:
            requested_type = str(database_type).strip().lower()
            requested_type = requested_type.replace("-", "_")

            if requested_type in self.STANDARD_DATABASES:
                search_order = [requested_type]

            elif requested_type in self.DEMO_DATABASES:
                search_order = [requested_type]

            elif requested_type == "oem":
                if selected_manufacturer is None:
                    return self._unknown_result(
                        normalized_code,
                        selected_manufacturer,
                    )

                search_order = [selected_manufacturer]

            else:
                requested_manufacturer = (
                    self.normalize_manufacturer(database_type)
                )

                if requested_manufacturer in self.DATABASE_FILES:
                    selected_manufacturer = requested_manufacturer
                    search_order = [requested_manufacturer]
                else:
                    return self._unknown_result(
                        normalized_code,
                        selected_manufacturer,
                    )

        else:
            if selected_manufacturer:
                search_order.append(selected_manufacturer)
                if selected_manufacturer == "VOLKSWAGEN":
                    search_order.append("VOLKSWAGEN_AUTODIAG2")

            search_order.append(standard_database)

        # Remove duplicates while preserving search priority.
        search_order = list(dict.fromkeys(search_order))

        for database_name in search_order:
            entry = self._find_entry(
                database_name,
                normalized_code,
            )

            if isinstance(entry, dict):
                return self._build_result(
                    normalized_code,
                    selected_manufacturer,
                    database_name,
                    entry,
                )

        # Supplemental Autodiag2 fallback for normal lookups only.
        if database_type is None:
            catalog_result = self._find_autodiag2_catalog_entry(
                normalized_code
            )
            if catalog_result is not None:
                catalog_result["manufacturer"] = selected_manufacturer
                return catalog_result

        return self._unknown_result(
            normalized_code,
            selected_manufacturer,
        )

    @staticmethod
    def _unknown_result(code, manufacturer=None) -> dict:
        return {
            "code": code,
            "manufacturer": manufacturer,
            "database": None,
            "found": False,
            "description": "Unknown / No description available",
            "system": "Unknown",
            "component": "Unknown",
            "severity": "Unknown",
            "recommendation": "Consult manufacturer documentation",
        }
