
class UdsServices:
    """Servicii UDS conform ISO 14229, pentru diagnosticare."""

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
    RESPONSE_ON_EVENT = 0x86

    # Dynamically Define Data Identifier subfunctions
    DEFINE_BY_IDENTIFIER = 0x01
    DEFINE_BY_MEMORY_ADDRESS = 0x02
    CLEAR_DYNAMICALLY_DEFINED_DATA_IDENTIFIER = 0x03

    @staticmethod
    def _validate_byte(value, name="Valoare"):
        if not isinstance(value, int) or not 0 <= value <= 0xFF:
            raise ValueError(f"{name} trebuie să fie între 0 și 255.")

    @staticmethod
    def _validate_did(did):
        if not isinstance(did, int) or not 0 <= did <= 0xFFFF:
            raise ValueError("DID trebuie să fie între 0x0000 și 0xFFFF.")

    @classmethod
    def diagnostic_session_control(cls, session_type=0x01):
        cls._validate_byte(session_type, "Session type")
        return bytes([cls.DIAGNOSTIC_SESSION_CONTROL, session_type])

    @classmethod
    def ecu_reset(cls, reset_type=0x01):
        cls._validate_byte(reset_type, "Reset type")
        return bytes([cls.ECU_RESET, reset_type])

    @classmethod
    def read_data_by_identifier(cls, did):
        cls._validate_did(did)
        return bytes([
            cls.READ_DATA_BY_IDENTIFIER,
            (did >> 8) & 0xFF,
            did & 0xFF
        ])

    @classmethod
    def read_memory_by_address(
        cls,
        address,
        address_length,
        memory_size,
        memory_size_length
    ):
        """Construiește o cerere UDS Read Memory By Address (0x23)."""

        if (
            not isinstance(address_length, int)
            or not 1 <= address_length <= 4
        ):
            raise ValueError(
                "Address length trebuie să fie între 1 și 4."
            )

        if (
            not isinstance(memory_size_length, int)
            or not 1 <= memory_size_length <= 4
        ):
            raise ValueError(
                "Memory size length trebuie să fie între 1 și 4."
            )

        if (
            not isinstance(address, int)
            or not 0 <= address < (1 << (address_length * 8))
        ):
            raise ValueError("Adresa de memorie nu este validă.")

        if (
            not isinstance(memory_size, int)
            or not 1 <= memory_size < (1 << (memory_size_length * 8))
        ):
            raise ValueError("Memory size nu este validă.")

        address_and_length_format = (
            ((address_length - 1) << 4)
            | (memory_size_length - 1)
        )

        return (
            bytes([
                cls.READ_MEMORY_BY_ADDRESS,
                address_and_length_format
            ])
            + address.to_bytes(address_length, byteorder="big")
            + memory_size.to_bytes(memory_size_length, byteorder="big")
        )

    @classmethod
    def write_memory_by_address(
        cls,
        address,
        address_length,
        memory_size,
        memory_size_length,
        data
    ):
        """Construiește o cerere UDS Write Memory By Address (0x3D)."""

        if (
            not isinstance(address_length, int)
            or not 1 <= address_length <= 4
        ):
            raise ValueError(
                "Address length trebuie să fie între 1 și 4."
            )

        if (
            not isinstance(memory_size_length, int)
            or not 1 <= memory_size_length <= 4
        ):
            raise ValueError(
                "Memory size length trebuie să fie între 1 și 4."
            )

        if (
            not isinstance(address, int)
            or not 0 <= address < (1 << (address_length * 8))
        ):
            raise ValueError("Adresa de memorie nu este validă.")

        if (
            not isinstance(memory_size, int)
            or not 1 <= memory_size < (1 << (memory_size_length * 8))
        ):
            raise ValueError("Memory size nu este validă.")

        if not isinstance(data, (bytes, bytearray)):
            raise ValueError(
                "Datele trebuie să fie bytes sau bytearray."
            )

        data = bytes(data)

        if len(data) != memory_size:
            raise ValueError(
                "Lungimea datelor trebuie să corespundă cu memory_size."
            )

        address_and_length_format = (
            ((address_length - 1) << 4)
            | (memory_size_length - 1)
        )

        return (
            bytes([
                cls.WRITE_MEMORY_BY_ADDRESS,
                address_and_length_format
            ])
            + address.to_bytes(address_length, byteorder="big")
            + memory_size.to_bytes(memory_size_length, byteorder="big")
            + data
        )

    @classmethod
    def write_data_by_identifier(cls, did, data):
        cls._validate_did(did)
        data = bytes(data)

        if not data:
            raise ValueError("Datele pentru scriere nu pot fi goale.")

        return bytes([
            cls.WRITE_DATA_BY_IDENTIFIER,
            (did >> 8) & 0xFF,
            did & 0xFF
        ]) + data

    @classmethod
    def dynamically_define_data_identifier(
        cls,
        dynamic_did,
        source_did,
        position,
        memory_size
    ):
        """Construiește o cerere UDS 0x2C, subfuncția 0x01."""

        cls._validate_did(dynamic_did)
        cls._validate_did(source_did)
        cls._validate_byte(position, "Position")
        cls._validate_byte(memory_size, "Memory size")

        if memory_size == 0:
            raise ValueError(
                "Memory size trebuie să fie mai mare decât zero."
            )

        return bytes([
            cls.DYNAMICALLY_DEFINE_DATA_IDENTIFIER,
            cls.DEFINE_BY_IDENTIFIER,
            (dynamic_did >> 8) & 0xFF,
            dynamic_did & 0xFF,
            (source_did >> 8) & 0xFF,
            source_did & 0xFF,
            position,
            memory_size
        ])

    @classmethod
    def dynamically_define_data_identifier_by_memory_address(
        cls,
        dynamic_did,
        address,
        address_length,
        memory_size,
        memory_size_length
    ):
        """Construiește o cerere UDS 0x2C, subfuncția 0x02."""

        cls._validate_did(dynamic_did)

        if (
            not isinstance(address_length, int)
            or not 1 <= address_length <= 4
        ):
            raise ValueError(
                "Address length trebuie să fie între 1 și 4."
            )

        if (
            not isinstance(memory_size_length, int)
            or not 1 <= memory_size_length <= 4
        ):
            raise ValueError(
                "Memory size length trebuie să fie între 1 și 4."
            )

        if (
            not isinstance(address, int)
            or not 0 <= address < (1 << (address_length * 8))
        ):
            raise ValueError("Adresa de memorie nu este validă.")

        if (
            not isinstance(memory_size, int)
            or not 1 <= memory_size < (1 << (memory_size_length * 8))
        ):
            raise ValueError("Memory size nu este validă.")

        address_and_length_format = (
            ((address_length - 1) << 4)
            | (memory_size_length - 1)
        )

        return bytes([
            cls.DYNAMICALLY_DEFINE_DATA_IDENTIFIER,
            cls.DEFINE_BY_MEMORY_ADDRESS,
            (dynamic_did >> 8) & 0xFF,
            dynamic_did & 0xFF,
            address_and_length_format
        ]) + address.to_bytes(
            address_length, byteorder="big"
        ) + memory_size.to_bytes(
            memory_size_length, byteorder="big"
        )

    @classmethod
    def clear_dynamically_defined_data_identifier(cls, dynamic_did):
        """Construiește o cerere UDS 0x2C, subfuncția 0x03."""

        cls._validate_did(dynamic_did)

        return bytes([
            cls.DYNAMICALLY_DEFINE_DATA_IDENTIFIER,
            cls.CLEAR_DYNAMICALLY_DEFINED_DATA_IDENTIFIER,
            (dynamic_did >> 8) & 0xFF,
            dynamic_did & 0xFF
        ])

    @classmethod
    def input_output_control_by_identifier(
        cls,
        did,
        control_parameter,
        control_option_record=b""
    ):
        """Construiește o cerere UDS Input Output Control (0x2F)."""

        cls._validate_did(did)
        cls._validate_byte(control_parameter, "Control parameter")

        if control_parameter not in (0x00, 0x01, 0x02, 0x03):
            raise ValueError(
                "Control parameter trebuie să fie "
                "0x00, 0x01, 0x02 sau 0x03."
            )

        try:
            control_option_record = bytes(control_option_record)
        except (TypeError, ValueError):
            raise ValueError(
                "Control Option Record trebuie să conțină bytes valide."
            )

        return bytes([
            cls.INPUT_OUTPUT_CONTROL_BY_IDENTIFIER,
            (did >> 8) & 0xFF,
            did & 0xFF,
            control_parameter
        ]) + control_option_record

    @classmethod
    def tester_present(cls, suppress_response=False):
        subfunction = 0x80 if suppress_response else 0x00
        return bytes([cls.TESTER_PRESENT, subfunction])

    @classmethod
    def communication_control(
        cls,
        control_type=0x00,
        communication_type=0x01
    ):
        """Construiește o cerere UDS Communication Control (0x28)."""

        cls._validate_byte(control_type, "Control type")
        cls._validate_byte(communication_type, "Communication type")

        if control_type not in (0x00, 0x01, 0x02, 0x03):
            raise ValueError(
                "Control type trebuie să fie 0x00, 0x01, 0x02 sau 0x03."
            )

        if communication_type not in (0x01, 0x02, 0x03):
            raise ValueError(
                "Communication type trebuie să fie 0x01, 0x02 sau 0x03."
            )

        return bytes([
            cls.COMMUNICATION_CONTROL,
            control_type,
            communication_type
        ])

    @classmethod
    def clear_diagnostic_information(cls, group_of_dtc=0xFFFFFF):
        if (
            not isinstance(group_of_dtc, int)
            or not 0 <= group_of_dtc <= 0xFFFFFF
        ):
            raise ValueError(
                "Group of DTC trebuie să fie între 0 și 0xFFFFFF."
            )

        return bytes([
            cls.CLEAR_DIAGNOSTIC_INFORMATION,
            (group_of_dtc >> 16) & 0xFF,
            (group_of_dtc >> 8) & 0xFF,
            group_of_dtc & 0xFF
        ])

    @classmethod
    def read_dtc_information(cls, subfunction=0x02, *parameters):
        cls._validate_byte(subfunction, "Subfunction")

        for parameter in parameters:
            cls._validate_byte(parameter, "Parametru")

        return bytes([
            cls.READ_DTC_INFORMATION,
            subfunction
        ] + list(parameters))

    @classmethod
    def security_access_request_seed(cls, level=0x01):
        cls._validate_byte(level, "Security level")

        if level == 0 or level % 2 == 0:
            raise ValueError(
                "Seed request folosește un nivel impar, nenul."
            )

        return bytes([cls.SECURITY_ACCESS, level])

    @classmethod
    def security_access_send_key(cls, level, key):
        cls._validate_byte(level, "Security level")

        if level == 0 or level % 2 != 0:
            raise ValueError(
                "Key transmission folosește nivelul par asociat."
            )

        key = bytes(key)

        if not key:
            raise ValueError("Cheia de securitate nu poate fi goală.")

        return bytes([cls.SECURITY_ACCESS, level]) + key

    @classmethod
    def routine_control(cls, control_type, routine_id, data=b""):
        """Construiește o cerere UDS Routine Control (0x31)."""

        cls._validate_byte(control_type, "Control type")

        if control_type not in (0x01, 0x02, 0x03):
            raise ValueError(
                "Control type trebuie să fie 0x01, 0x02 sau 0x03."
            )

        if (
            not isinstance(routine_id, int)
            or not 0 <= routine_id <= 0xFFFF
        ):
            raise ValueError(
                "Routine ID trebuie să fie între 0x0000 și 0xFFFF."
            )

        try:
            data = bytes(data)
        except (TypeError, ValueError):
            raise ValueError("Datele rutinei trebuie să fie bytes valide.")

        return bytes([
            cls.ROUTINE_CONTROL,
            control_type,
            (routine_id >> 8) & 0xFF,
            routine_id & 0xFF
        ]) + data

    @classmethod
    def response_on_event(cls, subfunction, event_parameters=b""):
        """Construiește o cerere UDS Response On Event (0x86)."""

        cls._validate_byte(subfunction, "Subfunction")

        supported_subfunctions = (
            0x00,
            0x01,
            0x02,
            0x03,
            0x04,
            0x05,
            0x06,
        )

        control_type = subfunction & 0x7F

        if control_type not in supported_subfunctions:
            raise ValueError(
                "Subfunction Response On Event invalidă."
            )

        try:
            event_parameters = bytes(event_parameters)
        except (TypeError, ValueError):
            raise ValueError(
                "Event parameters trebuie să conțină bytes valide."
            )

        return (
            bytes([
                cls.RESPONSE_ON_EVENT,
                subfunction
            ])
            + event_parameters
        )
