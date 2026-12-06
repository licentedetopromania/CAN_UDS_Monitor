
import time

from can_module.can_manager import CANManager
from can_module.can_receiver import CANReceiver
from ecu.ecu_simulator import ECUSimulator
from ecu.ecu_can_adapter import ECUCANAdapter
from uds.uds_manager import UDSManager


def create_roe_test_environment(channel):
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

    adapter.start()
    time.sleep(0.1)

    uds = UDSManager(
        can_manager=manager,
        tx_id=0x7E0,
        rx_id=0x7E8
    )

    return manager, receiver, simulator, adapter, uds


def configure_and_start_roe(uds, configure_request):
    uds.transport.send(configure_request)
    configure_raw = uds.transport.receive()

    configure_response = uds.responses.parse_response(
        configure_raw
    )

    assert configure_response["positive"] is True
    assert configure_response["response_id"] == 0xC6

    uds.transport.send(bytes([0x86, 0x05]))
    start_raw = uds.transport.receive()

    start_response = uds.responses.parse_response(start_raw)

    assert start_response["positive"] is True
    assert start_response["response_id"] == 0xC6


def stop_roe_environment(environment):
    manager, receiver, simulator, adapter, uds = environment

    adapter.stop()
    receiver.stop()
    manager.set_receiver(None)
    manager.disconnect()


def test_roe_did_notification_over_virtual_can():
    environment = create_roe_test_environment(
        "roe_did_end_to_end_test"
    )

    manager, receiver, simulator, adapter, uds = environment

    try:
        simulator.outputs[simulator.FUEL_PUMP_DID]["value"] = 0x01
        simulator.state.set_engine_rpm(2000)

        configure_request = bytes([
            0x86, 0x03,
            0xF4, 0x0C,
            0x00,
            0x22, 0xF4, 0x0C
        ])

        configure_and_start_roe(uds, configure_request)

        simulator.state.set_engine_rpm(3000)

        notification = manager.receive_roe_notification(
            timeout=2.0
        )

        assert notification is not None

        payload = notification["payload"]

        assert payload[0] == 0x62
        assert payload[1:3] == bytes([0xF4, 0x0C])

        assert notification["metadata"]["rx_id"] == 0x7E8
        assert (
            notification["metadata"]["source"]
            == "passive_single_frame"
        )

        rpm_raw = int.from_bytes(payload[3:5], "big")
        assert rpm_raw / 4 == 3000

        assert adapter.error is None

    finally:
        stop_roe_environment(environment)


def test_roe_dtc_notification_over_virtual_can():
    environment = create_roe_test_environment(
        "roe_dtc_end_to_end_test"
    )

    manager, receiver, simulator, adapter, uds = environment

    try:
        configure_request = bytes([
            0x86, 0x01,
            0x20,
            0x00,
            0x19, 0x02, 0xFF
        ])

        configure_and_start_roe(uds, configure_request)

        # Simulăm apariția unui DTC cu status 0x2F.
        simulator.add_dtc(
            0x123456,
            status=0x2F
        )

        notification = manager.receive_roe_notification(
            timeout=2.0
        )

        assert notification is not None

        payload = notification["payload"]

        assert payload == bytes([
            0x59, 0x02, 0xFF,
            0x12, 0x34, 0x56, 0x2F
        ])

        assert notification["metadata"]["rx_id"] == 0x7E8
        assert (
            notification["metadata"]["source"]
            == "passive_single_frame"
        )

        assert adapter.error is None

    finally:
        stop_roe_environment(environment)


def test_roe_timer_notification_over_virtual_can():
    environment = create_roe_test_environment(
        "roe_timer_end_to_end_test"
    )

    manager, receiver, simulator, adapter, uds = environment

    try:
        configure_request = bytes([
            0x86, 0x02,
            0x03,
            0x00,
            0x22, 0xF1, 0x90
        ])

        configure_and_start_roe(uds, configure_request)

        # Timer type 0x03 are interval de 25 ms.
        notification = manager.receive_roe_notification(
            timeout=3.0
        )

        assert notification is not None

        payload = notification["payload"]

        assert payload[0:3] == bytes([
            0x62, 0xF1, 0x90
        ])

        assert b"WVWZZZ1JZXW000001" in payload

        assert notification["metadata"]["rx_id"] == 0x7E8
        assert (
            notification["metadata"]["source"]
            == "passive_multi_frame"
        )

        assert adapter.error is None

    finally:
        stop_roe_environment(environment)
