"""Automatic ECU fault detection and manual fault injection."""

class ECUFaultMonitor:
    FAULTS = {
        "low_voltage": 0x0562,       # P0562
        "high_coolant_temp": 0x0217, # P0217
        "rpm_sensor": 0x0335,        # P0335
        "vehicle_speed_sensor": 0x0500, # P0500
    }

    def __init__(self, state, dtc_manager):
        self.state = state
        self.dtc_manager = dtc_manager
        self.injected = {name: False for name in self.FAULTS}
        self.active = set()
        self.freeze_frames = {}

    def set_injection(self, name, enabled):
        if name not in self.FAULTS:
            raise ValueError(f"Defect necunoscut: {name}")
        if not isinstance(enabled, bool):
            raise ValueError("enabled trebuie să fie bool.")
        self.injected[name] = enabled
        self.evaluate()

    def evaluate(self):
        conditions = {
            "low_voltage": self.state.voltage < 11.0,
            "high_coolant_temp": self.state.coolant_temperature > 120,
            "rpm_sensor": self.injected["rpm_sensor"],
            "vehicle_speed_sensor": self.injected["vehicle_speed_sensor"],
        }

        for name, failed in conditions.items():
            code = self.FAULTS[name]

            if failed and name not in self.active:
                snapshot = {
                    "voltage": float(self.state.voltage),
                    "coolant_temperature": self.state.coolant_temperature,
                    "engine_rpm": self.state.engine_rpm,
                    "vehicle_speed": self.state.vehicle_speed,
                }
                if self.dtc_manager.add_dtc(code, 0x2F):
                    self.freeze_frames[code] = snapshot
                    self.active.add(name)

            elif not failed and name in self.active:
                entry = self.dtc_manager.dtcs.get(code)
                if entry is not None:
                    # Defectul nu mai este prezent; păstrăm DTC-ul memorat.
                    entry["status"] &= ~0x01
                self.active.discard(name)

        # Elimină cadrele asociate DTC-urilor șterse explicit.
        stored = set(self.dtc_manager.dtcs)
        self.freeze_frames = {
            code: frame for code, frame in self.freeze_frames.items()
            if code in stored
        }

    def get_freeze_frame(self, code):
        frame = self.freeze_frames.get(code)
        return dict(frame) if frame is not None else None
