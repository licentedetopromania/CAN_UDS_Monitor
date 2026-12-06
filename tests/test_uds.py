
import pytest
from unittest.mock import Mock

from uds.uds_services import UdsServices
from uds.uds_responses import UdsResponses
from uds.uds_manager import UDSManager
from ecu.ecu_simulator import ECUSimulator

def create_manager():
    can_manager = Mock()
    can_manager.connected = True

    uds = UDSManager(can_manager)

    uds.transport.send = Mock()
    uds.transport.receive = Mock(
        return_value=bytes([0x50, 0x01])
    )

    return uds, can_manager


def test_manager_diagnostic_session():
    uds, _ = create_manager()

    result = uds.diagnostic_session_control(0x01)

    uds.transport.send.assert_called_once_with(
        bytes([0x10, 0x01])
    )

    assert result["positive"] is True
    assert result["service_id"] == 0x10


def test_manager_read_did():
    uds, _ = create_manager()

    uds.read_data_by_identifier(0xF190)

    uds.transport.send.assert_called_once_with(
        bytes([0x22, 0xF1, 0x90])
    )


def test_manager_negative_response():
    uds, _ = create_manager()

    uds.transport.receive.return_value = bytes([
        0x7F, 0x22, 0x31
    ])

    result = uds.read_data_by_identifier(0xF190)

    assert result["positive"] is False
    assert result["nrc"] == 0x31


def test_manager_without_can_connection():
    uds, can_manager = create_manager()
    can_manager.connected = False

    with pytest.raises(RuntimeError):
        uds.diagnostic_session_control()

    uds.transport.send.assert_not_called()

def test_diagnostic_session_control():
    assert UdsServices.diagnostic_session_control(0x03) == bytes([0x10, 0x03])


def test_ecu_reset():
    assert UdsServices.ecu_reset(0x01) == bytes([0x11, 0x01])


def test_read_data_by_identifier():
    assert UdsServices.read_data_by_identifier(0xF190) == bytes([0x22, 0xF1, 0x90])


def test_write_data_by_identifier():
    result = UdsServices.write_data_by_identifier(
        0xF190,
        bytes([0x12, 0x34])
    )

    assert result == bytes([0x2E, 0xF1, 0x90, 0x12, 0x34])


def test_tester_present():
    assert UdsServices.tester_present() == bytes([0x3E, 0x00])


def test_clear_diagnostic_information():
    assert UdsServices.clear_diagnostic_information() == bytes([
        0x14, 0xFF, 0xFF, 0xFF
    ])


def test_security_access_seed():
    assert UdsServices.security_access_request_seed(0x01) == bytes([0x27, 0x01])


def test_invalid_did():
    with pytest.raises(ValueError):
        UdsServices.read_data_by_identifier(0x10000)


def test_empty_write_data():
    with pytest.raises(ValueError):
        UdsServices.write_data_by_identifier(0xF190, b"")

def test_positive_response():
    result = UdsResponses.parse_response(bytes([0x50, 0x03]))

    assert result["type"] == "positive"
    assert result["positive"] is True
    assert result["service_id"] == 0x10


def test_negative_response():
    result = UdsResponses.parse_response(bytes([0x7F, 0x22, 0x31]))

    assert result["type"] == "negative"
    assert result["positive"] is False
    assert result["service_id"] == 0x22
    assert result["nrc"] == 0x31


def test_response_pending():
    result = UdsResponses.parse_response(bytes([0x7F, 0x22, 0x78]))

    assert result["pending"] is True
    assert result["nrc"] == 0x78


def test_unknown_nrc():
    assert UdsResponses.get_nrc_description(0xFE) == (
        "Unknown Negative Response Code"
    )


def test_empty_uds_response():
    with pytest.raises(ValueError):
        UdsResponses.parse_response(b"")


def test_incomplete_negative_response():
    with pytest.raises(ValueError):
        UdsResponses.parse_response(bytes([0x7F, 0x22]))


def test_engine_start_blocked_when_fuel_pump_off():
    ecu = ECUSimulator()

    assert ecu.outputs[ecu.FUEL_PUMP_DID]["value"] == 0x00

    with pytest.raises(ValueError, match="Fuel Pump este OFF"):
        ecu.state.set_engine_rpm(1000)

    assert ecu.state.engine_rpm == 0
    assert ecu.state.engine_running is False


def test_engine_start_allowed_when_fuel_pump_on():
    ecu = ECUSimulator()
    ecu.outputs[ecu.FUEL_PUMP_DID]["value"] = 0x01

    ecu.state.set_engine_rpm(1000)

    assert ecu.state.engine_rpm == 1000
    assert ecu.state.engine_running is True


def test_ecu_simulator_initialization():
    ecu = ECUSimulator()

    assert ecu.state.session == 0x01
    assert ecu.state.security_unlocked is False
    assert ecu.dtc_manager.get_dtc_count() == 0


