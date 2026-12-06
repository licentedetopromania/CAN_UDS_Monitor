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

    assert response == bytes([0x71, 0x02, 0x02, 0x01, 0x01])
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
# ROUTINE CONTROL - TESTE PASS / FAIL
# ============================================================

def test_self_test_fails_with_low_voltage():
    ecu = ECUSimulator()
    ecu.state.set_voltage(10.5)

    response = ecu.process_request(routine_request(0x01, 0x0201))

    assert response == bytes([0x71, 0x01, 0x02, 0x01, 0x02])


def test_self_test_fails_with_high_coolant_temperature():
    ecu = ECUSimulator()
    ecu.state.set_coolant_temperature(121)

    response = ecu.process_request(routine_request(0x01, 0x0201))

    assert response[-1] == 0x02


def test_engine_test_fails_when_engine_stopped():
    ecu = ECUSimulator()
    ecu.state.set_engine_rpm(0)

    response = ecu.process_request(routine_request(0x01, 0x0202))

    assert response[-1] == 0x02


def test_engine_test_fails_with_rpm_sensor_fault():
    ecu = ECUSimulator()
    ecu.outputs[ecu.FUEL_PUMP_DID]["value"] = 0x01
    ecu.state.set_engine_rpm(1000)
    ecu.fault_monitor.set_injection("rpm_sensor", True)

    response = ecu.process_request(routine_request(0x01, 0x0202))

    assert response[-1] == 0x02


def test_engine_test_passes_with_healthy_running_engine():
    ecu = ECUSimulator()
    ecu.outputs[ecu.FUEL_PUMP_DID]["value"] = 0x01
    ecu.state.set_engine_rpm(1000)

    response = ecu.process_request(routine_request(0x01, 0x0202))

    assert response[-1] == 0x01


def test_communication_test_fails_when_tx_disabled():
    ecu = ECUSimulator()
    ecu.tx_enabled = False

    response = ecu.process_request(routine_request(0x01, 0x0203))

    assert response[-1] == 0x02


def test_communication_test_fails_when_rx_disabled():
    ecu = ECUSimulator()
    ecu.rx_enabled = False

    response = ecu.process_request(routine_request(0x01, 0x0203))

    assert response[-1] == 0x02


def test_communication_test_passes_when_both_directions_enabled():
    ecu = ECUSimulator()

    response = ecu.process_request(routine_request(0x01, 0x0203))

    assert response[-1] == 0x01


def test_routine_result_is_preserved_after_stop():
    ecu = ECUSimulator()
    ecu.outputs[ecu.FUEL_PUMP_DID]["value"] = 0x01
    ecu.state.set_engine_rpm(1000)

    ecu.process_request(routine_request(0x01, 0x0202))
    stop_response = ecu.process_request(routine_request(0x02, 0x0202))
    result_response = ecu.process_request(routine_request(0x03, 0x0202))

    assert stop_response[-1] == 0x01
    assert result_response[-1] == 0x01
    assert ecu.routines[0x0202]["status"] == "stopped"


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


def _unlock_security_for_io_control(ecu):
    """Activează sesiunea Extended și deblochează Security Access."""
    session_response = ecu.process_request(bytes([0x10, 0x03]))
    assert session_response[0] == 0x50

    seed_response = ecu.process_request(bytes([0x27, 0x01]))
    assert seed_response[:2] == bytes([0x67, 0x01])

    key = ecu.security.calculate_key(seed_response[2:])
    key_response = ecu.process_request(bytes([0x27, 0x02]) + key)
    assert key_response == bytes([0x67, 0x02])


@pytest.mark.parametrize("did", OUTPUT_DIDS)
def test_output_short_term_adjustment_on(did):
    ecu = ECUSimulator()
    _unlock_security_for_io_control(ecu)

    response = ecu.process_request(io_request(did, 0x03, b"\x01"))

    assert response == bytes([0x6F, did >> 8, did & 0xFF, 0x03, 0x01])
    assert ecu.outputs[did]["value"] == 0x01
    assert ecu.outputs[did]["control_parameter"] == 0x03


