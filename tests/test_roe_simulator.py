import time

from ecu.ecu_simulator import ECUSimulator


def test_roe_did_change_generates_notification():
    ecu = ECUSimulator()

    # Configurăm monitorizarea RPM (DID F40C).
    response = ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x00,
        0x22, 0xF4, 0x0C
    ]))

    assert response == bytes([0xC6, 0x03, 0xF4, 0x0C])

    # Pornim evenimentul.
    response = ecu.process_request(bytes([0x86, 0x05]))
    assert response == bytes([0xC6, 0x05])

    # Modificăm RPM.
    ecu.state.set_engine_rpm(3000)

    notification = ecu.get_pending_response_on_event()

    assert notification is not None
    assert notification["event_type"] == "did"
    assert notification["request"] == bytes([0x22, 0xF4, 0x0C])
    assert notification["response"][0:3] == bytes([
        0x62, 0xF4, 0x0C
    ])

    rpm_raw = int.from_bytes(notification["response"][3:5], "big")
    assert rpm_raw / 4 == 3000


def test_roe_dtc_change_generates_notification():
    ecu = ECUSimulator()

    # Monitorizăm DTC-urile cu bitul 0x20 activ.
    response = ecu.process_request(bytes([
        0x86, 0x01,
        0x20,
        0x00,
        0x19, 0x02, 0xFF
    ]))

    assert response == bytes([0xC6, 0x01, 0x20])

    response = ecu.process_request(bytes([0x86, 0x05]))
    assert response == bytes([0xC6, 0x05])

    # Adăugăm un DTC care corespunde măștii.
    ecu.add_dtc(0x123456, status=0x2F)

    notification = ecu.get_pending_response_on_event()

    assert notification is not None
    assert notification["event_type"] == "dtc"
    assert notification["request"] == bytes([0x19, 0x02, 0xFF])

    assert notification["response"] == bytes([
        0x59, 0x02, 0xFF,
        0x12, 0x34, 0x56, 0x2F
    ])


def test_roe_timer_generates_notification():
    ecu = ECUSimulator()

    # Timer de 25 ms, cu citire VIN la fiecare declanșare.
    response = ecu.process_request(bytes([
        0x86, 0x02,
        0x03,
        0x00,
        0x22, 0xF1, 0x90
    ]))

    assert response == bytes([0xC6, 0x02, 0x03])

    response = ecu.process_request(bytes([0x86, 0x05]))
    assert response == bytes([0xC6, 0x05])

    deadline = time.monotonic() + 1.0
    notification = None

    while time.monotonic() < deadline:
        notification = ecu.get_pending_response_on_event()

        if notification is not None:
            break

        time.sleep(0.005)

    assert notification is not None
    assert notification["event_type"] == "timer"
    assert notification["request"] == bytes([0x22, 0xF1, 0x90])
    assert notification["response"][0:3] == bytes([
        0x62, 0xF1, 0x90
    ])
    assert b"WVWZZZ1JZXW000001" in notification["response"]


def test_roe_stop_prevents_future_timer_notifications():
    ecu = ECUSimulator()

    ecu.process_request(bytes([
        0x86, 0x02,
        0x03,
        0x00,
        0x22, 0xF1, 0x90
    ]))

    response = ecu.process_request(bytes([0x86, 0x05]))
    assert response == bytes([0xC6, 0x05])

    response = ecu.process_request(bytes([0x86, 0x00]))
    assert response == bytes([0xC6, 0x00])

    time.sleep(0.08)

    notification = ecu.get_pending_response_on_event()

    assert notification is None


def test_roe_clear_removes_configured_events():
    ecu = ECUSimulator()

    ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x00,
        0x22, 0xF4, 0x0C
    ]))

    assert len(ecu._roe_events) == 1

    response = ecu.process_request(bytes([0x86, 0x06]))

    assert response == bytes([0xC6, 0x06])
    assert len(ecu._roe_events) == 0

    report = ecu.process_request(bytes([0x86, 0x04]))

    assert report == bytes([0xC6, 0x04, 0x00])
