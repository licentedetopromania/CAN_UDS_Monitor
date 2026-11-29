
import time
from unittest.mock import patch

import can

from can_module.can_manager import CANManager
from can_module.can_receiver import CANReceiver
from ecu.ecu_simulator import ECUSimulator
from ecu.ecu_can_adapter import ECUCANAdapter


def test_receiver_preserves_messages_for_different_can_ids():
    manager = CANManager()
    assert manager.connect_virtual("receiver_filter_test")

    receiver = CANReceiver(manager.bus)
    receiver.start()
    manager.set_receiver(receiver)

    try:
        manager.send_message(0x7E0, bytes([0x01, 0x10]))
        manager.send_message(0x7E8, bytes([0x02, 0x50, 0x01]))

        request = receiver.receive_message(
            timeout=1.0,
            arbitration_id=0x7E0
        )

        response = receiver.receive_message(
            timeout=1.0,
            arbitration_id=0x7E8
        )

        assert request is not None
        assert request.arbitration_id == 0x7E0

        assert response is not None
        assert response.arbitration_id == 0x7E8

    finally:
        receiver.stop()
        manager.set_receiver(None)
        manager.disconnect()


def test_receiver_can_stop_and_restart():
    manager = CANManager()
    assert manager.connect_virtual("receiver_restart_test")

    receiver = CANReceiver(manager.bus)
    manager.set_receiver(receiver)

    try:
        receiver.start()
        assert receiver.isRunning()

        assert receiver.stop()
        assert not receiver.isRunning()

        receiver.start()
        assert receiver.isRunning()

        assert receiver.stop()
        assert not receiver.isRunning()

    finally:
        if receiver.isRunning():
            receiver.stop()

        manager.set_receiver(None)
        manager.disconnect()


def test_receiver_stops_while_waiting_for_message():
    manager = CANManager()
    assert manager.connect_virtual("receiver_wait_stop_test")

    receiver = CANReceiver(manager.bus)
    manager.set_receiver(receiver)

    try:
        receiver.start()
        assert receiver.isRunning()

        time.sleep(0.2)

        assert receiver.stop(timeout=3000)
        assert not receiver.isRunning()

    finally:
        if receiver.isRunning():
            receiver.stop()

        manager.set_receiver(None)
        manager.disconnect()


def test_ecu_adapter_stops_without_can_traffic():
    adapter = ECUCANAdapter(
        simulator=ECUSimulator(),
        channel="ecu_adapter_stop_test"
    )

    adapter.start()

    try:
        assert adapter._thread is not None
        assert adapter._thread.is_alive()

        adapter.stop()

        assert not adapter._thread.is_alive()
        assert adapter.bus is None

    finally:
        adapter.stop()


def test_ecu_adapter_can_be_stopped_twice():
    adapter = ECUCANAdapter(
        simulator=ECUSimulator(),
        channel="ecu_adapter_double_stop_test"
    )

    adapter.start()

    adapter.stop()
    adapter.stop()

    assert adapter.bus is None
    assert adapter._thread is not None
    assert not adapter._thread.is_alive()


def test_ecu_adapter_start_does_not_create_duplicate_threads():
    adapter = ECUCANAdapter(
        simulator=ECUSimulator(),
        channel="ecu_adapter_double_start_test"
    )

    try:
        adapter.start()
        first_thread = adapter._thread

        adapter.start()

        assert adapter._thread is first_thread
        assert adapter._thread.is_alive()

    finally:
        adapter.stop()


def test_ecu_adapter_records_bus_start_error():
    adapter = ECUCANAdapter(
        simulator=ECUSimulator(),
        channel="ecu_adapter_error_test"
    )

    with patch(
        "ecu.ecu_can_adapter.can.Bus",
        side_effect=can.CanError("Simulated CAN error")
    ):
        try:
            adapter.start()
        except can.CanError:
            pass

    assert adapter.error is not None


def test_ecu_adapter_records_runtime_error():
    adapter = ECUCANAdapter(
        simulator=ECUSimulator(),
        channel="ecu_adapter_runtime_error_test"
    )

    adapter.start()

    try:
        with patch.object(
            adapter.bus,
            "recv",
            side_effect=can.CanError("Simulated runtime error")
        ):
            deadline = time.monotonic() + 2.0

            while adapter.error is None and time.monotonic() < deadline:
                time.sleep(0.01)

        assert isinstance(adapter.error, can.CanError)

    finally:
        adapter.stop()


def test_ecu_adapter_does_not_close_bus_if_thread_is_still_running():
    adapter = ECUCANAdapter(
        simulator=ECUSimulator(),
        channel="ecu_adapter_stop_timeout_test"
    )

    class FakeThread:
        def join(self, timeout=None):
            pass

        def is_alive(self):
            return True

    class FakeBus:
        def __init__(self):
            self.shutdown_called = False

        def shutdown(self):
            self.shutdown_called = True

    fake_bus = FakeBus()

    adapter.bus = fake_bus
    adapter._thread = FakeThread()
    adapter._running.set()

    try:
        adapter.stop()
        assert False, "Era așteptată o excepție TimeoutError."
    except TimeoutError:
        pass

    assert adapter.bus is fake_bus
    assert not fake_bus.shutdown_called


def test_ecu_adapter_clears_running_flag_after_runtime_error():
    adapter = ECUCANAdapter(
        simulator=ECUSimulator(),
        channel="ecu_adapter_running_flag_error_test"
    )

    adapter.start()

    try:
        with patch.object(
            adapter.bus,
            "recv",
            side_effect=can.CanError("Simulated runtime error")
        ):
            deadline = time.monotonic() + 2.0

            while adapter._thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.01)

        assert adapter.error is not None
        assert not adapter._running.is_set()
        assert not adapter._thread.is_alive()

    finally:
        adapter.stop()


def test_begin_uds_transaction_releases_lock_if_receiver_raises():
    manager = CANManager()

    class FailingReceiver:
        def set_uds_transaction_active(self, active):
            if active:
                raise RuntimeError("Simulated receiver error")

    manager.receiver = FailingReceiver()

    try:
        manager.begin_uds_transaction()
        assert False, "Era așteptată o excepție RuntimeError."
    except RuntimeError:
        pass

    assert not manager.uds_transaction_active
    assert not manager._uds_transaction_lock.locked()


def test_end_uds_transaction_releases_lock_if_receiver_raises():
    manager = CANManager()

    class FailingReceiver:
        def set_uds_transaction_active(self, active):
            if not active:
                raise RuntimeError("Simulated receiver error")

    manager.receiver = FailingReceiver()
    manager.begin_uds_transaction()

    try:
        manager.end_uds_transaction()
        assert False, "Era așteptată o excepție RuntimeError."
    except RuntimeError:
        pass

    assert not manager._uds_transaction_lock.locked()