def test_ecu_diagnostic_session_control():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([0x10, 0x03]))

    assert response == bytes([0x50, 0x03, 0x00, 0x32, 0x01, 0xF4])
    assert ecu.state.session == 0x03


def test_ecu_read_vin():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([0x22, 0xF1, 0x90]))

    assert response[0] == 0x62
    assert response[1:3] == bytes([0xF1, 0x90])
    assert response[3:] == b"WVWZZZ1JZXW000001"


def test_ecu_read_engine_rpm():
    ecu = ECUSimulator()
    ecu.outputs[ecu.FUEL_PUMP_DID]["value"] = 0x01
    ecu.state.set_engine_rpm(2000)

    response = ecu.process_request(bytes([0x22, 0xF4, 0x0C]))

    assert response == bytes([0x62, 0xF4, 0x0C, 0x1F, 0x40])


def test_ecu_security_access():
    ecu = ECUSimulator()

    seed_response = ecu.process_request(bytes([0x27, 0x01]))

    assert seed_response[0:2] == bytes([0x67, 0x01])

    seed = seed_response[2:]
    key = ecu.security.calculate_key(seed)

    key_response = ecu.process_request(bytes([0x27, 0x02]) + key)

    assert key_response == bytes([0x67, 0x02])
    assert ecu.state.security_unlocked is True


def test_ecu_security_access_invalid_key():
    ecu = ECUSimulator()

    ecu.process_request(bytes([0x27, 0x01]))

    response = ecu.process_request(
        bytes([0x27, 0x02, 0x00, 0x00, 0x00, 0x00])
    )

    assert response[0:3] == bytes([0x7F, 0x27, 0x35])


def test_ecu_dtc_read_and_clear():
    ecu = ECUSimulator()

    ecu.add_dtc(0x123456, 0x2F)

    response = ecu.process_request(bytes([0x19, 0x02, 0xFF]))

    assert response == bytes([
        0x59, 0x02, 0xFF,
        0x12, 0x34, 0x56, 0x2F
    ])

    ecu.process_request(bytes([0x10, 0x03]))
    clear_response = ecu.process_request(
        bytes([0x14, 0xFF, 0xFF, 0xFF])
    )

    assert clear_response == bytes([0x54])
    assert ecu.dtc_manager.get_dtc_count() == 0


def test_ecu_unknown_service():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([0x99]))

    assert response == bytes([0x7F, 0x99, 0x11])

# --------------------------------------------------
# WRITE DATA BY IDENTIFIER - SERVICE 0x2E
# --------------------------------------------------

def unlock_ecu_for_write(ecu):
    """Activeaza sesiunea Extended si Security Access."""

    session_response = ecu.process_request(bytes([0x10, 0x03]))
    assert session_response[0] == 0x50

    seed_response = ecu.process_request(bytes([0x27, 0x01]))
    assert seed_response[:2] == bytes([0x67, 0x01])

    seed = seed_response[2:]
    key = ecu.security.calculate_key(seed)

    key_response = ecu.process_request(bytes([0x27, 0x02]) + key)
    assert key_response == bytes([0x67, 0x02])


def test_uds_write_data_by_identifier_success():
    ecu = ECUSimulator()
    unlock_ecu_for_write(ecu)
    ecu.outputs[ecu.FUEL_PUMP_DID]["value"] = 0x01

    # 2500 RPM = 10000 / 4 = 0x2710
    response = ecu.process_request(
        bytes([0x2E, 0xF4, 0x0C, 0x27, 0x10])
    )

    assert response == bytes([0x6E, 0xF4, 0x0C])
    assert ecu.state.engine_rpm == 2500

    read_response = ecu.process_request(
        bytes([0x22, 0xF4, 0x0C])
    )

    assert read_response == bytes([
        0x62, 0xF4, 0x0C, 0x27, 0x10
    ])


def test_uds_write_coolant_temperature():
    ecu = ECUSimulator()
    unlock_ecu_for_write(ecu)

    # 95 grade Celsius = 95 + 40 = 135 = 0x87
    response = ecu.process_request(
        bytes([0x2E, 0xF4, 0x05, 0x87])
    )

    assert response == bytes([0x6E, 0xF4, 0x05])
    assert ecu.state.coolant_temperature == 95


def test_uds_write_vehicle_speed():
    ecu = ECUSimulator()
    unlock_ecu_for_write(ecu)

    response = ecu.process_request(
        bytes([0x2E, 0xF4, 0x0D, 0x58])
    )

    assert response == bytes([0x6E, 0xF4, 0x0D])
    assert ecu.state.vehicle_speed == 88


def test_uds_write_voltage():
    ecu = ECUSimulator()
    unlock_ecu_for_write(ecu)

    # 13.8 V = 13800 mV = 0x35E8
    response = ecu.process_request(
        bytes([0x2E, 0xF4, 0x0F, 0x35, 0xE8])
    )

    assert response == bytes([0x6E, 0xF4, 0x0F])
    assert ecu.state.voltage == 13.8


