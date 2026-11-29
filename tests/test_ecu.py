
import queue

from ecu.ecu_simulator import ECUSimulator


def unlock_security(ecu):
    """Execută secvența demonstrativă Security Access."""
    seed_response = ecu.process_request(bytes([0x27, 0x01]))

    assert seed_response is not None
    assert seed_response[:2] == bytes([0x67, 0x01])

    seed = seed_response[2:]
    key = ecu.security.calculate_key(seed)

    key_response = ecu.process_request(
        bytes([0x27, 0x02]) + key
    )

    assert key_response == bytes([0x67, 0x02])
    assert ecu.security.is_unlocked


def make_write_memory_request(address, data):
    """Construiește o cerere 0x3D cu adresa și dimensiunea pe 4 bytes."""
    data = bytes(data)

    return (
        bytes([0x3D, 0x44])
        + address.to_bytes(4, "big")
        + len(data).to_bytes(4, "big")
        + data
    )


def test_diagnostic_session_control_suppress_positive_response():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([0x10, 0x83]))

    assert response is None
    assert ecu.state.session == 0x03


def test_diagnostic_session_control_normal_response():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([0x10, 0x03]))

    assert response == bytes([0x50, 0x03, 0x00, 0x32, 0x01, 0xF4])
    assert ecu.state.session == 0x03


def test_diagnostic_session_control_invalid_session():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([0x10, 0x04]))

    assert response == bytes([0x7F, 0x10, 0x12])


def test_ecu_reset_suppress_positive_response():
    ecu = ECUSimulator()

    ecu.process_request(bytes([0x10, 0x03]))
    unlock_security(ecu)

    response = ecu.process_request(bytes([0x11, 0x81]))

    assert response is None
    assert ecu.state.session == 0x01
    assert not ecu.security.is_unlocked
    assert ecu.rx_enabled
    assert ecu.tx_enabled


def test_ecu_reset_normal_response():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([0x11, 0x01]))

    assert response == bytes([0x51, 0x01])
    assert ecu.state.session == 0x01


def test_ecu_reset_clears_roe_state_and_queue():
    ecu = ECUSimulator()

    ecu._roe_events[1] = {
        "active": True,
        "event_type": "timer",
    }
    ecu._roe_next_event_id = 2
    ecu._roe_last_did_values[0xF190] = b"VIN"
    ecu._roe_timer_deadlines[1] = 123.0
    ecu._roe_event_deadlines[1] = 456.0
    ecu._roe_dropped_notifications = 5

    ecu._roe_notification_queue.put_nowait(b"\x62\xF1\x90")

    response = ecu.process_request(bytes([0x11, 0x01]))

    assert response == bytes([0x51, 0x01])
    assert ecu._roe_events == {}
    assert ecu._roe_next_event_id == 1
    assert ecu._roe_last_did_values == {}
    assert ecu._roe_timer_deadlines == {}
    assert ecu._roe_event_deadlines == {}
    assert ecu.get_response_on_event_queue_size() == 0
    assert ecu.get_response_on_event_dropped_count() == 0


def test_write_memory_requires_extended_session():
    ecu = ECUSimulator()

    address = ecu.MEMORY_BASE_ADDRESS
    request = make_write_memory_request(address, b"\xAA\xBB")

    response = ecu.process_request(request)

    assert response == bytes([0x7F, 0x3D, 0x7E])
    assert ecu.memory[:2] == bytes([0x00, 0x01])


def test_write_memory_requires_security_access():
    ecu = ECUSimulator()

    ecu.process_request(bytes([0x10, 0x03]))

    address = ecu.MEMORY_BASE_ADDRESS
    request = make_write_memory_request(address, b"\xAA\xBB")

    response = ecu.process_request(request)

    assert response == bytes([0x7F, 0x3D, 0x33])
    assert ecu.memory[:2] == bytes([0x00, 0x01])


def test_write_memory_success_after_session_and_security_access():
    ecu = ECUSimulator()

    ecu.process_request(bytes([0x10, 0x03]))
    unlock_security(ecu)

    address = ecu.MEMORY_BASE_ADDRESS
    data = b"\xAA\xBB\xCC"
    request = make_write_memory_request(address, data)

    response = ecu.process_request(request)

    assert response == (
        bytes([0x7D, 0x44])
        + address.to_bytes(4, "big")
        + len(data).to_bytes(4, "big")
    )
    assert ecu.memory[:3] == data


def test_write_memory_invalid_address():
    ecu = ECUSimulator()

    ecu.process_request(bytes([0x10, 0x03]))
    unlock_security(ecu)

    address = ecu.MEMORY_BASE_ADDRESS + ecu.MEMORY_SIZE
    request = make_write_memory_request(address, b"\xAA")

    response = ecu.process_request(request)

    assert response == bytes([0x7F, 0x3D, 0x31])


def test_write_memory_invalid_length():
    ecu = ECUSimulator()

    ecu.process_request(bytes([0x10, 0x03]))
    unlock_security(ecu)

    address = ecu.MEMORY_BASE_ADDRESS

    # Declarăm două bytes, dar transmitem numai unul.
    request = (
        bytes([0x3D, 0x44])
        + address.to_bytes(4, "big")
        + (2).to_bytes(4, "big")
        + b"\xAA"
    )

    response = ecu.process_request(request)

    assert response == bytes([0x7F, 0x3D, 0x13])



def test_security_access_lockout_cannot_be_bypassed_with_new_seed():
    ecu = ECUSimulator()
    invalid_key = bytes([0x00, 0x00, 0x00, 0x00])

    for attempt in range(3):
        seed_response = ecu.process_request(bytes([0x27, 0x01]))
        assert seed_response[:2] == bytes([0x67, 0x01])

        response = ecu.process_request(
            bytes([0x27, 0x02]) + invalid_key
        )
        assert response == bytes([0x7F, 0x27, 0x35])
        assert ecu.security.failed_attempts == attempt + 1

    assert ecu.security.is_locked is True

    # Nici un seed nou, nici o cheie nu pot ocoli blocarea.
    assert ecu.process_request(bytes([0x27, 0x01])) == bytes([
        0x7F, 0x27, 0x36
    ])
    assert ecu.process_request(
        bytes([0x27, 0x02]) + invalid_key
    ) == bytes([0x7F, 0x27, 0x36])

    # Resetarea ECU resetează și Security Access.
    reset_response = ecu.process_request(bytes([0x11, 0x01]))
    assert reset_response == bytes([0x51, 0x01])
    assert ecu.security.is_locked is False
    assert ecu.security.failed_attempts == 0

    seed_response = ecu.process_request(bytes([0x27, 0x01]))
    assert seed_response[:2] == bytes([0x67, 0x01])


def test_security_access_new_seed_does_not_reset_failed_attempts():
    ecu = ECUSimulator()
    invalid_key = bytes([0x00, 0x00, 0x00, 0x00])

    ecu.process_request(bytes([0x27, 0x01]))
    ecu.process_request(bytes([0x27, 0x02]) + invalid_key)
    assert ecu.security.failed_attempts == 1

    seed_response = ecu.process_request(bytes([0x27, 0x01]))
    assert seed_response[:2] == bytes([0x67, 0x01])
    assert ecu.security.failed_attempts == 1
