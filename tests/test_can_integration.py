
import time

from can_module.can_manager import CANManager
from can_module.can_receiver import CANReceiver
from ecu.ecu_simulator import ECUSimulator
from ecu.ecu_can_adapter import ECUCANAdapter
from uds.uds_manager import UDSManager


def test_virtual_can_send_and_receive():
    manager = CANManager()
    assert manager.connect_virtual("integration_test")

    receiver = CANReceiver(manager.bus)
    manager.set_receiver(receiver)
    receiver.start()

    try:
        payload = bytes([0x02, 0x10, 0x01])

        assert manager.send_message(
            arbitration_id=0x7E0,
            data=payload
        )

        received = receiver.receive_message(
            timeout=1.0,
            arbitration_id=0x7E0
        )

        assert received is not None
        assert received.arbitration_id == 0x7E0
        assert bytes(received.data) == payload

    finally:
        receiver.stop()
        manager.set_receiver(None)
        manager.disconnect()


def test_uds_over_virtual_can():
    channel = "uds_integration_test"

    manager = CANManager()
    assert manager.connect_virtual(channel)

    receiver = CANReceiver(manager.bus)
    manager.set_receiver(receiver)
    receiver.start()

    simulator = ECUSimulator()
    adapter = ECUCANAdapter(
        simulator=simulator,
        channel=channel
    )

    try:
        adapter.start()

        # Așteptăm pornirea adaptorului ECU.
        time.sleep(0.1)

        uds = UDSManager(
            can_manager=manager,
            tx_id=0x7E0,
            rx_id=0x7E8
        )

        # Testăm schimbarea sesiunii.
        session_response = uds.diagnostic_session_control(0x01)

        assert session_response["positive"] is True

        # Testăm citirea VIN-ului prin UDS și ISO-TP.
        vin_response = uds.read_data_by_identifier(0xF190)

        assert vin_response["positive"] is True

        # Verificăm răspunsul VIN.
        response_data = vin_response["payload"]

        assert b"WVWZZZ1JZXW000001" in response_data

        assert adapter.error is None

    finally:
        adapter.stop()
        receiver.stop()
        manager.set_receiver(None)
        manager.disconnect()


def test_uds_read_engine_rpm_over_virtual_can():
    channel = "rpm_integration_test"

    manager = CANManager()
    assert manager.connect_virtual(channel)

    receiver = CANReceiver(manager.bus)
    manager.set_receiver(receiver)
    receiver.start()

    simulator = ECUSimulator()
    simulator.outputs[simulator.FUEL_PUMP_DID]["value"] = 0x01
    simulator.state.set_engine_rpm(2000)

    adapter = ECUCANAdapter(
        simulator=simulator,
        channel=channel
    )

    try:
        adapter.start()
        time.sleep(0.1)

        uds = UDSManager(manager, tx_id=0x7E0, rx_id=0x7E8)

        response = uds.read_data_by_identifier(0xF40C)

        assert response["positive"] is True

        payload = response["payload"]

        assert payload[:2] == bytes([0xF4, 0x0C])

        rpm_raw = int.from_bytes(payload[2:4], "big")
        rpm = rpm_raw / 4

        assert rpm == 2000
        assert adapter.error is None

    finally:
        adapter.stop()
        receiver.stop()
        manager.set_receiver(None)
        manager.disconnect()


def test_uds_read_coolant_temperature_over_virtual_can():
    channel = "coolant_integration_test"

    manager = CANManager()
    assert manager.connect_virtual(channel)

    receiver = CANReceiver(manager.bus)
    manager.set_receiver(receiver)
    receiver.start()

    simulator = ECUSimulator()
    simulator.state.set_coolant_temperature(90)

    adapter = ECUCANAdapter(
        simulator=simulator,
        channel=channel
    )

    try:
        adapter.start()
        time.sleep(0.1)

        uds = UDSManager(manager, tx_id=0x7E0, rx_id=0x7E8)

        response = uds.read_data_by_identifier(0xF405)

        assert response["positive"] is True

        payload = response["payload"]

        assert payload[:2] == bytes([0xF4, 0x05])

        temperature = payload[2] - 40

        assert temperature == 90
        assert adapter.error is None

    finally:
        adapter.stop()
        receiver.stop()
        manager.set_receiver(None)
        manager.disconnect()


