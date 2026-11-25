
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
