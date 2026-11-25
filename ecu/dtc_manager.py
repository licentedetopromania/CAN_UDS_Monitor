
class DTCManager:
    """Gestionează codurile de eroare DTC ale ECU-ului virtual."""

    def __init__(self):
        self.dtcs = {}
        self.dtc_setting_enabled = True

    def add_dtc(self, code, status=0x2F):
        """Adaugă un DTC dacă înregistrarea este activată."""

        if not isinstance(code, int) or not 0 <= code <= 0xFFFFFF:
            raise ValueError("Cod DTC invalid.")

        if not isinstance(status, int) or not 0 <= status <= 0xFF:
            raise ValueError("Status DTC invalid.")

        if not self.dtc_setting_enabled:
            return False

        self.dtcs[code] = {
            "code": code,
            "status": status,
        }

        return True

    def set_dtc_setting(self, enabled):
        """Activează sau dezactivează înregistrarea DTC-urilor."""

        if not isinstance(enabled, bool):
            raise ValueError("Starea DTC trebuie să fie True sau False.")

        self.dtc_setting_enabled = enabled

    def is_dtc_setting_enabled(self):
        """Returnează starea înregistrării DTC-urilor."""

        return self.dtc_setting_enabled

    def remove_dtc(self, code):
        """Elimină un DTC."""

        return self.dtcs.pop(code, None) is not None

    def clear_dtcs(self, group_of_dtc=0xFFFFFF):
        """Șterge DTC-urile din grupul solicitat."""

        if (
            not isinstance(group_of_dtc, int)
            or not 0 <= group_of_dtc <= 0xFFFFFF
        ):
            raise ValueError("Grup DTC invalid.")

        if group_of_dtc == 0xFFFFFF:
            self.dtcs.clear()
            return

        for code in list(self.dtcs):
            if (code & group_of_dtc) == group_of_dtc:
                del self.dtcs[code]

    def get_dtcs(self):
        """Returnează toate codurile DTC."""

        return list(self.dtcs.values())

    def has_dtcs(self):
        return bool(self.dtcs)

    def get_dtc_count(self):
        return len(self.dtcs)