def test_uds_security_access_over_virtual_can():
    channel = "security_integration_test"

    manager = CANManager()
    assert manager.connect_virtual(channel)

    receiver = CANReceiver(manager.bus)
    manager.set_receiver(receiver)
    receiver.start()

    simulator = ECUSimulator()

    adapter = ECUCANAdapter(
        simulator=simulator,
        channel=channel
    )

    try:
        adapter.start()
        time.sleep(0.1)

        uds = UDSManager(
            manager,
            tx_id=0x7E0,
            rx_id=0x7E8
        )

        # Solicităm Seed.
        uds.transport.send(
            bytes([0x27, 0x01])
        )

        seed_payload = uds.transport.receive()

        parsed_seed = uds.responses.parse_response(
            seed_payload
        )

        assert parsed_seed["positive"] is True
        assert parsed_seed["response_id"] == 0x67

        payload = parsed_seed["payload"]

        assert payload[0] == 0x01

        seed = payload[1:5]
        assert len(seed) == 4

        # Calculăm cheia demonstrativă.
        key = simulator.security.calculate_key(seed)

        # Trimitem cheia.
        uds.transport.send(
            bytes([0x27, 0x02]) + key
        )

        key_response = uds.transport.receive()

        parsed_key = uds.responses.parse_response(
            key_response
        )

        assert parsed_key["positive"] is True
        assert parsed_key["response_id"] == 0x67
        assert parsed_key["payload"] == bytes([0x02])

        assert simulator.state.security_unlocked is True
        assert adapter.error is None

    finally:
        adapter.stop()
        receiver.stop()
        manager.set_receiver(None)
        manager.disconnect()


def test_uds_read_dtc_over_virtual_can():
    channel = "dtc_integration_test"

    manager = CANManager()
    assert manager.connect_virtual(channel)

    receiver = CANReceiver(manager.bus)
    manager.set_receiver(receiver)
    receiver.start()

    simulator = ECUSimulator()
    simulator.add_dtc(0x123456, status=0x2F)

    adapter = ECUCANAdapter(
        simulator=simulator,
        channel=channel
    )

    try:
        adapter.start()
        time.sleep(0.1)

        uds = UDSManager(
            manager,
            tx_id=0x7E0,
            rx_id=0x7E8
        )

        uds.transport.send(bytes([0x19, 0x02, 0xFF]))

        raw_response = uds.transport.receive()
        response = uds.responses.parse_response(raw_response)

        assert response["positive"] is True
        assert response["response_id"] == 0x59

        payload = response["payload"]

        # Format: subfunction, DTCStatusAvailabilityMask, DTC, status.
        assert payload == bytes([
            0x02,
            0xFF,
            0x12, 0x34, 0x56,
            0x2F
        ])

        assert adapter.error is None

    finally:
        adapter.stop()
        receiver.stop()
        manager.set_receiver(None)
        manager.disconnect()


