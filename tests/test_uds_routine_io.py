import pytest

from ecu.ecu_simulator import ECUSimulator


# ============================================================
# ROUTINE CONTROL - SID 0x31
# ============================================================

def routine_request(subfunction, routine_id=0x0201):
    return bytes([
        0x31,
        subfunction,
        (routine_id >> 8) & 0xFF,
        routine_id & 0xFF,
    ])


def test_routine_start_success():
    ecu = ECUSimulator()

    response = ecu.process_request(routine_request(0x01))

    assert response == bytes([0x71, 0x01, 0x02, 0x01, 0x01])
    assert ecu.routines[0x0201]["status"] == "running"


def test_routine_start_already_running():
    ecu = ECUSimulator()
    ecu.process_request(routine_request(0x01))

    response = ecu.process_request(routine_request(0x01))

    assert response == bytes([0x7F, 0x31, 0x24])


def test_routine_stop_success():
    ecu = ECUSimulator()
    ecu.process_request(routine_request(0x01))

    response = ecu.process_request(routine_request(0x02))

    assert response == bytes([0x71, 0x02, 0x02, 0x01, 0x02])
    assert ecu.routines[0x0201]["status"] == "stopped"


def test_routine_stop_when_not_running():
    ecu = ECUSimulator()

    response = ecu.process_request(routine_request(0x02))

    assert response == bytes([0x7F, 0x31, 0x24])


def test_routine_request_results():
    ecu = ECUSimulator()
    ecu.process_request(routine_request(0x01))

    response = ecu.process_request(routine_request(0x03))

    assert response == bytes([0x71, 0x03, 0x02, 0x01, 0x01])


def test_routine_results_before_start():
    ecu = ECUSimulator()

    response = ecu.process_request(routine_request(0x03))

    assert response == bytes([0x7F, 0x31, 0x24])


def test_routine_unknown_identifier():
    ecu = ECUSimulator()

    response = ecu.process_request(routine_request(0x01, 0x9999))

    assert response == bytes([0x7F, 0x31, 0x31])


def test_routine_invalid_subfunction():
    ecu = ECUSimulator()

    response = ecu.process_request(routine_request(0x04))

    assert response == bytes([0x7F, 0x31, 0x12])


def test_routine_short_request():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([0x31, 0x01, 0x02]))

    assert response == bytes([0x7F, 0x31, 0x13])


def test_routine_suppress_positive_response():
    ecu = ECUSimulator()

    response = ecu.process_request(routine_request(0x81))

    assert response is None
    assert ecu.routines[0x0201]["status"] == "running"


@pytest.mark.parametrize("routine_id", [0x0201, 0x0202, 0x0203])
def test_all_supported_routines_can_start(routine_id):
    ecu = ECUSimulator()

    response = ecu.process_request(routine_request(0x01, routine_id))

    assert response is not None
    assert response[0] == 0x71
    assert ecu.routines[routine_id]["status"] == "running"


# ============================================================
# INPUT / OUTPUT CONTROL - SID 0x2F
# ============================================================

OUTPUT_DIDS = [0xF200, 0xF201, 0xF202]


def io_request(did, control_parameter, option=b""):
    return (
        bytes([
            0x2F,
            (did >> 8) & 0xFF,
            did & 0xFF,
            control_parameter,
        ])
        + option
    )


@pytest.mark.parametrize("did", OUTPUT_DIDS)
def test_output_short_term_adjustment_on(did):
    ecu = ECUSimulator()

    response = ecu.process_request(io_request(did, 0x03, b"\x01"))

    assert response == bytes([0x6F, did >> 8, did & 0xFF, 0x03, 0x01])
    assert ecu.outputs[did]["value"] == 0x01
    assert ecu.outputs[did]["control_parameter"] == 0x03


@pytest.mark.parametrize("did", OUTPUT_DIDS)
def test_output_short_term_adjustment_off(did):
    ecu = ECUSimulator()

    response = ecu.process_request(io_request(did, 0x03, b"\x00"))

    assert response[-1] == 0x00
    assert ecu.outputs[did]["value"] == 0x00


def test_output_return_control_to_ecu():
    ecu = ECUSimulator()
    ecu.outputs[0xF200]["value"] = 0x01

    response = ecu.process_request(io_request(0xF200, 0x00))

    assert response == bytes([0x6F, 0xF2, 0x00, 0x00, 0x00])
    assert ecu.outputs[0xF200]["value"] == 0x00


def test_output_reset_to_default():
    ecu = ECUSimulator()
    ecu.outputs[0xF200]["value"] = 0x01

    response = ecu.process_request(io_request(0xF200, 0x01))

    assert response[-1] == ecu.outputs[0xF200]["default"]
    assert ecu.outputs[0xF200]["control_parameter"] == 0x01


def test_output_freeze_current_state():
    ecu = ECUSimulator()
    ecu.outputs[0xF200]["value"] = 0x01

    response = ecu.process_request(io_request(0xF200, 0x02))

    assert response[-1] == 0x01
    assert ecu.outputs[0xF200]["value"] == 0x01
    assert ecu.outputs[0xF200]["control_parameter"] == 0x02


def test_output_unknown_did():
    ecu = ECUSimulator()

    response = ecu.process_request(io_request(0x9999, 0x03, b"\x01"))

    assert response == bytes([0x7F, 0x2F, 0x31])


def test_output_invalid_control_parameter():
    ecu = ECUSimulator()

    response = ecu.process_request(io_request(0xF200, 0x04))

    assert response == bytes([0x7F, 0x2F, 0x12])


def test_output_short_request():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([0x2F, 0xF2, 0x00]))

    assert response == bytes([0x7F, 0x2F, 0x13])


@pytest.mark.parametrize("control_parameter", [0x00, 0x01, 0x02])
def test_output_rejects_unexpected_option_record(control_parameter):
    ecu = ECUSimulator()

    response = ecu.process_request(
        io_request(0xF200, control_parameter, b"\x01")
    )

    assert response == bytes([0x7F, 0x2F, 0x13])


@pytest.mark.parametrize("option", [b"", b"\x00\x01"])
def test_output_short_term_adjustment_requires_one_byte(option):
    ecu = ECUSimulator()

    response = ecu.process_request(io_request(0xF200, 0x03, option))

    assert response == bytes([0x7F, 0x2F, 0x13])


def test_output_rejects_unsupported_value():
    ecu = ECUSimulator()

    response = ecu.process_request(io_request(0xF200, 0x03, b"\x02"))

    assert response == bytes([0x7F, 0x2F, 0x31])