@pytest.mark.parametrize("did", OUTPUT_DIDS)
def test_output_short_term_adjustment_off(did):
    ecu = ECUSimulator()
    _unlock_security_for_io_control(ecu)

    response = ecu.process_request(io_request(did, 0x03, b"\x00"))

    assert response[-1] == 0x00
    assert ecu.outputs[did]["value"] == 0x00


def test_output_return_control_to_ecu():
    ecu = ECUSimulator()
    _unlock_security_for_io_control(ecu)
    ecu.outputs[0xF200]["value"] = 0x01

    response = ecu.process_request(io_request(0xF200, 0x00))

    assert response == bytes([0x6F, 0xF2, 0x00, 0x00, 0x00])
    assert ecu.outputs[0xF200]["value"] == 0x00


def test_output_reset_to_default():
    ecu = ECUSimulator()
    _unlock_security_for_io_control(ecu)
    ecu.outputs[0xF200]["value"] = 0x01

    response = ecu.process_request(io_request(0xF200, 0x01))

    assert response[-1] == ecu.outputs[0xF200]["default"]
    assert ecu.outputs[0xF200]["control_parameter"] == 0x01


def test_output_freeze_current_state():
    ecu = ECUSimulator()
    _unlock_security_for_io_control(ecu)
    ecu.outputs[0xF200]["value"] = 0x01

    response = ecu.process_request(io_request(0xF200, 0x02))

    assert response[-1] == 0x01
    assert ecu.outputs[0xF200]["value"] == 0x01
    assert ecu.outputs[0xF200]["control_parameter"] == 0x02


def test_output_unknown_did():
    ecu = ECUSimulator()
    _unlock_security_for_io_control(ecu)

    response = ecu.process_request(io_request(0x9999, 0x03, b"\x01"))

    assert response == bytes([0x7F, 0x2F, 0x31])


def test_output_invalid_control_parameter():
    ecu = ECUSimulator()
    _unlock_security_for_io_control(ecu)

    response = ecu.process_request(io_request(0xF200, 0x04))

    assert response == bytes([0x7F, 0x2F, 0x12])


def test_output_short_request():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([0x2F, 0xF2, 0x00]))

    assert response == bytes([0x7F, 0x2F, 0x13])


@pytest.mark.parametrize("control_parameter", [0x00, 0x01, 0x02])
def test_output_rejects_unexpected_option_record(control_parameter):
    ecu = ECUSimulator()
    _unlock_security_for_io_control(ecu)

    response = ecu.process_request(
        io_request(0xF200, control_parameter, b"\x01")
    )

    assert response == bytes([0x7F, 0x2F, 0x13])


@pytest.mark.parametrize("option", [b"", b"\x00\x01"])
def test_output_short_term_adjustment_requires_one_byte(option):
    ecu = ECUSimulator()
    _unlock_security_for_io_control(ecu)

    response = ecu.process_request(io_request(0xF200, 0x03, option))

    assert response == bytes([0x7F, 0x2F, 0x13])


def test_output_rejects_unsupported_value():
    ecu = ECUSimulator()
    _unlock_security_for_io_control(ecu)

    response = ecu.process_request(io_request(0xF200, 0x03, b"\x02"))

    assert response == bytes([0x7F, 0x2F, 0x31])


# ============================================================


# TESTE ACCES IO CONTROL - SESSION / SECURITY

def test_io_control_rejected_in_default_session():
    ecu = ECUSimulator()
    response = ecu.process_request(io_request(0xF200, 0x03, b"\x01"))
    assert response == bytes([0x7F, 0x2F, 0x7F])
    assert ecu.outputs[0xF200]["value"] == 0x00


def test_io_control_rejected_in_extended_without_security():
    ecu = ECUSimulator()
    ecu.process_request(bytes([0x10, 0x03]))
    response = ecu.process_request(io_request(0xF200, 0x03, b"\x01"))
    assert response == bytes([0x7F, 0x2F, 0x33])
    assert ecu.outputs[0xF200]["value"] == 0x00


