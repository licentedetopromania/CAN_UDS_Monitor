from ecu.ecu_simulator import ECUSimulator


def make_snapshot_request(code, record=0x01):
    return bytes([
        0x19, 0x04,
        (code >> 16) & 0xFF,
        (code >> 8) & 0xFF,
        code & 0xFF,
        record,
    ])


def test_read_freeze_frame_returns_uds_1904_response():
    ecu = ECUSimulator()
    ecu.state.set_voltage(10.5)
    ecu.state.set_coolant_temperature(125)
    ecu.outputs[ecu.FUEL_PUMP_DID]["value"] = 0x01
    ecu.state.set_engine_rpm(2000)
    ecu.state.set_vehicle_speed(80)

    # Trigger automatic detection through the UDS processing path.
    ecu.process_request(bytes([0x19, 0x02, 0xFF]))

    response = ecu.process_request(make_snapshot_request(0x000562))

    assert response[:2] == bytes([0x59, 0x04])
    assert int.from_bytes(response[2:5], "big") == 0x000562
    assert response[6] == 0x01
    assert response[7] == 4

    records = response[8:]
    assert len(records) == 4 * 2 + 2 + 1 + 2 + 1

    assert records[0:2] == bytes.fromhex("F40F")
    assert int.from_bytes(records[2:4], "big") == 10500

    assert records[4:6] == bytes.fromhex("F405")
    assert records[6] == 165

    assert records[7:9] == bytes.fromhex("F40C")
    assert int.from_bytes(records[9:11], "big") == 8000

    assert records[11:13] == bytes.fromhex("F40D")
    assert records[13] == 80


def test_read_freeze_frame_unknown_dtc_returns_nrc():
    ecu = ECUSimulator()
    response = ecu.process_request(make_snapshot_request(0x123456))
    assert response == bytes([0x7F, 0x19, 0x31])


def test_read_freeze_frame_unsupported_record_returns_nrc():
    ecu = ECUSimulator()
    ecu.state.set_voltage(10.0)
    ecu.process_request(bytes([0x19, 0x02, 0xFF]))

    response = ecu.process_request(
        make_snapshot_request(0x000562, record=0x02)
    )
    assert response == bytes([0x7F, 0x19, 0x31])


def test_read_freeze_frame_invalid_length_returns_nrc():
    ecu = ECUSimulator()
    response = ecu.process_request(bytes([0x19, 0x04, 0x00]))
    assert response == bytes([0x7F, 0x19, 0x13])


def test_read_dtc_by_status_mask_remains_supported():
    ecu = ECUSimulator()
    ecu.state.set_voltage(10.0)

    response = ecu.process_request(bytes([0x19, 0x02, 0xFF]))

    assert response[:3] == bytes([0x59, 0x02, 0xFF])
    assert bytes.fromhex("000562") in response


def test_fault_detection_runs_without_gui_refresh():
    ecu = ECUSimulator()
    ecu.state.set_coolant_temperature(125)

    response = ecu.process_request(bytes([0x19, 0x02, 0xFF]))

    assert bytes.fromhex("000217") in response
