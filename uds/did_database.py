"""Registru local pentru definițiile DID UDS.

Definițiile locale nu confirmă suportul ECU. Suportul este stabilit
numai prin răspunsurile ECU la cererile UDS.
"""
import json
from pathlib import Path


class DIDDatabase:
    FORMATS = ("HEX", "ASCII", "UINT8", "UINT16", "UINT32")
    ACCESS = ("Read only", "Read/Write")

    BUILTINS = (
        {"did": 0xF190, "name": "VIN", "length": 17,
         "format": "ASCII", "access": "Read only",
         "description": "Vehicle Identification Number"},
        {"did": 0xF40C, "name": "Engine RPM", "length": 2,
         "format": "UINT16", "access": "Read/Write",
         "description": "Raw RPM value, encoded as RPM x 4"},
        {"did": 0xF405, "name": "Coolant Temperature", "length": 1,
         "format": "UINT8", "access": "Read/Write",
         "description": "Raw temperature value, offset +40 °C"},
        {"did": 0xF40D, "name": "Vehicle Speed", "length": 1,
         "format": "UINT8", "access": "Read/Write",
         "description": "Vehicle speed in km/h"},
        {"did": 0xF40F, "name": "Voltage", "length": 2,
         "format": "UINT16", "access": "Read/Write",
         "description": "Voltage in millivolts"},
    )

    def __init__(self, path=None):
        self.path = Path(path) if path else (
            Path(__file__).resolve().parent.parent
            / "config" / "did_database.json"
        )
        self.custom = {}
        self.load_error = None
        self.load()

    @staticmethod
    def _validate(definition):
        if not isinstance(definition, dict):
            raise ValueError("Fiecare definiție DID trebuie să fie un obiect JSON.")

        did = definition.get("did")
        if type(did) is not int or not 0 <= did <= 0xFFFF:
            raise ValueError("DID trebuie să fie între 0000 și FFFF.")

        name = str(definition.get("name", "")).strip()
        if not name or len(name) > 80:
            raise ValueError("Numele DID este obligatoriu (max. 80 caractere).")

        length = definition.get("length")
        if type(length) is not int or not 1 <= length <= 4095:
            raise ValueError("Lungimea trebuie să fie între 1 și 4095 bytes.")

        fmt = definition.get("format")
        if fmt not in DIDDatabase.FORMATS:
            raise ValueError("Format DID necunoscut.")

        access = definition.get("access")
        if access not in DIDDatabase.ACCESS:
            raise ValueError("Permisiune DID necunoscută.")

        expected = {"UINT8": 1, "UINT16": 2, "UINT32": 4}
        if fmt in expected and length != expected[fmt]:
            raise ValueError(f"{fmt} necesită exact {expected[fmt]} bytes.")

        return {
            "did": did,
            "name": name,
            "length": length,
            "format": fmt,
            "access": access,
            "description": str(definition.get("description", ""))[:240],
        }

    def load(self):
        self.custom = {}
        self.load_error = None
        if not self.path.exists():
            return

        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("Fișierul DID trebuie să conțină o listă.")

            for item in raw:
                entry = self._validate(item)
                did = entry["did"]
                if any(x["did"] == did for x in self.BUILTINS):
                    raise ValueError(f"DID standard duplicat: 0x{did:04X}.")
                if did in self.custom:
                    raise ValueError(f"DID duplicat: 0x{did:04X}.")
                self.custom[did] = entry
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            self.custom = {}
            self.load_error = str(exc)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        entries = [self.custom[key] for key in sorted(self.custom)]
        temp = self.path.with_suffix(self.path.suffix + ".tmp")
        temp.write_text(
            json.dumps(entries, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        temp.replace(self.path)

    def definitions(self):
        entries = []
        for item in self.BUILTINS:
            entry = dict(item)
            entry["origin"] = "Standard"
            entries.append(entry)
        for did in sorted(self.custom):
            entry = dict(self.custom[did])
            entry["origin"] = "Custom"
            entries.append(entry)
        return entries

    def get(self, did):
        for item in self.BUILTINS:
            if item["did"] == did:
                return dict(item)
        item = self.custom.get(did)
        return dict(item) if item else None

    def add_or_update(self, definition, original_did=None):
        entry = self._validate(definition)
        did = entry["did"]

        if any(x["did"] == did for x in self.BUILTINS):
            raise ValueError("DID-urile standard nu pot fi modificate.")

        if original_did is not None and original_did not in self.custom:
            raise ValueError("Definiția selectată nu mai există.")

        if did in self.custom and did != original_did:
            raise ValueError(f"DID 0x{did:04X} există deja.")

        if original_did is not None and original_did != did:
            del self.custom[original_did]

        self.custom[did] = entry
        self.save()

    def delete(self, did):
        if did not in self.custom:
            raise ValueError("Doar definițiile personalizate pot fi șterse.")
        del self.custom[did]
        self.save()
