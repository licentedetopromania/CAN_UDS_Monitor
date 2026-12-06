"""DTC storage and status-byte management."""

class DTCManager:
    # UDS status byte masks
    TEST_FAILED = 0x01
    TEST_FAILED_THIS_OPERATION_CYCLE = 0x02
    PENDING_DTC = 0x04
    CONFIRMED_DTC = 0x08
    TEST_NOT_COMPLETED_SINCE_LAST_CLEAR = 0x10
    TEST_FAILED_SINCE_LAST_CLEAR = 0x20
    TEST_NOT_COMPLETED_THIS_OPERATION_CYCLE = 0x40
    WARNING_INDICATOR_REQUESTED = 0x80

    def __init__(self):
        self.dtcs = {}
        self.dtc_setting_enabled = True

    def add_dtc(self, code, status=0x2F, freeze_frame=None):
        if not isinstance(code, int) or not 0 <= code <= 0xFFFFFF:
            raise ValueError("Cod DTC invalid.")
        if not isinstance(status, int) or not 0 <= status <= 0xFF:
            raise ValueError("Status DTC invalid.")
        if not self.dtc_setting_enabled:
            return False

        existing = self.dtcs.get(code)
        if existing is None:
            self.dtcs[code] = {
                "code": code,
                "status": status,
                "freeze_frame": (
                    dict(freeze_frame) if freeze_frame is not None else None
                ),
            }
        else:
            existing["status"] = status
            if freeze_frame is not None and existing.get("freeze_frame") is None:
                existing["freeze_frame"] = dict(freeze_frame)
        return True

    def update_status(self, code, set_bits=0, clear_bits=0):
        entry = self.dtcs.get(code)
        if entry is None:
            return False
        status = entry["status"]
        status |= set_bits & 0xFF
        status &= ~(clear_bits & 0xFF)
        entry["status"] = status & 0xFF
        return True

    def set_freeze_frame(self, code, snapshot):
        entry = self.dtcs.get(code)
        if entry is None:
            return False
        entry["freeze_frame"] = dict(snapshot)
        return True

    def get_freeze_frame(self, code):
        entry = self.dtcs.get(code)
        if entry is None or entry.get("freeze_frame") is None:
            return None
        return dict(entry["freeze_frame"])

    def set_dtc_setting(self, enabled):
        if not isinstance(enabled, bool):
            raise ValueError("Starea DTC trebuie să fie True sau False.")
        self.dtc_setting_enabled = enabled

    def is_dtc_setting_enabled(self):
        return self.dtc_setting_enabled

    def remove_dtc(self, code):
        return self.dtcs.pop(code, None) is not None

    def clear_dtcs(self, group_of_dtc=0xFFFFFF):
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
        return list(self.dtcs.values())

    def has_dtcs(self):
        return bool(self.dtcs)

    def get_dtc_count(self):
        return len(self.dtcs)
