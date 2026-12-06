from ecu.ecu_simulator import ECUSimulator


def test_clear_dtc_returns_success_before_active_fault_is_detected_again():
    ecu = ECUSimulator()

    ecu.set_fault_injection("rpm_sensor", True)
    assert 0x0335 in ecu.dtc_manager.dtcs

    session_response = ecu.process_request(bytes([0x10, 0x03]))
    assert session_response == bytes([0x50, 0x03, 0x00, 0x32, 0x01, 0xF4])

    clear_response = ecu.process_request(
        bytes([0x14, 0xFF, 0xFF, 0xFF])
    )

    assert clear_response == bytes([0x54])
    assert 0x0335 not in ecu.dtc_manager.dtcs

    # The next diagnostic request runs the fault monitor again.
    read_response = ecu.process_request(
        bytes([0x19, 0x02, 0xFF])
    )

    assert read_response[0:3] == bytes([0x59, 0x02, 0xFF])
    assert 0x0335 in ecu.dtc_manager.dtcs
    assert bytes([0x00, 0x03, 0x35]) in read_response