def test_uds_security_access_rejects_invalid_key():
    channel = "security_invalid_key_test"

    manager = CANManager()
    assert manager.connect_virtual(channel)

    receiver = CANReceiver(manager.bus)
    manager.set_receiver(receiver)
    receiver.start()

    simulator = ECUSimulator()

    adapter = ECUCANAdapter(
        simulator=simulator,
        channel=channel
    )

    try:
        adapter.start()
        time.sleep(0.1)

        uds = UDSManager(
            manager,
            tx_id=0x7E0,
            rx_id=0x7E8
        )

        # Solicităm Seed.
        uds.transport.send(bytes([0x27, 0x01]))
        seed_response = uds.transport.receive()

        parsed_seed = uds.responses.parse_response(seed_response)

        assert parsed_seed["positive"] is True

        seed = parsed_seed["payload"][1:5]
        assert len(seed) == 4

        # Trimitem o cheie incorectă.
        invalid_key = bytes([0x00, 0x00, 0x00, 0x00])

        uds.transport.send(bytes([0x27, 0x02]) + invalid_key)
        key_response = uds.transport.receive()

        parsed_key = uds.responses.parse_response(key_response)

        assert parsed_key["positive"] is False
        assert parsed_key["nrc"] == 0x35
        assert simulator.state.security_unlocked is False

        # Verificăm că cheia corectă încă poate fi folosită.
        valid_key = simulator.security.calculate_key(seed)

        uds.transport.send(bytes([0x27, 0x02]) + valid_key)
        retry_response = uds.transport.receive()

        parsed_retry = uds.responses.parse_response(retry_response)

        assert parsed_retry["positive"] is True
        assert simulator.state.security_unlocked is True
        assert adapter.error is None

    finally:
        adapter.stop()
        receiver.stop()
        manager.set_receiver(None)
        manager.disconnect()


def test_uds_read_multiple_dtcs_over_virtual_can():
    channel = "multiple_dtcs_test"

    manager = CANManager()
    assert manager.connect_virtual(channel)

    receiver = CANReceiver(manager.bus)
    manager.set_receiver(receiver)
    receiver.start()

    simulator = ECUSimulator()
    simulator.add_dtc(0x123456, status=0x2F)
    simulator.add_dtc(0xABCDEF, status=0x08)

    adapter = ECUCANAdapter(
        simulator=simulator,
        channel=channel
    )

    try:
        adapter.start()
        time.sleep(0.1)

        uds = UDSManager(manager, tx_id=0x7E0, rx_id=0x7E8)

        uds.transport.send(bytes([0x19, 0x02, 0xFF]))
        raw_response = uds.transport.receive()

        response = uds.responses.parse_response(raw_response)

        assert response["positive"] is True

        payload = response["payload"]

        # Format: subfunction, availability mask, DTC/status records.
        assert payload == bytes([
            0x02,
            0xFF,
            0x12, 0x34, 0x56, 0x2F,
            0xAB, 0xCD, 0xEF, 0x08
        ])

        first_dtc = int.from_bytes(payload[2:5], "big")
        second_dtc = int.from_bytes(payload[6:9], "big")

        assert first_dtc == 0x123456
        assert payload[5] == 0x2F

        assert second_dtc == 0xABCDEF
        assert payload[9] == 0x08

        assert adapter.error is None

    finally:
        adapter.stop()
        receiver.stop()
        manager.set_receiver(None)
        manager.disconnect()


def test_uds_clear_dtcs_over_virtual_can():
    channel = "clear_dtcs_test"

    manager = CANManager()
    assert manager.connect_virtual(channel)

    receiver = CANReceiver(manager.bus)
    manager.set_receiver(receiver)
    receiver.start()

    simulator = ECUSimulator()
    simulator.add_dtc(0x123456, status=0x2F)
    simulator.add_dtc(0xABCDEF, status=0x08)

    adapter = ECUCANAdapter(
        simulator=simulator,
        channel=channel
    )

    try:
        adapter.start()
        time.sleep(0.1)

        uds = UDSManager(manager, tx_id=0x7E0, rx_id=0x7E8)

        # În sesiunea implicită, ștergerea trebuie refuzată.
        uds.transport.send(bytes([0x14, 0xFF, 0xFF, 0xFF]))
        raw_response = uds.transport.receive()

        response = uds.responses.parse_response(raw_response)

        assert response["positive"] is False
        assert response["nrc"] == 0x22
        assert simulator.dtc_manager.get_dtc_count() == 2

        # Trecem în sesiunea Extended Diagnostic.
        session_response = uds.diagnostic_session_control(0x03)
        assert session_response["positive"] is True

        # Ștergem toate DTC-urile.
        uds.transport.send(bytes([0x14, 0xFF, 0xFF, 0xFF]))
        raw_response = uds.transport.receive()

        response = uds.responses.parse_response(raw_response)

        assert response["positive"] is True
        assert response["response_id"] == 0x54
        assert simulator.dtc_manager.get_dtc_count() == 0
        assert simulator.dtc_manager.has_dtcs() is False

        assert adapter.error is None

    finally:
        adapter.stop()
        receiver.stop()
        manager.set_receiver(None)
        manager.disconnect()


