
import time

import pytest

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
    ecu.outputs[ecu.FUEL_PUMP_DID]["value"] = 0x01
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


# --------------------------------------------------
# EVENT WINDOW TIME TESTS
# --------------------------------------------------

@pytest.mark.parametrize(
    "event_window_time",
    range(0x00, 0x0A)
)
def test_roe_accepts_supported_event_window_values(event_window_time):
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        event_window_time,
        0x22, 0xF4, 0x0C
    ]))

    assert response == bytes([
        0xC6, 0x03, 0xF4, 0x0C
    ])

    event = next(iter(ecu._roe_events.values()))

    assert event["event_window_time"] == event_window_time


def test_roe_rejects_unsupported_event_window_value():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x0A,
        0x22, 0xF4, 0x0C
    ]))

    assert response == bytes([0x7F, 0x86, 0x13])
    assert len(ecu._roe_events) == 0


def test_roe_event_window_starts_only_after_start(monkeypatch):
    ecu = ECUSimulator()

    # Folosim o durată scurtă pentru test.
    monkeypatch.setitem(
        ECUSimulator.ROE_EVENT_WINDOW_DURATIONS,
        0x01,
        0.15
    )

    response = ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x01,
        0x22, 0xF4, 0x0C
    ]))

    assert response == bytes([0xC6, 0x03, 0xF4, 0x0C])

    event_id = next(iter(ecu._roe_events))

    # Așteptăm înainte de Start.
    time.sleep(0.20)

    # Evenimentul nu trebuie să expire înainte de Start.
    assert ecu._roe_events[event_id]["active"] is False

    response = ecu.process_request(bytes([0x86, 0x05]))

    assert response == bytes([0xC6, 0x05])
    assert ecu._roe_events[event_id]["active"] is True

    deadline = ecu._roe_event_deadlines[event_id]

    assert deadline is not None
    assert deadline > time.monotonic()


def test_roe_event_window_expiration_deactivates_event(monkeypatch):
    ecu = ECUSimulator()

    monkeypatch.setitem(
        ECUSimulator.ROE_EVENT_WINDOW_DURATIONS,
        0x01,
        0.05
    )

    ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x01,
        0x22, 0xF4, 0x0C
    ]))

    event_id = next(iter(ecu._roe_events))

    response = ecu.process_request(bytes([0x86, 0x05]))
    assert response == bytes([0xC6, 0x05])

    assert ecu._roe_events[event_id]["active"] is True

    time.sleep(0.08)

    ecu.check_response_on_event_conditions()

    assert ecu._roe_events[event_id]["active"] is False
    assert event_id not in ecu._roe_event_deadlines
    assert event_id not in ecu._roe_timer_deadlines

    # Configurația rămâne disponibilă pentru Report.
    assert event_id in ecu._roe_events

    report = ecu.process_request(bytes([0x86, 0x04]))

    assert report[0:3] == bytes([0xC6, 0x04, 0x01])


def test_roe_zero_event_window_never_expires():
    ecu = ECUSimulator()

    ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x00,
        0x22, 0xF4, 0x0C
    ]))

    event_id = next(iter(ecu._roe_events))

    response = ecu.process_request(bytes([0x86, 0x05]))
    assert response == bytes([0xC6, 0x05])

    assert ecu._roe_event_deadlines[event_id] is None

    # Simulăm trecerea timpului fără a aștepta în timp real.
    ecu._roe_expire_events(
        now=time.monotonic() + 100000000
    )

    assert ecu._roe_events[event_id]["active"] is True


def test_roe_start_restarts_event_window(monkeypatch):
    ecu = ECUSimulator()

    monkeypatch.setitem(
        ECUSimulator.ROE_EVENT_WINDOW_DURATIONS,
        0x01,
        10.0
    )

    clock = [100.0]
    monkeypatch.setattr("ecu.ecu_simulator.time.monotonic", lambda: clock[0])

    ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x01,
        0x22, 0xF4, 0x0C
    ]))

    event_id = next(iter(ecu._roe_events))

    response = ecu.process_request(bytes([0x86, 0x05]))
    assert response == bytes([0xC6, 0x05])

    first_deadline = ecu._roe_event_deadlines[event_id]

    # Stop dezactivează evenimentele, dar păstrează configurarea.
    response = ecu.process_request(bytes([0x86, 0x00]))
    assert response == bytes([0xC6, 0x00])

    assert ecu._roe_events[event_id]["active"] is False
    clock[0] += 1.0

    response = ecu.process_request(bytes([0x86, 0x05]))
    assert response == bytes([0xC6, 0x05])

    second_deadline = ecu._roe_event_deadlines[event_id]

    assert ecu._roe_events[event_id]["active"] is True
    assert second_deadline is not None
    assert second_deadline > first_deadline


