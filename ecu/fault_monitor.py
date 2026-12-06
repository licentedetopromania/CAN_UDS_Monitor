"""Automatic ECU fault detection and manual fault injection."""

class ECUFaultMonitor:
    FAULTS = {
        "low_voltage": 0x0562,
        "high_coolant_temp": 0x0217,
        "rpm_sensor": 0x0335,
        "vehicle_speed_sensor": 0x0500,
    }

    def __init__(self, state, dtc_manager):
        self.state = state
        self.dtc_manager = dtc_manager
        self.injected = {name: False for name in self.FAULTS}
        self.active = set()
        self.freeze_frames = {}
        self.operation_cycle = 0
        self.cycle_faults = set()
        self.consecutive_failed_cycles = {
            name: 0 for name in self.FAULTS
        }
        self.cycle_open = False

    def _conditions(self):
        return {
            "low_voltage": self.state.voltage < 11.0,
            "high_coolant_temp": self.state.coolant_temperature > 120,
            "rpm_sensor": self.injected["rpm_sensor"],
            "vehicle_speed_sensor": self.injected["vehicle_speed_sensor"],
        }

    def set_injection(self, name, enabled):
        if name not in self.FAULTS:
            raise ValueError(f"Defect necunoscut: {name}")
        if not isinstance(enabled, bool):
            raise ValueError("enabled trebuie să fie bool.")
        self.injected[name] = enabled
        self.evaluate()

    def _snapshot(self):
        return {
            "voltage": float(self.state.voltage),
            "coolant_temperature": self.state.coolant_temperature,
            "engine_rpm": self.state.engine_rpm,
            "vehicle_speed": self.state.vehicle_speed,
        }

    def evaluate(self):
        conditions = self._conditions()

        # Reconcile monitor state with direct/manual DTC removal or clearing.
        for name, code in self.FAULTS.items():
            if code not in self.dtc_manager.dtcs:
                self.active.discard(name)
                self.freeze_frames.pop(code, None)

        for name, failed in conditions.items():
            code = self.FAULTS[name]
            entry = self.dtc_manager.dtcs.get(code)

            if failed:
                self.cycle_faults.add(name)
                if entry is None:
                    snapshot = self._snapshot()
                    initial_status = (
                        self.dtc_manager.TEST_FAILED
                        | self.dtc_manager.TEST_FAILED_THIS_OPERATION_CYCLE
                        | self.dtc_manager.PENDING_DTC
                        | self.dtc_manager.TEST_FAILED_SINCE_LAST_CLEAR
                        | self.dtc_manager.TEST_NOT_COMPLETED_SINCE_LAST_CLEAR
                    )
                    if self.dtc_manager.add_dtc(
                        code, initial_status, snapshot
                    ):
                        self.freeze_frames[code] = snapshot
                        self.active.add(name)
                else:
                    self.active.add(name)
                    self.dtc_manager.update_status(
                        code,
                        set_bits=(
                            self.dtc_manager.TEST_FAILED
                            | self.dtc_manager.TEST_FAILED_THIS_OPERATION_CYCLE
                            | self.dtc_manager.PENDING_DTC
                            | self.dtc_manager.TEST_FAILED_SINCE_LAST_CLEAR
                        ),
                        clear_bits=(
                            self.dtc_manager.TEST_NOT_COMPLETED_THIS_OPERATION_CYCLE
                        ),
                    )
                    if entry.get("freeze_frame") is None:
                        snapshot = self._snapshot()
                        self.dtc_manager.set_freeze_frame(code, snapshot)
                        self.freeze_frames[code] = snapshot
                    elif code not in self.freeze_frames:
                        self.freeze_frames[code] = dict(entry["freeze_frame"])
            else:
                self.active.discard(name)
                if entry is not None:
                    self.dtc_manager.update_status(
                        code,
                        clear_bits=self.dtc_manager.TEST_FAILED,
                    )

        # Remove stale compatibility snapshots after explicit DTC deletion.
        self.freeze_frames = {
            code: frame for code, frame in self.freeze_frames.items()
            if code in self.dtc_manager.dtcs
        }

    def start_operation_cycle(self):
        if self.cycle_open:
            raise RuntimeError("Ciclul de funcționare este deja deschis.")

        self.operation_cycle += 1
        self.cycle_open = True
        self.cycle_faults.clear()

        for entry in self.dtc_manager.get_dtcs():
            entry["status"] &= ~(
                self.dtc_manager.TEST_FAILED_THIS_OPERATION_CYCLE
            )
            entry["status"] |= (
                self.dtc_manager.TEST_NOT_COMPLETED_THIS_OPERATION_CYCLE
            )

        return self.operation_cycle

    def end_operation_cycle(self):
        if not self.cycle_open:
            raise RuntimeError("Nu există un ciclu de funcționare deschis.")

        # Evaluate once more at the cycle boundary.
        self.evaluate()

        for name, code in self.FAULTS.items():
            entry = self.dtc_manager.dtcs.get(code)
            if name in self.cycle_faults:
                self.consecutive_failed_cycles[name] += 1
                if entry is not None:
                    self.dtc_manager.update_status(
                        code,
                        set_bits=self.dtc_manager.TEST_FAILED_THIS_OPERATION_CYCLE,
                        clear_bits=self.dtc_manager.TEST_NOT_COMPLETED_THIS_OPERATION_CYCLE,
                    )
                    if self.consecutive_failed_cycles[name] >= 2:
                        self.dtc_manager.update_status(
                            code,
                            set_bits=self.dtc_manager.CONFIRMED_DTC,
                        )
            else:
                self.consecutive_failed_cycles[name] = 0
                if entry is not None:
                    self.dtc_manager.update_status(
                        code,
                        clear_bits=self.dtc_manager.TEST_NOT_COMPLETED_THIS_OPERATION_CYCLE,
                    )

        self.cycle_open = False
        return self.operation_cycle

    def get_freeze_frame(self, code):
        frame = self.dtc_manager.get_freeze_frame(code)
        if frame is not None:
            return frame
        frame = self.freeze_frames.get(code)
        return dict(frame) if frame is not None else None