def test_communication_control_over_virtual_can():
    channel = "communication_control_integration_test"

    manager = CANManager()
    assert manager.connect_virtual(channel)

    receiver = CANReceiver(manager.bus)
    manager.set_receiver(receiver)
    receiver.start()

    simulator = ECUSimulator()

    adapter = ECUCANAdapter(
        simulator=simulator,
        channel=channel
    )

    try:
        adapter.start()
        time.sleep(0.1)

        def send_uds_request(request):
            frame = bytes([len(request)]) + request

            assert manager.send_message(
                arbitration_id=0x7E0,
                data=frame
            )

        def receive_uds_response(timeout=0.5):
            return receiver.receive_message(
                timeout=timeout,
                arbitration_id=0x7E8
            )

        # 1. Enable Rx, Disable Tx.
        send_uds_request(bytes([0x28, 0x01, 0x01]))

        response = receive_uds_response()

        assert response is not None
        assert bytes(response.data[:2]) == bytes([0x02, 0x68])

        assert simulator.rx_enabled is True
        assert simulator.tx_enabled is False

        # O cerere obișnuită este procesată, dar răspunsul
        # nu este transmis deoarece Tx este dezactivat.
        send_uds_request(bytes([0x22, 0xF1, 0x90]))

        assert receive_uds_response(timeout=0.3) is None

        # 2. Disable Rx, Enable Tx.
        send_uds_request(bytes([0x28, 0x02, 0x01]))

        response = receive_uds_response()

        assert response is not None
        assert bytes(response.data[:2]) == bytes([0x02, 0x68])

        assert simulator.rx_enabled is False
        assert simulator.tx_enabled is True

        # Cererea obișnuită este ignorată când Rx este dezactivat.
        send_uds_request(bytes([0x10, 0x03]))

        assert receive_uds_response(timeout=0.3) is None
        assert simulator.state.session == 0x01

        # 3. Disable Rx and Disable Tx.
        send_uds_request(bytes([0x28, 0x03, 0x01]))

        response = receive_uds_response()

        assert response is not None
        assert bytes(response.data[:2]) == bytes([0x02, 0x68])

        assert simulator.rx_enabled is False
        assert simulator.tx_enabled is False

        # Cererile obișnuite rămân blocate.
        send_uds_request(bytes([0x10, 0x03]))

        assert receive_uds_response(timeout=0.3) is None
        assert simulator.state.session == 0x01

        # 4. Communication Control poate reactiva comunicația.
        send_uds_request(bytes([0x28, 0x00, 0x01]))

        response = receive_uds_response()

        assert response is not None
        assert bytes(response.data[:2]) == bytes([0x02, 0x68])

        assert simulator.rx_enabled is True
        assert simulator.tx_enabled is True

        # 5. ECU Reset rămâne disponibil pentru recuperare.
        send_uds_request(bytes([0x28, 0x03, 0x01]))
        assert receive_uds_response() is not None

        send_uds_request(bytes([0x11, 0x01]))

        response = receive_uds_response()

        assert response is not None
        assert bytes(response.data[:3]) == bytes([0x02, 0x51, 0x01])

        assert simulator.rx_enabled is True
        assert simulator.tx_enabled is True
        assert simulator.state.session == 0x01

        assert adapter.error is None

    finally:
        adapter.stop()
        receiver.stop()
        manager.set_receiver(None)
        manager.disconnect()

