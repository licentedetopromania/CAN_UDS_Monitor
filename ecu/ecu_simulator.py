import queue
import threading
import time

from ecu.did_manager import DIDManager
from ecu.dtc_manager import DTCManager
from ecu.ecu_state import ECUState
from ecu.fault_monitor import ECUFaultMonitor
from ecu.security_access import SecurityAccess


class ECUSimulator:
    """Procesează cereri UDS pentru un ECU virtual."""

    FUEL_PUMP_DID = 0xF200
    COOLING_FAN_DID = 0xF201
    WARNING_LAMP_DID = 0xF202

    DYNAMIC_DID_MIN = 0xF300
    DYNAMIC_DID_MAX = 0xF3FF

    MEMORY_BASE_ADDRESS = 0x10000000
    MEMORY_SIZE = 4096

    MAX_ROE_NOTIFICATIONS = 1000

    # Singurele servicii permise în ServiceToRespondToRecord.
    ROE_ALLOWED_SERVICE_RECORDS = frozenset({
        0x19,  # Read DTC Information
        0x22,  # Read Data By Identifier
        0x23,  # Read Memory By Address
    })

    ROE_TIMER_INTERVALS = {
        0x01: 1.000,
        0x02: 0.300,
        0x03: 0.025,
    }

    # Duratele standardizate pentru eventWindowTime.
    # Valoarea 0x00 reprezintă o fereastră fără limită de timp.
    ROE_EVENT_WINDOW_DURATIONS = {
        0x00: None,
        0x01: 1.0,
        0x02: 10.0,
        0x03: 60.0,
        0x04: 600.0,
        0x05: 3600.0,
        0x06: 36000.0,
        0x07: 86400.0,
        0x08: 864000.0,
        0x09: 8640000.0,
    }

    def __init__(self, vin="WVWZZZ1JZXW000001"):
        self.state = ECUState()
        self.did_manager = DIDManager(self.state, vin)
        self.dtc_manager = DTCManager()
        self.fault_monitor = ECUFaultMonitor(
            self.state, self.dtc_manager
        )
        self.security = SecurityAccess(self.state)

        self.communication_control_type = 0x00
        self.communication_type = 0x01
        self.rx_enabled = True
        self.tx_enabled = True

        self.memory = bytearray(
            index & 0xFF for index in range(self.MEMORY_SIZE)
        )

        self.routines = {
            0x0201: {
                "name": "ECU Self-Test",
                "status": "not_started",
                "result": 0x00,
            },
            0x0202: {
                "name": "Engine System Test",
                "status": "not_started",
                "result": 0x00,
            },
            0x0203: {
                "name": "Communication Test",
                "status": "not_started",
                "result": 0x00,
            },
        }

        self.outputs = {
            self.FUEL_PUMP_DID: {
                "name": "Fuel Pump",
                "default": 0x00,
                "value": 0x00,
                "control_parameter": 0x00,
            },
            self.COOLING_FAN_DID: {
                "name": "Cooling Fan",
                "default": 0x00,
                "value": 0x00,
                "control_parameter": 0x00,
            },
            self.WARNING_LAMP_DID: {
                "name": "Warning Lamp",
                "default": 0x00,
                "value": 0x00,
                "control_parameter": 0x00,
            },
        }

        self.state.set_engine_start_guard(
            lambda: self.outputs[self.FUEL_PUMP_DID]["value"] == 0x01
        )

        self.dynamic_dids = {}

        # RESPONSE ON EVENT - SERVICE 0x86
        self._uds_lock = threading.RLock()
        self._roe_lock = threading.RLock()
        self._roe_check_lock = threading.Lock()

        self._roe_events = {}
        self._roe_next_event_id = 1

        self._roe_notification_queue = queue.Queue(
            maxsize=self.MAX_ROE_NOTIFICATIONS
        )

        self._roe_dropped_notifications = 0
        self._roe_last_dtc_snapshot = {}
        self._roe_last_did_values = {}
        self._roe_timer_deadlines = {}

        # Momentul expirării ferestrei pentru fiecare eveniment.
        # None înseamnă că evenimentul nu are limită de timp.
        self._roe_event_deadlines = {}

    @staticmethod
    def negative_response(service_id, nrc):
        return bytes([0x7F, service_id, nrc])

    def process_request(self, request):
        """Procesează o cerere UDS și returnează răspunsul."""

        with self._uds_lock:
            return self._process_request_locked(request)

    def _process_request_locked(self, request):
        if not isinstance(request, (bytes, bytearray)) or len(request) == 0:
            raise ValueError("Cerere UDS invalidă sau goală.")

        request = bytes(request)

        # Detect faults independently of GUI refresh cycles.
        self.fault_monitor.evaluate()

        service_id = request[0]

        handlers = {
            0x10: self._diagnostic_session_control,
            0x11: self._ecu_reset,
            0x14: self._clear_diagnostic_information,
            0x19: self._read_dtc_information,
            0x22: self._read_data_by_identifier,
            0x23: self._read_memory_by_address,
            0x27: self._security_access,
            0x28: self._communication_control,
            0x2C: self._dynamically_define_data_identifier,
            0x2E: self._write_data_by_identifier,
            0x2F: self._input_output_control_by_identifier,
            0x31: self._routine_control,
            0x3D: self._write_memory_by_address,
            0x3E: self._tester_present,
            0x85: self._control_dtc_setting,
            0x86: self._response_on_event,
        }

        handler = handlers.get(service_id)

        if handler is None:
            return self.negative_response(service_id, 0x11)

        try:
            response = handler(request)

            # After a successful Clear Diagnostic Information (0x14),
            # do not immediately recreate DTCs from still-active faults.
            # The next normal evaluation may detect and store them again.
            if not (service_id == 0x14 and response == bytes([0x54])):
                self.fault_monitor.evaluate()

            return response
        except (ValueError, OverflowError):
            return self.negative_response(service_id, 0x31)

    # --------------------------------------------------
    # DIAGNOSTIC SESSION CONTROL - SERVICE 0x10
    # --------------------------------------------------

    def _diagnostic_session_control(self, request):
        if len(request) != 2:
            return self.negative_response(0x10, 0x13)

        subfunction = request[1]
        session = subfunction & 0x7F

        if session not in (0x01, 0x02, 0x03):
            return self.negative_response(0x10, 0x12)

        self.state.set_session(session)

        # Bitul 7 suprimă numai răspunsul pozitiv; tranziția de sesiune
        # se execută în continuare. Răspunsurile negative nu se suprimă.
        if subfunction & 0x80:
            return None

        return bytes([0x50, session, 0x00, 0x32, 0x01, 0xF4])

    # --------------------------------------------------
    # ECU RESET - SERVICE 0x11
    # --------------------------------------------------

    def _ecu_reset(self, request):
        if len(request) != 2:
            return self.negative_response(0x11, 0x13)

        reset_type = request[1] & 0x7F

        if reset_type not in (0x01, 0x02, 0x03):
            return self.negative_response(0x11, 0x12)

        self.state.reset(reset_type)
        self.security.reset()

        self.communication_control_type = 0x00
        self.communication_type = 0x01
        self.rx_enabled = True
        self.tx_enabled = True

        for routine in self.routines.values():
            routine["status"] = "not_started"
            routine["result"] = 0x00

        self._reset_outputs()
        self.dynamic_dids.clear()

        # ECU Reset șterge și starea Response On Event.
        # Ordinea lock-urilor este aceeași ca în operațiile ROE:
        # _roe_check_lock înainte de _roe_lock.
        with self._roe_check_lock:
            with self._roe_lock:
                self._roe_events.clear()
                self._roe_next_event_id = 1
                self._roe_last_dtc_snapshot = self._get_dtc_snapshot()
                self._roe_last_did_values.clear()
                self._roe_timer_deadlines.clear()
                self._roe_event_deadlines.clear()
                self._roe_dropped_notifications = 0
                self._clear_response_on_event_queue_unlocked()

        # Bitul 7 suprimă doar răspunsul pozitiv.
        if request[1] & 0x80:
            return None

        return bytes([0x51, reset_type])

    # --------------------------------------------------
    # COMMUNICATION CONTROL - SERVICE 0x28
    # --------------------------------------------------

    def _communication_control(self, request):
        if len(request) != 3:
            return self.negative_response(0x28, 0x13)

        subfunction = request[1]
        control_type = subfunction & 0x7F
        communication_type = request[2]

        if control_type not in (0x00, 0x01, 0x02, 0x03):
            return self.negative_response(0x28, 0x12)

        if communication_type not in (0x01, 0x02, 0x03):
            return self.negative_response(0x28, 0x31)

        if control_type == 0x00:
            self.rx_enabled = True
            self.tx_enabled = True
        elif control_type == 0x01:
            self.rx_enabled = True
            self.tx_enabled = False
        elif control_type == 0x02:
            self.rx_enabled = False
            self.tx_enabled = True
        elif control_type == 0x03:
            self.rx_enabled = False
            self.tx_enabled = False

        self.communication_control_type = control_type
        self.communication_type = communication_type

        if subfunction & 0x80:
            return None

        return bytes([0x68, control_type])

    # --------------------------------------------------
    # DYNAMICALLY DEFINE DATA IDENTIFIER - SERVICE 0x2C
    # --------------------------------------------------

    def _dynamically_define_data_identifier(self, request):
        """Procesează UDS Dynamically Define Data Identifier."""

        if len(request) < 2:
            return self.negative_response(0x2C, 0x13)

        subfunction = request[1]
        control_type = subfunction & 0x7F

        if control_type == 0x01:
            if len(request) != 8:
                return self.negative_response(0x2C, 0x13)

            dynamic_did = int.from_bytes(request[2:4], "big")
            source_did = int.from_bytes(request[4:6], "big")
            position = request[6]
            memory_size = request[7]

            if not self.DYNAMIC_DID_MIN <= dynamic_did <= self.DYNAMIC_DID_MAX:
                return self.negative_response(0x2C, 0x31)

            if position == 0 or memory_size == 0:
                return self.negative_response(0x2C, 0x31)

            source_value = self.did_manager.read_did(source_did)

            if source_value is None:
                return self.negative_response(0x2C, 0x31)

            source_value = bytes(source_value)

            start = position - 1
            end = start + memory_size

            if end > len(source_value):
                return self.negative_response(0x2C, 0x31)

            self.dynamic_dids[dynamic_did] = {
                "type": "identifier",
                "source_did": source_did,
                "position": start,
                "memory_size": memory_size,
            }

            response = bytes([
                0x6C,
                0x01,
                (dynamic_did >> 8) & 0xFF,
                dynamic_did & 0xFF,
            ])

            if subfunction & 0x80:
                return None

            return response

        elif control_type == 0x02:
            if len(request) < 6:
                return self.negative_response(0x2C, 0x13)

            dynamic_did = int.from_bytes(request[2:4], "big")
            address_and_length_format = request[4]

            address_length = (address_and_length_format >> 4) & 0x0F
            memory_size_length = address_and_length_format & 0x0F

            if address_length > 4 or memory_size_length > 4:
                return self.negative_response(0x2C, 0x31)

            expected_length = 5 + address_length + memory_size_length

            if len(request) != expected_length:
                return self.negative_response(0x2C, 0x13)

            address_start = 5
            address_end = address_start + address_length
            size_end = address_end + memory_size_length

            address = int.from_bytes(
                request[address_start:address_end],
                "big"
            )

            memory_size = int.from_bytes(
                request[address_end:size_end],
                "big"
            )

            if not self.DYNAMIC_DID_MIN <= dynamic_did <= self.DYNAMIC_DID_MAX:
                return self.negative_response(0x2C, 0x31)

            if memory_size == 0:
                return self.negative_response(0x2C, 0x31)

            memory_offset = address - self.MEMORY_BASE_ADDRESS
            memory_end = memory_offset + memory_size

            if memory_offset < 0 or memory_end > len(self.memory):
                return self.negative_response(0x2C, 0x31)

            self.dynamic_dids[dynamic_did] = {
                "type": "memory_address",
                "address": address,
                "memory_size": memory_size,
            }

            response = bytes([
                0x6C,
                0x02,
                (dynamic_did >> 8) & 0xFF,
                dynamic_did & 0xFF,
            ])

            if subfunction & 0x80:
                return None

            return response

        elif control_type == 0x03:
            if len(request) != 4:
                return self.negative_response(0x2C, 0x13)

            dynamic_did = int.from_bytes(request[2:4], "big")

            if dynamic_did not in self.dynamic_dids:
                return self.negative_response(0x2C, 0x31)

            del self.dynamic_dids[dynamic_did]

            response = bytes([
                0x6C,
                0x03,
                (dynamic_did >> 8) & 0xFF,
                dynamic_did & 0xFF,
            ])

            if subfunction & 0x80:
                return None

            return response

        return self.negative_response(0x2C, 0x12)
            # --------------------------------------------------
    # INPUT OUTPUT CONTROL - SERVICE 0x2F
    # --------------------------------------------------

    def _reset_outputs(self):
        for output in self.outputs.values():
            output["value"] = output["default"]
            output["control_parameter"] = 0x00

    def _input_output_control_by_identifier(self, request):
        if len(request) < 4:
            return self.negative_response(0x2F, 0x13)

        # Este necesară sesiunea Extended.
        if self.state.session != 0x03:
            return self.negative_response(0x2F, 0x7F)

        # Este necesar Security Access deblocat.
        if not self.state.security_unlocked:
            return self.negative_response(0x2F, 0x33)

        did = int.from_bytes(request[1:3], byteorder="big")
        control_parameter = request[3]
        control_option_record = request[4:]

        output = self.outputs.get(did)

        if output is None:
            return self.negative_response(0x2F, 0x31)

        if control_parameter not in (0x00, 0x01, 0x02, 0x03):
            return self.negative_response(0x2F, 0x12)

        if control_parameter == 0x00:
            if control_option_record:
                return self.negative_response(0x2F, 0x13)

            output["value"] = output["default"]
            output["control_parameter"] = 0x00

        elif control_parameter == 0x01:
            if control_option_record:
                return self.negative_response(0x2F, 0x13)

            output["value"] = output["default"]
            output["control_parameter"] = 0x01

        elif control_parameter == 0x02:
            if control_option_record:
                return self.negative_response(0x2F, 0x13)

            output["control_parameter"] = 0x02

        elif control_parameter == 0x03:
            if len(control_option_record) != 1:
                return self.negative_response(0x2F, 0x13)

            requested_value = control_option_record[0]

            if requested_value not in (0x00, 0x01):
                return self.negative_response(0x2F, 0x31)

            output["value"] = requested_value
            output["control_parameter"] = 0x03

        if (
            did == self.FUEL_PUMP_DID
            and output["value"] == 0x00
            and self.state.engine_running
        ):
            self.state.set_engine_rpm(0)

        return bytes([
            0x6F,
            (did >> 8) & 0xFF,
            did & 0xFF,
            control_parameter,
            output["value"],
        ])

    # --------------------------------------------------
    # ROUTINE CONTROL - SERVICE 0x31
    # --------------------------------------------------

    def _execute_routine_test(self, routine_id):
        """Execută verificarea asociată unei rutine și returnează PASS/FAIL."""

        if routine_id == 0x0201:
            # ECU Self-Test: verifică defectele active monitorizate.
            conditions = self.fault_monitor._conditions()
            return 0x01 if not any(conditions.values()) else 0x02

        if routine_id == 0x0202:
            # Engine System Test: verifică starea motorului și senzorul RPM.
            engine_ok = (
                self.state.engine_running
                and self.state.engine_rpm > 0
                and not self.fault_monitor.injected["rpm_sensor"]
                and self.state.coolant_temperature <= 120
            )
            return 0x01 if engine_ok else 0x02

        if routine_id == 0x0203:
            # Communication Test: ambele direcții trebuie să fie disponibile.
            communication_ok = (
                self.state.communication_active
                and self.rx_enabled
                and self.tx_enabled
            )
            return 0x01 if communication_ok else 0x02

        return 0x02

    def _routine_control(self, request):
        if len(request) < 4:
            return self.negative_response(0x31, 0x13)

        subfunction = request[1]
        control_type = subfunction & 0x7F
        routine_id = int.from_bytes(request[2:4], byteorder="big")

        if control_type not in (0x01, 0x02, 0x03):
            return self.negative_response(0x31, 0x12)

        routine = self.routines.get(routine_id)

        if routine is None:
            return self.negative_response(0x31, 0x31)

        if control_type == 0x01:
            if routine["status"] == "running":
                return self.negative_response(0x31, 0x24)

            routine["status"] = "running"
            routine["result"] = self._execute_routine_test(routine_id)

        elif control_type == 0x02:
            if routine["status"] != "running":
                return self.negative_response(0x31, 0x24)

            # Oprirea nu modifică rezultatul testului deja executat.
            routine["status"] = "stopped"

        elif control_type == 0x03:
            if routine["status"] == "not_started":
                return self.negative_response(0x31, 0x24)

        response = bytes([
            0x71,
            control_type,
            (routine_id >> 8) & 0xFF,
            routine_id & 0xFF,
            routine["result"],
        ])

        if subfunction & 0x80:
            return None

        return response

    # --------------------------------------------------
    # READ DATA BY IDENTIFIER - SERVICE 0x22
    # --------------------------------------------------

    def _read_data_by_identifier(self, request):
        if len(request) < 3 or (len(request) - 1) % 2 != 0:
            return self.negative_response(0x22, 0x13)

        response = bytearray([0x62])

        for index in range(1, len(request), 2):
            did = int.from_bytes(request[index:index + 2], "big")

            if did in self.dynamic_dids:
                definition = self.dynamic_dids[did]

                if definition["type"] == "identifier":
                    source_value = self.did_manager.read_did(
                        definition["source_did"]
                    )

                    if source_value is None:
                        return self.negative_response(0x22, 0x31)

                    source_value = bytes(source_value)
                    start_pos = definition["position"]
                    end_pos = start_pos + definition["memory_size"]
                    value = source_value[start_pos:end_pos]

                    if len(value) != definition["memory_size"]:
                        return self.negative_response(0x22, 0x31)

                elif definition["type"] == "memory_address":
                    offset = (
                        definition["address"] - self.MEMORY_BASE_ADDRESS
                    )
                    end_pos = offset + definition["memory_size"]

                    if offset < 0 or end_pos > len(self.memory):
                        return self.negative_response(0x22, 0x31)

                    value = bytes(self.memory[offset:end_pos])

                else:
                    return self.negative_response(0x22, 0x31)

            else:
                value = self.did_manager.read_did(did)

                if value is None:
                    return self.negative_response(0x22, 0x31)

                value = bytes(value)

            response.extend([
                (did >> 8) & 0xFF,
                did & 0xFF,
            ])
            response.extend(value)

        return bytes(response)

    # --------------------------------------------------
    # WRITE DATA BY IDENTIFIER - SERVICE 0x2E
    # --------------------------------------------------

    def _write_data_by_identifier(self, request):
        if len(request) < 4:
            return self.negative_response(0x2E, 0x13)

        # Este necesară sesiunea Extended.
        if self.state.session != 0x03:
            return self.negative_response(0x2E, 0x7F)

        # Este necesar Security Access deblocat.
        if not self.state.security_unlocked:
            return self.negative_response(0x2E, 0x33)

        did = int.from_bytes(request[1:3], byteorder="big")
        data = request[3:]

        current_value = self.did_manager.read_did(did)

        if current_value is None:
            return self.negative_response(0x2E, 0x31)

        if did not in self.did_manager.writable_dids:
            return self.negative_response(0x2E, 0x31)

        if len(data) != len(current_value):
            return self.negative_response(0x2E, 0x13)

        try:
            self.did_manager.write_did(did, data)
        except (ValueError, OverflowError):
            return self.negative_response(0x2E, 0x31)

        return bytes([
            0x6E,
            (did >> 8) & 0xFF,
            did & 0xFF,
        ])

    def _read_memory_by_address(self, request):
        if len(request) < 3:
            return self.negative_response(0x23, 0x13)

        address_and_length_format = request[1]

        address_length = (
            ((address_and_length_format >> 4) & 0x0F) + 1
        )
        memory_size_length = (
            (address_and_length_format & 0x0F) + 1
        )

        if address_length > 4 or memory_size_length > 4:
            return self.negative_response(0x23, 0x31)

        expected_length = 2 + address_length + memory_size_length

        if len(request) != expected_length:
            return self.negative_response(0x23, 0x13)

        address_start = 2
        address_end = address_start + address_length
        size_end = address_end + memory_size_length

        address = int.from_bytes(
            request[address_start:address_end],
            byteorder="big"
        )
        memory_size = int.from_bytes(
            request[address_end:size_end],
            byteorder="big"
        )

        if memory_size == 0:
            return self.negative_response(0x23, 0x31)

        memory_offset = address - self.MEMORY_BASE_ADDRESS
        memory_end = memory_offset + memory_size

        if memory_offset < 0 or memory_end > len(self.memory):
            return self.negative_response(0x23, 0x31)

        memory_data = bytes(self.memory[memory_offset:memory_end])

        return bytes([0x63]) + memory_data

    # --------------------------------------------------
    # WRITE MEMORY BY ADDRESS - SERVICE 0x3D
    # --------------------------------------------------

    def _write_memory_by_address(self, request):
        if len(request) < 3:
            return self.negative_response(0x3D, 0x13)

        address_and_length_format = request[1]

        address_length = (address_and_length_format >> 4) & 0x0F
        memory_size_length = address_and_length_format & 0x0F

        if not (1 <= address_length <= 4):
            return self.negative_response(0x3D, 0x31)

        if not (1 <= memory_size_length <= 4):
            return self.negative_response(0x3D, 0x31)

        address_start = 2
        address_end = address_start + address_length
        size_end = address_end + memory_size_length

        if len(request) < size_end:
            return self.negative_response(0x3D, 0x13)

        address = int.from_bytes(
            request[address_start:address_end],
            byteorder="big"
        )
        memory_size = int.from_bytes(
            request[address_end:size_end],
            byteorder="big"
        )

        if memory_size == 0:
            return self.negative_response(0x3D, 0x31)

        expected_length = size_end + memory_size

        if len(request) != expected_length:
            return self.negative_response(0x3D, 0x13)

        # Memory Write este permis în Extended Diagnostic Session.
        if self.state.session != 0x03:
            return self.negative_response(0x3D, 0x7E)

        if not self.state.security_unlocked:
            return self.negative_response(0x3D, 0x33)

        memory_offset = address - self.MEMORY_BASE_ADDRESS
        memory_end = memory_offset + memory_size

        if memory_offset < 0 or memory_end > len(self.memory):
            return self.negative_response(0x3D, 0x31)

        data = request[size_end:]
        self.memory[memory_offset:memory_end] = data

        return (
            bytes([0x7D, address_and_length_format])
            + address.to_bytes(address_length, byteorder="big")
            + memory_size.to_bytes(memory_size_length, byteorder="big")
        )
    def _security_access(self, request):
        if len(request) < 2:
            return self.negative_response(0x27, 0x13)

        subfunction = request[1] & 0x7F

        if subfunction == 0x01:
            if len(request) != 2:
                return self.negative_response(0x27, 0x13)

            if self.security.is_locked:
                return self.negative_response(0x27, 0x36)

            seed = self.security.generate_seed()
            return bytes([0x67, 0x01]) + seed

        if subfunction == 0x02:
            if len(request) != 6:
                return self.negative_response(0x27, 0x13)

            if self.security.is_locked:
                return self.negative_response(0x27, 0x36)

            if self.security._seed is None:
                return self.negative_response(0x27, 0x24)

            key = request[2:6]

            if self.security.verify_key(key):
                return bytes([0x67, 0x02])

            return self.negative_response(0x27, 0x35)

        return self.negative_response(0x27, 0x12)

    # --------------------------------------------------
    # TESTER PRESENT - SERVICE 0x3E
    # --------------------------------------------------

    def _tester_present(self, request):
        if len(request) != 2:
            return self.negative_response(0x3E, 0x13)

        subfunction = request[1]

        if (subfunction & 0x7F) != 0x00:
            return self.negative_response(0x3E, 0x12)

        if subfunction & 0x80:
            return None

        return bytes([0x7E, 0x00])

    # --------------------------------------------------
    # CLEAR DIAGNOSTIC INFORMATION - SERVICE 0x14
    # --------------------------------------------------

    def _clear_diagnostic_information(self, request):
        if len(request) != 4:
            return self.negative_response(0x14, 0x13)

        if self.state.session == 0x01:
            return self.negative_response(0x14, 0x22)

        group = int.from_bytes(request[1:4], "big")
        self.dtc_manager.clear_dtcs(group)

        return bytes([0x54])

    # --------------------------------------------------
    # READ DTC INFORMATION - SERVICE 0x19
    # --------------------------------------------------

    def _read_dtc_information(self, request):
        if len(request) < 2:
            return self.negative_response(0x19, 0x13)

        subfunction = request[1] & 0x7F

        # Report DTC by status mask (19 02).
        if subfunction == 0x02:
            if len(request) != 3:
                return self.negative_response(0x19, 0x13)

            status_mask = request[2]
            matching_dtcs = [
                dtc for dtc in self.dtc_manager.get_dtcs()
                if dtc["status"] & status_mask
            ]

            response = bytearray([0x59, 0x02, 0xFF])

            for dtc in matching_dtcs:
                response.extend(dtc["code"].to_bytes(3, "big"))
                response.append(dtc["status"])

            return bytes(response)

        # Report DTC snapshot record by DTC number (19 04).
        if subfunction == 0x04:
            if len(request) != 6:
                return self.negative_response(0x19, 0x13)

            code = int.from_bytes(request[2:5], "big")
            record_number = request[5]

            if record_number != 0x01:
                return self.negative_response(0x19, 0x31)

            entry = self.dtc_manager.dtcs.get(code)
            snapshot = self.fault_monitor.get_freeze_frame(code)

            if entry is None or snapshot is None:
                return self.negative_response(0x19, 0x31)

            # Use existing DID encoders to preserve the project's
            # established UDS data representation.
            snapshot_dids = (
                (0xF40F, 2),  # Voltage, millivolts
                (0xF405, 1),  # Coolant temperature, offset +40
                (0xF40C, 2),  # Engine RPM, multiplier 4
                (0xF40D, 1),  # Vehicle speed, km/h
            )

            response = bytearray([
                0x59,
                0x04,
                *code.to_bytes(3, "big"),
                entry["status"],
                record_number,
                len(snapshot_dids),
            ])

            for did, expected_length in snapshot_dids:
                if did == 0xF40F:
                    value = int(snapshot["voltage"] * 1000).to_bytes(2, "big")
                elif did == 0xF405:
                    value = bytes([int(snapshot["coolant_temperature"] + 40)])
                elif did == 0xF40C:
                    value = int(snapshot["engine_rpm"] * 4).to_bytes(2, "big")
                else:
                    value = bytes([int(snapshot["vehicle_speed"])])

                if len(value) != expected_length:
                    return self.negative_response(0x19, 0x31)

                response.extend(did.to_bytes(2, "big"))
                response.extend(value)

            return bytes(response)

        return self.negative_response(0x19, 0x12)

    # --------------------------------------------------
    # CONTROL DTC SETTING - SERVICE 0x85
    # --------------------------------------------------

    def _control_dtc_setting(self, request):
        if len(request) != 2:
            return self.negative_response(0x85, 0x13)

        subfunction = request[1]
        control_type = subfunction & 0x7F

        if control_type not in (0x01, 0x02):
            return self.negative_response(0x85, 0x12)

        if control_type == 0x01:
            self.dtc_manager.set_dtc_setting(True)
        else:
            self.dtc_manager.set_dtc_setting(False)

        if subfunction & 0x80:
            return None

        return bytes([0xC5, control_type])

    # --------------------------------------------------
    # RESPONSE ON EVENT - SERVICE 0x86
    # --------------------------------------------------
    def _response_on_event(self, request):
        """
        Implementare ROE pentru simulator.

        Formate:
          86 01 [DTC mask] [eventWindowTime] [service record...]
          86 02 [timer type] [eventWindowTime] [service record...]
          86 03 [DID_H] [DID_L] [eventWindowTime] [service record...]

        Subfuncțiile:
          00 = Stop
          01 = Configure DTC event
          02 = Configure timer event
          03 = Configure DID event
          04 = Report configured events
          05 = Start
          06 = Clear configured events
        """

        if len(request) < 2:
            return self.negative_response(0x86, 0x13)

        subfunction_byte = request[1]
        subfunction = subfunction_byte & 0x7F
        suppress_positive_response = bool(subfunction_byte & 0x80)

        if subfunction == 0x00:
            if len(request) != 2:
                return self.negative_response(0x86, 0x13)

            # Stop păstrează notificările deja generate.
            with self._roe_check_lock:
                with self._roe_lock:
                    for event in self._roe_events.values():
                        event["active"] = False

                    self._roe_timer_deadlines.clear()
                    self._roe_event_deadlines.clear()

            response = bytes([0xC6, 0x00])

        elif subfunction == 0x01:
            response = self._roe_configure_dtc_event(request)

        elif subfunction == 0x02:
            response = self._roe_configure_timer_event(request)

        elif subfunction == 0x03:
            response = self._roe_configure_did_event(request)

        elif subfunction == 0x04:
            if len(request) != 2:
                return self.negative_response(0x86, 0x13)

            response = self._roe_report_events()

        elif subfunction == 0x05:
            if len(request) != 2:
                return self.negative_response(0x86, 0x13)

            response = self._roe_start_events()

        elif subfunction == 0x06:
            if len(request) != 2:
                return self.negative_response(0x86, 0x13)

            # Clear șterge evenimentele și notificările în așteptare.
            with self._roe_check_lock:
                with self._roe_lock:
                    self._roe_events.clear()
                    self._roe_last_did_values.clear()
                    self._roe_last_dtc_snapshot = self._get_dtc_snapshot()
                    self._roe_timer_deadlines.clear()
                    self._roe_event_deadlines.clear()

                    self._clear_response_on_event_queue_unlocked()

            response = bytes([0xC6, 0x06])

        else:
            return self.negative_response(0x86, 0x12)

        if response is None:
            return None

        if response[0] == 0x7F:
            return response

        if suppress_positive_response:
            return None

        return response

    # --------------------------------------------------
    # ROE SERVICE RECORD VALIDATION
    # --------------------------------------------------

    def _roe_validate_service_record(self, service_record):
        """
        Validează ServiceToRespondToRecord fără să execute serviciul.
        Returnează None dacă este valid, NRC 0x13 pentru structură
        invalidă sau NRC 0x31 pentru serviciu/parametri neacceptați.
        """
        if not service_record:
            return 0x13

        service_id = service_record[0]

        if service_id not in self.ROE_ALLOWED_SERVICE_RECORDS:
            return 0x31

        # Read DTC Information: doar subfuncția 0x02 este implementată.
        if service_id == 0x19:
            if len(service_record) < 2:
                return 0x13

            subfunction = service_record[1] & 0x7F

            if subfunction != 0x02:
                return 0x31

            if len(service_record) != 3:
                return 0x13

            return None

        # Read Data By Identifier.
        if service_id == 0x22:
            if len(service_record) < 3:
                return 0x13

            if (len(service_record) - 1) % 2 != 0:
                return 0x13

            for index in range(1, len(service_record), 2):
                did = int.from_bytes(
                    service_record[index:index + 2], "big"
                )

                if self._read_monitorable_did(did) is None:
                    return 0x31

            return None

        # Read Memory By Address.
        if service_id == 0x23:
            if len(service_record) < 2:
                return 0x13

            alfid = service_record[1]
            address_length = (alfid >> 4) & 0x0F
            memory_size_length = alfid & 0x0F

            if not (1 <= address_length <= 4):
                return 0x31

            if not (1 <= memory_size_length <= 4):
                return 0x31

            expected_length = 2 + address_length + memory_size_length

            if len(service_record) != expected_length:
                return 0x13

            address_start = 2
            address_end = address_start + address_length
            size_end = address_end + memory_size_length

            address = int.from_bytes(
                service_record[address_start:address_end], "big"
            )
            memory_size = int.from_bytes(
                service_record[address_end:size_end], "big"
            )

            if memory_size == 0:
                return 0x31

            memory_offset = address - self.MEMORY_BASE_ADDRESS
            memory_end = memory_offset + memory_size

            if memory_offset < 0 or memory_end > len(self.memory):
                return 0x31

            return None

        return 0x31

    def _roe_parse_common_record(self, request, parameter_length):
        """Extrage parametrii comuni și validează Service Record."""

        minimum_length = 2 + parameter_length + 1 + 1

        if len(request) < minimum_length:
            raise ValueError("Înregistrare ROE incompletă.")

        parameter_start = 2
        parameter_end = parameter_start + parameter_length

        event_parameter = request[parameter_start:parameter_end]
        event_window_time = request[parameter_end]
        service_record = bytes(request[parameter_end + 1:])

        if event_window_time not in self.ROE_EVENT_WINDOW_DURATIONS:
            raise ValueError("eventWindowTime invalid.")

        validation_nrc = self._roe_validate_service_record(
            service_record
        )

        if validation_nrc is not None:
            raise ROEServiceRecordError(validation_nrc)

        return (
            event_parameter,
            event_window_time,
            service_record,
        )

    def _roe_create_event(
        self,
        event_type,
        event_parameter,
        event_window_time,
        service_record,
    ):
        """Înregistrează un eveniment nou."""

        with self._roe_lock:
            event_id = self._roe_next_event_id
            self._roe_next_event_id += 1

            event = {
                "id": event_id,
                "type": event_type,
                "parameter": event_parameter,
                "event_window_time": event_window_time,
                "service_record": bytes(service_record),
                "active": False,
                "created_at": time.monotonic(),
            }

            if event_type == "did":
                did = int.from_bytes(event_parameter, "big")
                current_value = self._read_monitorable_did(did)

                if current_value is None:
                    return None

                self._roe_last_did_values[event_id] = current_value

            elif event_type == "dtc":
                self._roe_last_dtc_snapshot = self._get_dtc_snapshot()

            self._roe_events[event_id] = event

            return event_id

    def _roe_configure_dtc_event(self, request):
        try:
            parameters, window, service_record = (
                self._roe_parse_common_record(request, 1)
            )

            status_mask = parameters[0]

            if status_mask == 0:
                return self.negative_response(0x86, 0x31)

            event_id = self._roe_create_event(
                "dtc",
                parameters,
                window,
                service_record,
            )

            if event_id is None:
                return self.negative_response(0x86, 0x31)

            return bytes([0xC6, 0x01, status_mask])

        except ROEServiceRecordError as error:
            return self.negative_response(0x86, error.nrc)
        except ValueError:
            return self.negative_response(0x86, 0x13)

    def _roe_configure_timer_event(self, request):
        try:
            parameters, window, service_record = (
                self._roe_parse_common_record(request, 1)
            )

            timer_type = parameters[0]

            if timer_type not in self.ROE_TIMER_INTERVALS:
                return self.negative_response(0x86, 0x31)

            event_id = self._roe_create_event(
                "timer",
                parameters,
                window,
                service_record,
            )

            if event_id is None:
                return self.negative_response(0x86, 0x31)

            return bytes([0xC6, 0x02, timer_type])

        except ROEServiceRecordError as error:
            return self.negative_response(0x86, error.nrc)
        except ValueError:
            return self.negative_response(0x86, 0x13)

    def _roe_configure_did_event(self, request):
        try:
            parameters, window, service_record = (
                self._roe_parse_common_record(request, 2)
            )

            did = int.from_bytes(parameters, "big")

            current_value = self._read_monitorable_did(did)

            if current_value is None:
                return self.negative_response(0x86, 0x31)

            event_id = self._roe_create_event(
                "did",
                parameters,
                window,
                service_record,
            )

            if event_id is None:
                return self.negative_response(0x86, 0x31)

            return bytes([
                0xC6,
                0x03,
                (did >> 8) & 0xFF,
                did & 0xFF,
            ])

        except ROEServiceRecordError as error:
            return self.negative_response(0x86, error.nrc)
        except ValueError:
            return self.negative_response(0x86, 0x13)

    def _roe_start_events(self):
        """
        Activează evenimentele și pornește ferestrele de timp.

        Fiecare apel Start resetează deadline-ul fiecărui eveniment.
        """

        now = time.monotonic()
        started = 0

        with self._roe_check_lock:
            with self._roe_lock:
                for event_id, event in self._roe_events.items():
                    event["active"] = True
                    started += 1

                    duration = self.ROE_EVENT_WINDOW_DURATIONS[
                        event["event_window_time"]
                    ]

                    if duration is None:
                        self._roe_event_deadlines[event_id] = None
                    else:
                        self._roe_event_deadlines[event_id] = (
                            now + duration
                        )

                    if event["type"] == "timer":
                        timer_type = event["parameter"][0]
                        interval = self.ROE_TIMER_INTERVALS[timer_type]
                        self._roe_timer_deadlines[event_id] = now + interval

                    elif event["type"] == "did":
                        did = int.from_bytes(event["parameter"], "big")
                        self._roe_last_did_values[event_id] = (
                            self._read_monitorable_did(did)
                        )

                self._roe_last_dtc_snapshot = self._get_dtc_snapshot()

        if started == 0:
            return self.negative_response(0x86, 0x24)

        return bytes([0xC6, 0x05])

    def _roe_report_events(self):
        """Raportează configurările evenimentelor."""

        response = bytearray([0xC6, 0x04])

        with self._roe_lock:
            events = list(self._roe_events.values())

            response.append(len(events) & 0xFF)

            for event in events:
                type_code = {
                    "dtc": 0x01,
                    "timer": 0x02,
                    "did": 0x03,
                }[event["type"]]

                response.extend([
                    event["id"] & 0xFF,
                    type_code,
                    0x01 if event["active"] else 0x00,
                    event["event_window_time"],
                ])

                response.extend(event["parameter"])

        return bytes(response)

    # --------------------------------------------------
    # RESPONSE ON EVENT - MONITORING
    # --------------------------------------------------

    def _get_dtc_snapshot(self):
        """Returnează o copie simplă a stării DTC."""

        return {
            dtc["code"]: dtc["status"]
            for dtc in self.dtc_manager.get_dtcs()
        }

    def _read_monitorable_did(self, did):
        """Citește DID-uri standard sau DID-uri dinamice."""

        if did in self.dynamic_dids:
            definition = self.dynamic_dids[did]

            if definition["type"] == "identifier":
                source = self.did_manager.read_did(
                    definition["source_did"]
                )

                if source is None:
                    return None

                start = definition["position"]
                end = start + definition["memory_size"]
                value = bytes(source)[start:end]

                if len(value) != definition["memory_size"]:
                    return None

                return value

            if definition["type"] == "memory_address":
                offset = (
                    definition["address"] - self.MEMORY_BASE_ADDRESS
                )
                end = offset + definition["memory_size"]

                if offset < 0 or end > len(self.memory):
                    return None

                return bytes(self.memory[offset:end])

            return None

        value = self.did_manager.read_did(did)

        if value is None:
            return None

        return bytes(value)

    def _roe_expire_events(self, now=None):
        """
        Dezactivează evenimentele ale căror ferestre au expirat.

        Se păstrează configurările, astfel încât Report să le poată
        afișa și un nou Start să le poată reactiva.
        """

        if now is None:
            now = time.monotonic()

        with self._roe_lock:
            expired_event_ids = []

            for event_id, event in self._roe_events.items():
                if not event["active"]:
                    continue

                deadline = self._roe_event_deadlines.get(event_id)

                if deadline is not None and now >= deadline:
                    expired_event_ids.append(event_id)

            for event_id in expired_event_ids:
                self._roe_events[event_id]["active"] = False
                self._roe_event_deadlines.pop(event_id, None)
                self._roe_timer_deadlines.pop(event_id, None)

            return len(expired_event_ids)
    def _roe_execute_service_record(self, event):
        """
        Execută serviciul configurat și pune răspunsul în coada FIFO.

        Răspunsurile negative nu sunt trimise ca notificări.
        Dacă coada este plină, se elimină cea mai veche notificare.
        """

        service_record = event["service_record"]

        try:
            response = self.process_request(service_record)
        except Exception:
            return

        if response is None:
            return

        response = bytes(response)

        if not response or response[0] == 0x7F:
            return

        notification = {
            "event_id": event["id"],
            "event_type": event["type"],
            "request": service_record,
            "response": response,
            "timestamp": time.time(),
        }

        try:
            self._roe_notification_queue.put_nowait(notification)

        except queue.Full:
            try:
                self._roe_notification_queue.get_nowait()
            except queue.Empty:
                pass

            with self._roe_lock:
                self._roe_dropped_notifications += 1

            try:
                self._roe_notification_queue.put_nowait(notification)
            except queue.Full:
                with self._roe_lock:
                    self._roe_dropped_notifications += 1

    def _roe_check_dtc_events(self):
        current_snapshot = self._get_dtc_snapshot()

        with self._roe_lock:
            previous_snapshot = self._roe_last_dtc_snapshot
            self._roe_last_dtc_snapshot = current_snapshot

            active_events = [
                dict(event)
                for event in self._roe_events.values()
                if event["active"] and event["type"] == "dtc"
            ]

        for event in active_events:
            status_mask = event["parameter"][0]

            changed_codes = set(current_snapshot) | set(previous_snapshot)
            triggered = False

            for code in changed_codes:
                old_status = previous_snapshot.get(code)
                new_status = current_snapshot.get(code)

                if old_status == new_status:
                    continue

                if new_status is not None and new_status & status_mask:
                    triggered = True
                    break

            if triggered:
                self._roe_execute_service_record(event)

    def _roe_check_did_events(self):
        with self._roe_lock:
            active_events = [
                dict(event)
                for event in self._roe_events.values()
                if event["active"] and event["type"] == "did"
            ]

        for event in active_events:
            event_id = event["id"]
            did = int.from_bytes(event["parameter"], "big")
            current_value = self._read_monitorable_did(did)

            if current_value is None:
                continue

            with self._roe_lock:
                previous_value = self._roe_last_did_values.get(event_id)
                self._roe_last_did_values[event_id] = current_value

            if previous_value is not None and current_value != previous_value:
                self._roe_execute_service_record(event)

    def _roe_check_timer_events(self):
        now = time.monotonic()
        due_events = []

        with self._roe_lock:
            for event_id, event in self._roe_events.items():
                if not event["active"] or event["type"] != "timer":
                    continue

                deadline = self._roe_timer_deadlines.get(event_id)

                if deadline is None or now < deadline:
                    continue

                timer_type = event["parameter"][0]
                interval = self.ROE_TIMER_INTERVALS[timer_type]

                # Evităm acumularea excesivă de declanșări.
                self._roe_timer_deadlines[event_id] = now + interval
                due_events.append(dict(event))

        for event in due_events:
            self._roe_execute_service_record(event)
    def check_response_on_event_conditions(self):
        """
        Verifică evenimentele configurate.

        Este apelată periodic de adaptorul CAN.
        Evaluările simultane sunt serializate.
        """

        with self._roe_check_lock:
            now = time.monotonic()

            # Expirarea este verificată înainte de declanșarea
            # oricărui eveniment.
            self._roe_expire_events(now)

            self._roe_check_dtc_events()
            self._roe_check_did_events()
            self._roe_check_timer_events()

    def get_pending_response_on_event(self):
        """
        Returnează următoarea notificare asincronă sau None.

        Verifică întâi condițiile ROE, apoi extrage notificarea.
        """

        self.check_response_on_event_conditions()

        try:
            return self._roe_notification_queue.get_nowait()
        except queue.Empty:
            return None

    def get_response_on_event_queue_size(self):
        return self._roe_notification_queue.qsize()

    def _clear_response_on_event_queue_unlocked(self):
        """Golește coada ROE fără a modifica blocarea externă."""

        while True:
            try:
                self._roe_notification_queue.get_nowait()
            except queue.Empty:
                break

    def clear_response_on_event_queue(self):
        """Golește explicit coada de notificări ROE."""

        with self._roe_check_lock:
            self._clear_response_on_event_queue_unlocked()

    def get_response_on_event_dropped_count(self):
        """Returnează numărul notificărilor ROE eliminate."""

        with self._roe_lock:
            return self._roe_dropped_notifications

    # --------------------------------------------------
    # PUBLIC DTC API
    # --------------------------------------------------

    def check_fault_conditions(self):
        self.fault_monitor.evaluate()

    def start_operation_cycle(self):
        return self.fault_monitor.start_operation_cycle()

    def end_operation_cycle(self):
        return self.fault_monitor.end_operation_cycle()

    def set_fault_injection(self, name, enabled):
        self.fault_monitor.set_injection(name, enabled)

    def get_fault_freeze_frame(self, code):
        return self.fault_monitor.get_freeze_frame(code)

    def add_dtc(self, code, status=0x2F):
        return self.dtc_manager.add_dtc(code, status)

    def remove_dtc(self, code):
        return self.dtc_manager.remove_dtc(code)

    # --------------------------------------------------
    # ECU STATUS
    # --------------------------------------------------

    def get_status(self):
        """
        Returnează o copie a parametrilor principali ECU.

        Nu verifică și nu declanșează evenimente ROE.
        """

        with self._roe_lock:
            roe_events = {
                event_id: {
                    "type": event["type"],
                    "parameter": bytes(event["parameter"]),
                    "event_window_time": event["event_window_time"],
                    "service_record": bytes(event["service_record"]),
                    "active": event["active"],
                    "deadline": self._roe_event_deadlines.get(event_id),
                }
                for event_id, event in self._roe_events.items()
            }

            roe_dropped_notifications = (
                self._roe_dropped_notifications
            )

        return {
            "session": self.state.session,
            "security_unlocked": self.state.security_unlocked,
            "ignition_on": self.state.ignition_on,
            "engine_running": self.state.engine_running,
            "voltage": self.state.voltage,
            "coolant_temperature": self.state.coolant_temperature,
            "engine_rpm": self.state.engine_rpm,
            "vehicle_speed": self.state.vehicle_speed,
            "dtc_count": self.dtc_manager.get_dtc_count(),
            "dtc_setting_enabled": (
                self.dtc_manager.is_dtc_setting_enabled()
            ),
            "reset_count": self.state.reset_count,
            "communication_control_type": self.communication_control_type,
            "communication_type": self.communication_type,
            "rx_enabled": self.rx_enabled,
            "tx_enabled": self.tx_enabled,
            "routines": {
                routine_id: {
                    "name": routine["name"],
                    "status": routine["status"],
                    "result": routine["result"],
                }
                for routine_id, routine in self.routines.items()
            },
            "outputs": {
                did: {
                    "name": output["name"],
                    "value": output["value"],
                    "control_parameter": output["control_parameter"],
                }
                for did, output in self.outputs.items()
            },
            "dynamic_dids": {
                did: dict(definition)
                for did, definition in self.dynamic_dids.items()
            },
            "roe": {
                "configured_events": roe_events,
                "notification_queue_size": (
                    self._roe_notification_queue.qsize()
                ),
                "dropped_notifications": roe_dropped_notifications,
            },
        }


class ROEServiceRecordError(ValueError):
    """Eroare de validare Service Record cu NRC UDS asociat."""

    def __init__(self, nrc):
        self.nrc = nrc
        super().__init__(f"Service Record invalid (NRC 0x{nrc:02X}).")
