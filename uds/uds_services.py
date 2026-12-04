
class UdsServices:
    """Constructori și validări pentru serviciile UDS implementate."""

    DIAGNOSTIC_SESSION_CONTROL = 0x10
    ECU_RESET = 0x11
    CLEAR_DIAGNOSTIC_INFORMATION = 0x14
    READ_DTC_INFORMATION = 0x19
    READ_DATA_BY_IDENTIFIER = 0x22
    READ_MEMORY_BY_ADDRESS = 0x23
    SECURITY_ACCESS = 0x27
    COMMUNICATION_CONTROL = 0x28
    DYNAMICALLY_DEFINE_DATA_IDENTIFIER = 0x2C
    WRITE_DATA_BY_IDENTIFIER = 0x2E
    INPUT_OUTPUT_CONTROL_BY_IDENTIFIER = 0x2F
    ROUTINE_CONTROL = 0x31
    WRITE_MEMORY_BY_ADDRESS = 0x3D
    TESTER_PRESENT = 0x3E
    CONTROL_DTC_SETTING = 0x85
    RESPONSE_ON_EVENT = 0x86

    DEFINE_BY_IDENTIFIER = 0x01
    DEFINE_BY_MEMORY_ADDRESS = 0x02
    CLEAR_DYNAMICALLY_DEFINED_DATA_IDENTIFIER = 0x03

    DYNAMIC_DID_MIN = 0xF300
    DYNAMIC_DID_MAX = 0xF3FF

    ROE_EVENT_WINDOW_TIMES = frozenset(range(0x0A))
    ROE_TIMER_TYPES = frozenset((0x01, 0x02, 0x03))
    ROE_ALLOWED_SERVICE_RECORDS = frozenset((0x19, 0x22, 0x23))

    @staticmethod
    def _validate_byte(value, name="Valoare"):
        if type(value) is not int or not 0 <= value <= 0xFF:
            raise ValueError(f"{name} trebuie să fie între 0 și 255.")

    @staticmethod
    def _validate_did(did):
        if type(did) is not int or not 0 <= did <= 0xFFFF:
            raise ValueError("DID trebuie să fie între 0x0000 și 0xFFFF.")

    @staticmethod
    def _validate_bool(value, name):
        if not isinstance(value, bool):
            raise ValueError(f"{name} trebuie să fie True sau False.")

    @staticmethod
    def _to_bytes(data, name="Datele"):
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError(f"{name} trebuie să fie bytes, bytearray sau memoryview.")
        return bytes(data)

    @classmethod
    def _validate_memory_format(
        cls, address, address_length, memory_size, memory_size_length
    ):
        if type(address_length) is not int or not 1 <= address_length <= 4:
            raise ValueError("Address length trebuie să fie între 1 și 4.")

        if (
            type(memory_size_length) is not int
            or not 1 <= memory_size_length <= 4
        ):
            raise ValueError("Memory size length trebuie să fie între 1 și 4.")

        if (
            type(address) is not int
            or not 0 <= address < (1 << (address_length * 8))
        ):
            raise ValueError("Adresa de memorie nu este validă.")

        if (
            type(memory_size) is not int
            or not 1 <= memory_size < (1 << (memory_size_length * 8))
        ):
            raise ValueError("Memory size nu este validă.")

        address_limit = 1 << (address_length * 8)
        if address + memory_size > address_limit:
            raise ValueError(
                "Intervalul de memorie depășește limita adresei."
            )

        return (
            ((address_length - 1) << 4)
            | (memory_size_length - 1)
        )

    @classmethod
    def diagnostic_session_control(
        cls, session_type=0x01, suppress_response=False
    ):
        cls._validate_byte(session_type, "Session type")
        cls._validate_bool(suppress_response, "suppress_response")

        session = session_type & 0x7F

        if session not in (0x01, 0x02, 0x03):
            raise ValueError("Sesiunea trebuie să fie 0x01, 0x02 sau 0x03.")

        subfunction = session | (0x80 if suppress_response else 0)

        return bytes([cls.DIAGNOSTIC_SESSION_CONTROL, subfunction])

    @classmethod
    def ecu_reset(cls, reset_type=0x01, suppress_response=False):
        cls._validate_byte(reset_type, "Reset type")
        cls._validate_bool(suppress_response, "suppress_response")

        reset = reset_type & 0x7F

        if reset not in (0x01, 0x02, 0x03):
            raise ValueError("Reset type trebuie să fie 0x01, 0x02 sau 0x03.")

        subfunction = reset | (0x80 if suppress_response else 0)

        return bytes([cls.ECU_RESET, subfunction])

    @classmethod
    def read_data_by_identifier(cls, did):
        cls._validate_did(did)

        return bytes([
            cls.READ_DATA_BY_IDENTIFIER,
            (did >> 8) & 0xFF,
            did & 0xFF,
        ])

    @classmethod
    def write_data_by_identifier(cls, did, data):
        cls._validate_did(did)
        data = cls._to_bytes(data)

        if not data:
            raise ValueError("Datele pentru scriere nu pot fi goale.")

        return bytes([
            cls.WRITE_DATA_BY_IDENTIFIER,
            (did >> 8) & 0xFF,
            did & 0xFF,
        ]) + data

    @classmethod
    def read_memory_by_address(
        cls, address, address_length, memory_size, memory_size_length
    ):
        format_byte = cls._validate_memory_format(
            address, address_length, memory_size, memory_size_length
        )

        return (
            bytes([cls.READ_MEMORY_BY_ADDRESS, format_byte])
            + address.to_bytes(address_length, "big")
            + memory_size.to_bytes(memory_size_length, "big")
        )

    @classmethod
    def write_memory_by_address(
        cls,
        address,
        address_length,
        memory_size,
        memory_size_length,
        data,
    ):
        format_byte = cls._validate_memory_format(
            address, address_length, memory_size, memory_size_length
        )

        data = cls._to_bytes(data)

        if len(data) != memory_size:
            raise ValueError(
                "Lungimea datelor trebuie să corespundă cu memory_size."
            )

        return (
            bytes([cls.WRITE_MEMORY_BY_ADDRESS, format_byte])
            + address.to_bytes(address_length, "big")
            + memory_size.to_bytes(memory_size_length, "big")
            + data
        )

    @classmethod
    def read_dtc_information(cls, subfunction=0x02, *parameters):
        cls._validate_byte(subfunction, "Subfunction")

        if (subfunction & 0x7F) != 0x02:
            raise ValueError(
                "Simulatorul acceptă numai subfuncția Read DTC 0x02."
            )

        if len(parameters) != 1:
            raise ValueError(
                "Read DTC Information necesită un status mask."
            )

        cls._validate_byte(parameters[0], "Status mask")

        return bytes([
            cls.READ_DTC_INFORMATION,
            subfunction,
            parameters[0],
        ])

    @classmethod
    def read_dtc_snapshot_by_dtc(cls, dtc, record_number=0x01):
        """Construiește cererea UDS 0x19/0x04 pentru un DTC și Snapshot record."""
        if type(dtc) is not int or not 0 <= dtc <= 0xFFFFFF:
            raise ValueError("DTC trebuie să fie între 0x000000 și 0xFFFFFF.")

        cls._validate_byte(record_number, "Snapshot record number")

        return bytes([
            cls.READ_DTC_INFORMATION,
            0x04,
            (dtc >> 16) & 0xFF,
            (dtc >> 8) & 0xFF,
            dtc & 0xFF,
            record_number,
        ])

    @classmethod
    def security_access_request_seed(cls, level=0x01):
        cls._validate_byte(level, "Security level")

        if level != 0x01:
            raise ValueError(
                "Simulatorul acceptă momentan seed request la nivelul 0x01."
            )

        return bytes([cls.SECURITY_ACCESS, level])

    @classmethod
    def security_access_send_key(cls, level, key):
        cls._validate_byte(level, "Security level")
        key = cls._to_bytes(key, "Cheia de securitate")

        if level != 0x02:
            raise ValueError(
                "Simulatorul acceptă momentan transmiterea cheii la nivelul 0x02."
            )

        if len(key) != 4:
            raise ValueError("Cheia de securitate trebuie să aibă 4 octeți.")

        return bytes([cls.SECURITY_ACCESS, level]) + key

    @classmethod
    def communication_control(
        cls,
        control_type=0x00,
        communication_type=0x01,
        suppress_response=False,
    ):
        cls._validate_byte(control_type, "Control type")
        cls._validate_byte(communication_type, "Communication type")
        cls._validate_bool(suppress_response, "suppress_response")

        if control_type not in (0x00, 0x01, 0x02, 0x03):
            raise ValueError("Control type trebuie să fie 0x00–0x03.")

        if communication_type not in (0x01, 0x02, 0x03):
            raise ValueError("Communication type trebuie să fie 0x01–0x03.")

        subfunction = control_type | (0x80 if suppress_response else 0)

        return bytes([
            cls.COMMUNICATION_CONTROL,
            subfunction,
            communication_type,
        ])

    @classmethod
    def dynamically_define_data_identifier(
        cls, dynamic_did, source_did, position, memory_size
    ):
        cls._validate_did(dynamic_did)
        cls._validate_did(source_did)
        cls._validate_byte(position, "Position")
        cls._validate_byte(memory_size, "Memory size")

        if not cls.DYNAMIC_DID_MIN <= dynamic_did <= cls.DYNAMIC_DID_MAX:
            raise ValueError("Dynamic DID trebuie să fie între 0xF300 și 0xF3FF.")

        if position == 0 or memory_size == 0:
            raise ValueError("Position și memory size trebuie să fie nenule.")

        return bytes([
            cls.DYNAMICALLY_DEFINE_DATA_IDENTIFIER,
            cls.DEFINE_BY_IDENTIFIER,
            dynamic_did >> 8,
            dynamic_did & 0xFF,
            source_did >> 8,
            source_did & 0xFF,
            position,
            memory_size,
        ])

    @classmethod
    def dynamically_define_data_identifier_by_memory_address(
        cls,
        dynamic_did,
        address,
        address_length,
        memory_size,
        memory_size_length,
    ):
        cls._validate_did(dynamic_did)

        if not cls.DYNAMIC_DID_MIN <= dynamic_did <= cls.DYNAMIC_DID_MAX:
            raise ValueError("Dynamic DID trebuie să fie între 0xF300 și 0xF3FF.")

        format_byte = cls._validate_memory_format(
            address, address_length, memory_size, memory_size_length
        )

        return (
            bytes([
                cls.DYNAMICALLY_DEFINE_DATA_IDENTIFIER,
                cls.DEFINE_BY_MEMORY_ADDRESS,
                dynamic_did >> 8,
                dynamic_did & 0xFF,
                format_byte,
            ])
            + address.to_bytes(address_length, "big")
            + memory_size.to_bytes(memory_size_length, "big")
        )

    @classmethod
    def clear_dynamically_defined_data_identifier(cls, dynamic_did):
        cls._validate_did(dynamic_did)

        if not cls.DYNAMIC_DID_MIN <= dynamic_did <= cls.DYNAMIC_DID_MAX:
            raise ValueError("Dynamic DID trebuie să fie între 0xF300 și 0xF3FF.")

        return bytes([
            cls.DYNAMICALLY_DEFINE_DATA_IDENTIFIER,
            cls.CLEAR_DYNAMICALLY_DEFINED_DATA_IDENTIFIER,
            dynamic_did >> 8,
            dynamic_did & 0xFF,
        ])

    @classmethod
    def input_output_control_by_identifier(
        cls, did, control_parameter, control_option_record=b""
    ):
        cls._validate_did(did)
        cls._validate_byte(control_parameter, "Control parameter")
        control_option_record = cls._to_bytes(
            control_option_record, "Control Option Record"
        )

        if control_parameter not in (0x00, 0x01, 0x02, 0x03):
            raise ValueError("Control parameter trebuie să fie 0x00–0x03.")

        if control_parameter in (0x00, 0x01, 0x02):
            if control_option_record:
                raise ValueError(
                    "Acest control parameter nu acceptă Control Option Record."
                )

        elif control_parameter == 0x03:
            if len(control_option_record) != 1:
                raise ValueError(
                    "Short Term Adjustment necesită exact un octet."
                )

            if control_option_record[0] not in (0x00, 0x01):
                raise ValueError(
                    "Simulatorul acceptă pentru ieșiri numai valoarea 0x00 sau 0x01."
                )

        return bytes([
            cls.INPUT_OUTPUT_CONTROL_BY_IDENTIFIER,
            did >> 8,
            did & 0xFF,
            control_parameter,
        ]) + control_option_record

    @classmethod
    def routine_control(
        cls, control_type, routine_id, data=b"", suppress_response=False
    ):
        cls._validate_byte(control_type, "Control type")
        cls._validate_bool(suppress_response, "suppress_response")

        if control_type not in (0x01, 0x02, 0x03):
            raise ValueError("Control type trebuie să fie 0x01, 0x02 sau 0x03.")

        if type(routine_id) is not int or not 0 <= routine_id <= 0xFFFF:
            raise ValueError("Routine ID trebuie să fie între 0x0000 și 0xFFFF.")

        data = cls._to_bytes(data, "Datele rutinei")

        subfunction = control_type | (0x80 if suppress_response else 0)

        return bytes([
            cls.ROUTINE_CONTROL,
            subfunction,
            routine_id >> 8,
            routine_id & 0xFF,
        ]) + data

    @classmethod
    def write_memory_by_address_request(
        cls, address, address_length, memory_size, memory_size_length, data
    ):
        """Alias explicit pentru constructorul serviciului 0x3D."""
        return cls.write_memory_by_address(
            address,
            address_length,
            memory_size,
            memory_size_length,
            data,
        )

    @classmethod
    def tester_present(cls, suppress_response=False):
        cls._validate_bool(suppress_response, "suppress_response")

        subfunction = 0x80 if suppress_response else 0x00

        return bytes([cls.TESTER_PRESENT, subfunction])

    @classmethod
    def clear_diagnostic_information(cls, group_of_dtc=0xFFFFFF):
        if (
            type(group_of_dtc) is not int
            or not 0 <= group_of_dtc <= 0xFFFFFF
        ):
            raise ValueError("Group of DTC trebuie să fie între 0 și 0xFFFFFF.")

        return bytes([
            cls.CLEAR_DIAGNOSTIC_INFORMATION,
            (group_of_dtc >> 16) & 0xFF,
            (group_of_dtc >> 8) & 0xFF,
            group_of_dtc & 0xFF,
        ])

    @classmethod
    def control_dtc_setting(cls, setting_type=0x01, suppress_response=False):
        cls._validate_byte(setting_type, "Setting type")
        cls._validate_bool(suppress_response, "suppress_response")

        if setting_type not in (0x01, 0x02):
            raise ValueError("Setting type trebuie să fie 0x01 sau 0x02.")

        subfunction = setting_type | (0x80 if suppress_response else 0)

        return bytes([cls.CONTROL_DTC_SETTING, subfunction])

    @classmethod
    def response_on_event(cls, subfunction, event_parameters=b""):
        cls._validate_byte(subfunction, "Subfunction")
        event_parameters = cls._to_bytes(
            event_parameters, "Event parameters"
        )

        control_type = subfunction & 0x7F

        if control_type not in range(0x07):
            raise ValueError("Subfunction Response On Event invalidă.")

        if control_type in (0x00, 0x04, 0x05, 0x06):
            if event_parameters:
                raise ValueError(
                    "Această subfuncție Response On Event nu acceptă parametri."
                )

        elif control_type in (0x01, 0x02):
            if len(event_parameters) < 3:
                raise ValueError(
                    "Configurarea ROE necesită parametru, eventWindowTime și Service Record."
                )

            event_parameter = event_parameters[0]
            event_window = event_parameters[1]
            service_record = event_parameters[2:]

            if event_window not in cls.ROE_EVENT_WINDOW_TIMES:
                raise ValueError("eventWindowTime ROE invalid.")

            if control_type == 0x01 and event_parameter == 0:
                raise ValueError("DTC status mask nu poate fi zero.")

            if control_type == 0x02 and event_parameter not in cls.ROE_TIMER_TYPES:
                raise ValueError("Timer type ROE invalid.")

            cls._validate_roe_service_record(service_record)

        elif control_type == 0x03:
            if len(event_parameters) < 4:
                raise ValueError(
                    "Configurarea ROE DID necesită DID, eventWindowTime și Service Record."
                )

            event_window = event_parameters[2]
            service_record = event_parameters[3:]

            if event_window not in cls.ROE_EVENT_WINDOW_TIMES:
                raise ValueError("eventWindowTime ROE invalid.")

            cls._validate_roe_service_record(service_record)

        return (
            bytes([cls.RESPONSE_ON_EVENT, subfunction])
            + event_parameters
        )

    @classmethod
    def _validate_roe_service_record(cls, service_record):
        if not service_record:
            raise ValueError("ROE Service Record nu poate fi gol.")

        service_id = service_record[0]

        if service_id not in cls.ROE_ALLOWED_SERVICE_RECORDS:
            raise ValueError("Serviciu neacceptat în ROE Service Record.")

        if service_id == 0x19:
            if len(service_record) != 3:
                raise ValueError("ROE Read DTC necesită exact 3 octeți.")

            if (service_record[1] & 0x7F) != 0x02:
                raise ValueError("ROE Read DTC acceptă numai subfuncția 0x02.")

        elif service_id == 0x22:
            if len(service_record) < 3:
                raise ValueError("ROE Read DID necesită cel puțin un DID.")

            if (len(service_record) - 1) % 2:
                raise ValueError("ROE Read DID are o structură DID invalidă.")

        elif service_id == 0x23:
            if len(service_record) < 2:
                raise ValueError("ROE Read Memory incomplet.")

            alfid = service_record[1]
            address_length = (alfid >> 4) & 0x0F
            memory_size_length = alfid & 0x0F

            if not 1 <= address_length <= 4:
                raise ValueError("ROE Read Memory: address length invalid.")

            if not 1 <= memory_size_length <= 4:
                raise ValueError("ROE Read Memory: memory size length invalid.")

            expected_length = 2 + address_length + memory_size_length

            if len(service_record) != expected_length:
                raise ValueError("ROE Read Memory: lungime invalidă.")

            size_start = 2 + address_length
            memory_size = int.from_bytes(
                service_record[size_start:], "big"
            )

            if memory_size == 0:
                raise ValueError("ROE Read Memory: memory size nu poate fi zero.")