def test_io_control_allowed_in_extended_with_security():
    ecu = ECUSimulator()
    _unlock_security_for_io_control(ecu)
    response = ecu.process_request(io_request(0xF200, 0x03, b"\x01"))
    assert response == bytes([0x6F, 0xF2, 0x00, 0x03, 0x01])
    assert ecu.outputs[0xF200]["value"] == 0x01


def test_io_control_rejected_in_default_even_if_security_unlocked():
    ecu = ECUSimulator()
    _unlock_security_for_io_control(ecu)
    ecu.process_request(bytes([0x10, 0x01]))
    response = ecu.process_request(io_request(0xF200, 0x03, b"\x01"))
    assert response == bytes([0x7F, 0x2F, 0x7F])
    assert ecu.outputs[0xF200]["value"] == 0x00


def test_io_return_control_rejected_without_security():
    ecu = ECUSimulator()
    ecu.outputs[0xF200]["value"] = 0x01
    ecu.process_request(bytes([0x10, 0x03]))
    response = ecu.process_request(io_request(0xF200, 0x00))
    assert response == bytes([0x7F, 0x2F, 0x33])
    assert ecu.outputs[0xF200]["value"] == 0x01



# ROUTINE CONTROL - TESTE FUNCTIONALE
# ============================================================

def test_ecu_self_test_passes_without_active_faults():
    ecu = ECUSimulator()

    response = ecu.process_request(routine_request(0x01, 0x0201))

    assert response == bytes([0x71, 0x01, 0x02, 0x01, 0x01])


def test_ecu_self_test_fails_with_low_voltage():
    ecu = ECUSimulator()
    ecu.state.set_voltage(10.5)

    response = ecu.process_request(routine_request(0x01, 0x0201))

    assert response == bytes([0x71, 0x01, 0x02, 0x01, 0x02])


def test_engine_system_test_fails_when_engine_is_stopped():
    ecu = ECUSimulator()

    response = ecu.process_request(routine_request(0x01, 0x0202))

    assert response == bytes([0x71, 0x01, 0x02, 0x02, 0x02])


def test_engine_system_test_passes_when_engine_is_running():
    ecu = ECUSimulator()
    ecu.outputs[ecu.FUEL_PUMP_DID]["value"] = 0x01
    ecu.state.set_engine_rpm(800)

    response = ecu.process_request(routine_request(0x01, 0x0202))

    assert response == bytes([0x71, 0x01, 0x02, 0x02, 0x01])


def test_engine_system_test_fails_with_rpm_sensor_fault():
    ecu = ECUSimulator()
    ecu.outputs[ecu.FUEL_PUMP_DID]["value"] = 0x01
    ecu.state.set_engine_rpm(800)
    ecu.set_fault_injection("rpm_sensor", True)

    response = ecu.process_request(routine_request(0x01, 0x0202))

    assert response == bytes([0x71, 0x01, 0x02, 0x02, 0x02])


def test_communication_test_passes_when_rx_and_tx_are_enabled():
    ecu = ECUSimulator()

    response = ecu.process_request(routine_request(0x01, 0x0203))

    assert response == bytes([0x71, 0x01, 0x02, 0x03, 0x01])


def test_communication_test_fails_when_transmission_is_disabled():
    ecu = ECUSimulator()
    ecu.process_request(bytes([0x28, 0x01, 0x01]))

    response = ecu.process_request(routine_request(0x01, 0x0203))

    assert response == bytes([0x71, 0x01, 0x02, 0x03, 0x02])


def test_stopping_routine_preserves_its_test_result():
    ecu = ECUSimulator()
    ecu.outputs[ecu.FUEL_PUMP_DID]["value"] = 0x01
    ecu.state.set_engine_rpm(800)

    ecu.process_request(routine_request(0x01, 0x0202))
    response = ecu.process_request(routine_request(0x02, 0x0202))

    assert response == bytes([0x71, 0x02, 0x02, 0x02, 0x01])
    assert ecu.routines[0x0202]["status"] == "stopped"
    assert ecu.routines[0x0202]["result"] == 0x01