def test_uds_write_rejected_without_security_access():
    ecu = ECUSimulator()
    ecu.process_request(bytes([0x10, 0x03]))

    response = ecu.process_request(
        bytes([0x2E, 0xF4, 0x0C, 0x27, 0x10])
    )

    assert response == bytes([0x7F, 0x2E, 0x33])


def test_uds_write_rejected_in_default_session():
    ecu = ECUSimulator()
    unlock_ecu_for_write(ecu)

    # Revenim in sesiunea Default, pastrand Security Access deblocat.
    ecu.process_request(bytes([0x10, 0x01]))

    response = ecu.process_request(
        bytes([0x2E, 0xF4, 0x0C, 0x27, 0x10])
    )

    assert response == bytes([0x7F, 0x2E, 0x7F])


def test_uds_write_vin_rejected():
    ecu = ECUSimulator()
    unlock_ecu_for_write(ecu)

    response = ecu.process_request(
        bytes([0x2E, 0xF1, 0x90]) + b"ABCDEFGHIJKLMNOPQ"
    )

    assert response == bytes([0x7F, 0x2E, 0x31])


def test_uds_write_unknown_did_rejected():
    ecu = ECUSimulator()
    unlock_ecu_for_write(ecu)

    response = ecu.process_request(
        bytes([0x2E, 0xF9, 0x99, 0x12])
    )

    assert response == bytes([0x7F, 0x2E, 0x31])


def test_uds_write_invalid_data_length_rejected():
    ecu = ECUSimulator()
    unlock_ecu_for_write(ecu)

    # DID F40C necesita exact 2 bytes.
    response = ecu.process_request(
        bytes([0x2E, 0xF4, 0x0C, 0x12])
    )

    assert response == bytes([0x7F, 0x2E, 0x13])


def test_uds_write_invalid_voltage_rejected():
    ecu = ECUSimulator()
    unlock_ecu_for_write(ecu)

    # 21 V depaseste limita de 20 V.
    response = ecu.process_request(
        bytes([0x2E, 0xF4, 0x0F, 0x52, 0x08])
    )

    assert response == bytes([0x7F, 0x2E, 0x31])

def test_manager_write_data_by_identifier():
    uds, _ = create_manager()

    uds.transport.receive.return_value = bytes([
        0x6E, 0xF4, 0x0C
    ])

    result = uds.write_data_by_identifier(
        0xF40C,
        bytes([0x27, 0x10])
    )

    uds.transport.send.assert_called_once_with(
        bytes([0x2E, 0xF4, 0x0C, 0x27, 0x10])
    )

    uds.transport.receive.assert_called_once_with(
        expected_service_id=0x2E
    )

    assert result["positive"] is True
    assert result["service_id"] == 0x2E


def test_manager_write_data_by_identifier_empty_data():
    uds, _ = create_manager()

    with pytest.raises(ValueError):
        uds.write_data_by_identifier(0xF40C, b"")

    uds.transport.send.assert_not_called()


@pytest.mark.parametrize("response", [
    bytes([0x50, 0x03]),
    bytearray([0x50, 0x03]),
    memoryview(bytes([0x50, 0x03])),
])
def test_parse_response_accepts_binary_types(response):
    result = UdsResponses.parse_response(response)
    assert result["positive"] is True
    assert result["service_id"] == 0x10


@pytest.mark.parametrize("response", [123, [0x50, 0x03], "P\\x03"])
def test_parse_response_rejects_invalid_types(response):
    with pytest.raises(TypeError):
        UdsResponses.parse_response(response)


@pytest.mark.parametrize("payload", [
    bytes([0x10, 0x01]),
    bytearray([0x10, 0x01]),
    memoryview(bytes([0x10, 0x01])),
])
def test_manager_send_request_accepts_binary_types(payload):
    uds, _ = create_manager()
    uds.send_request(payload)
    uds.transport.send.assert_called_once_with(bytes(payload))


@pytest.mark.parametrize("payload", [123, [0x10, 0x01], "test"])
def test_manager_send_request_rejects_invalid_types(payload):
    uds, _ = create_manager()

    with pytest.raises(TypeError):
        uds.send_request(payload)

    uds.transport.send.assert_not_called()

def test_read_dtc_snapshot_by_dtc():
    assert UdsServices.read_dtc_snapshot_by_dtc(
        0x123456, 0x01
    ) == bytes([0x19, 0x04, 0x12, 0x34, 0x56, 0x01])


@pytest.mark.parametrize("dtc", [-1, 0x1000000, True, "123456", None])
def test_read_dtc_snapshot_rejects_invalid_dtc(dtc):
    with pytest.raises(ValueError):
        UdsServices.read_dtc_snapshot_by_dtc(dtc)


@pytest.mark.parametrize("record_number", [-1, 256, True, "1", None])
def test_read_dtc_snapshot_rejects_invalid_record_number(record_number):
    with pytest.raises(ValueError):
        UdsServices.read_dtc_snapshot_by_dtc(
            0x123456, record_number
        )