def test_roe_stop_preserves_already_queued_notifications():
    ecu = ECUSimulator()

    ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x00,
        0x22, 0xF4, 0x0C
    ]))

    ecu.process_request(bytes([0x86, 0x05]))

    ecu.outputs[ecu.FUEL_PUMP_DID]["value"] = 0x01
    ecu.state.set_engine_rpm(3000)

    # Generăm notificarea fără să o extragem din coadă.
    ecu.check_response_on_event_conditions()

    assert ecu.get_response_on_event_queue_size() == 1

    # Stop dezactivează evenimentele, dar păstrează notificările.
    response = ecu.process_request(bytes([0x86, 0x00]))

    assert response == bytes([0xC6, 0x00])

    assert ecu.get_response_on_event_queue_size() == 1

    # Notificarea trebuie să fie încă disponibilă.
    queued_notification = ecu.get_pending_response_on_event()

    assert queued_notification is not None
    assert queued_notification["event_type"] == "did"
    assert queued_notification["request"] == bytes([
        0x22, 0xF4, 0x0C
    ])

    assert ecu.get_response_on_event_queue_size() == 0


# --------------------------------------------------
# ROE SERVICE RECORD WHITELIST TESTS
# --------------------------------------------------

@pytest.mark.parametrize(
    "service_record",
    [
        bytes([0x10, 0x01]),       # Diagnostic Session Control
        bytes([0x11, 0x01]),       # ECU Reset
        bytes([0x14, 0xFF, 0xFF, 0xFF]),  # Clear DTC
        bytes([0x27, 0x01]),       # Security Access
        bytes([0x2E, 0xF1, 0x90]), # Write Data By Identifier
        bytes([0x31, 0x01, 0x00, 0x01]),  # Routine Control
        bytes([0x3E, 0x00]),       # Tester Present
        bytes([0x86, 0x00]),       # Response On Event
    ],
)
def test_roe_rejects_disallowed_service_record_sid(service_record):
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x00,
    ]) + service_record)

    assert response == bytes([0x7F, 0x86, 0x31])
    assert len(ecu._roe_events) == 0


@pytest.mark.parametrize(
    "service_record",
    [
        bytes([0x19, 0x01]),       # Subfuncție neimplementată
        bytes([0x19, 0x03, 0xFF]), # Altă subfuncție
    ],
)
def test_roe_rejects_unsupported_read_dtc_subfunctions(service_record):
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x00,
    ]) + service_record)

    assert response == bytes([0x7F, 0x86, 0x31])
    assert len(ecu._roe_events) == 0


@pytest.mark.parametrize(
    "service_record",
    [
        bytes([0x19]),             # Lipsește subfuncția
        bytes([0x19, 0x02]),       # Lipsește status mask
        bytes([0x22]),             # Fără DID
        bytes([0x22, 0xF4]),       # DID incomplet
        bytes([0x23]),             # Fără ALFID
        bytes([0x23, 0x44, 0x10]), # Adresă incompletă
    ],
)
def test_roe_rejects_malformed_service_records(service_record):
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x00,
    ]) + service_record)

    assert response == bytes([0x7F, 0x86, 0x13])
    assert len(ecu._roe_events) == 0


def test_roe_rejects_unknown_did_in_service_record():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x00,
        0x22, 0xFF, 0xFF,
    ]))

    assert response == bytes([0x7F, 0x86, 0x31])
    assert len(ecu._roe_events) == 0


def test_roe_accepts_multiple_readable_dids_in_service_record():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x00,
        0x22,
        0xF4, 0x0C,
        0xF1, 0x90,
    ]))

    assert response == bytes([0xC6, 0x03, 0xF4, 0x0C])
    assert len(ecu._roe_events) == 1


def test_roe_accepts_read_dtc_information_service_record():
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x00,
        0x19, 0x02, 0xFF,
    ]))

    assert response == bytes([0xC6, 0x03, 0xF4, 0x0C])
    assert len(ecu._roe_events) == 1


def test_roe_accepts_valid_read_memory_by_address_service_record():
    ecu = ECUSimulator()

    address = ecu.MEMORY_BASE_ADDRESS
    address_bytes = address.to_bytes(4, "big")
    size_bytes = (1).to_bytes(4, "big")

    service_record = (
        bytes([0x23, 0x44])
        + address_bytes
        + size_bytes
    )

    response = ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x00,
    ]) + service_record)

    assert response == bytes([0xC6, 0x03, 0xF4, 0x0C])
    assert len(ecu._roe_events) == 1


def test_roe_rejects_read_memory_address_outside_memory():
    ecu = ECUSimulator()

    address = ecu.MEMORY_BASE_ADDRESS + len(ecu.memory)
    address_bytes = address.to_bytes(4, "big")
    size_bytes = (1).to_bytes(4, "big")

    service_record = (
        bytes([0x23, 0x44])
        + address_bytes
        + size_bytes
    )

    response = ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x00,
    ]) + service_record)

    assert response == bytes([0x7F, 0x86, 0x31])
    assert len(ecu._roe_events) == 0


@pytest.mark.parametrize(
    "service_record",
    [
        bytes([0x23, 0x55, 0x10, 0x00, 0x00, 0x00,
               0x00, 0x00, 0x00, 0x01]),
        bytes([0x23, 0x44, 0x10, 0x00, 0x00, 0x00,
               0x00, 0x00, 0x00, 0x00]),
    ],
)
def test_roe_rejects_invalid_read_memory_address_format(service_record):
    ecu = ECUSimulator()

    response = ecu.process_request(bytes([
        0x86, 0x03,
        0xF4, 0x0C,
        0x00,
    ]) + service_record)

    assert response == bytes([0x7F, 0x86, 0x31])
    assert len(ecu._roe_events) == 0
