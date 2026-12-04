import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import threading

import can
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QTableWidgetItem

from gui.can_transmit import CANTransmit
from can_module.can_receiver import CANReceiver


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance


class FakeManager:
    connected = True
    can_fd_enabled = False


def make_transmitter(app):
    widget = CANTransmit(can_manager=FakeManager())
    return widget


def test_repeat_count_is_snapshotted_at_start(app, monkeypatch):
    widget = make_transmitter(app)
    calls = []

    monkeypatch.setattr(
        widget, "_capture_current_frame", lambda: {"arbitration_id": 0x123}
    )
    monkeypatch.setattr(
        widget, "_transmit_frame_config",
        lambda config: calls.append(config) or True
    )

    try:
        widget.repeat_count.setValue(3)
        widget.start_repeat()

        assert widget.repeat_limit == 3

        # Modificarea controlului nu trebuie să schimbe limita curentă.
        widget.repeat_count.setValue(1)

        widget._repeat_tick()
        assert widget.repeat_timer.isActive()

        widget._repeat_tick()
        assert widget.repeat_timer.isActive()

        widget._repeat_tick()

        assert len(calls) == 3
        assert not widget.repeat_timer.isActive()
    finally:
        widget.stop_automatic_tx()
        widget.close()


def test_sequence_loop_is_snapshotted_at_start(app, monkeypatch):
    widget = make_transmitter(app)
    calls = []

    snapshot = [
        {"config": {"arbitration_id": 0x123}, "delay_ms": 100},
        {"config": {"arbitration_id": 0x124}, "delay_ms": 100},
    ]

    widget.sequence_table.insertRow(0)
    widget.sequence_table.setItem(
        0, 0, QTableWidgetItem("123")
    )

    monkeypatch.setattr(
        widget, "_capture_sequence", lambda: snapshot
    )
    monkeypatch.setattr(
        widget, "_transmit_frame_config",
        lambda config: calls.append(config) or True
    )

    try:
        widget.sequence_loop_checkbox.setChecked(True)
        widget.start_sequence()

        assert widget.sequence_loop_enabled is True

        # Modificăm checkbox-ul după pornire.
        widget.sequence_loop_checkbox.setChecked(False)

        # Simulăm terminarea primei parcurgeri.
        widget.sequence_index = len(snapshot)
        widget._sequence_tick()

        assert len(calls) == 2
        assert widget.sequence_index == 1
        assert widget.sequence_timer.isActive()
    finally:
        widget.stop_automatic_tx()
        widget.close()


def test_stop_automatic_tx_stops_both_timers(app):
    widget = make_transmitter(app)

    try:
        widget.repeat_timer.start(10000)
        widget.sequence_timer.start(10000)

        widget._repeat_frame_snapshot = {"test": True}
        widget._sequence_snapshot = [{"test": True}]

        widget.stop_automatic_tx()

        assert not widget.repeat_timer.isActive()
        assert not widget.sequence_timer.isActive()
        assert widget._repeat_frame_snapshot is None
        assert widget._sequence_snapshot is None
        assert widget.repeat_start_button.isEnabled()
        assert widget.sequence_start_button.isEnabled()
    finally:
        widget.close()


def test_fatal_can_error_stops_receiver():
    class FailingBus:
        def recv(self, timeout=None):
            raise can.CanError("Simulated bus failure")

    receiver = CANReceiver(FailingBus())
    stopped = threading.Event()
    errors = []

    receiver.receiver_stopped.connect(
        stopped.set, Qt.ConnectionType.DirectConnection
    )
    receiver.error_occurred.connect(
        errors.append, Qt.ConnectionType.DirectConnection
    )

    receiver.start()

    try:
        assert stopped.wait(3.0), "Receptorul nu s-a oprit."
        assert receiver.wait(3000)
        assert not receiver._running.is_set()
        assert errors
        assert "Simulated bus failure" in errors[0]
    finally:
        receiver.stop()


def test_fatal_os_error_stops_receiver():
    class FailingBus:
        def recv(self, timeout=None):
            raise OSError("Simulated adapter disconnect")

    receiver = CANReceiver(FailingBus())
    stopped = threading.Event()
    errors = []

    receiver.receiver_stopped.connect(
        stopped.set, Qt.ConnectionType.DirectConnection
    )
    receiver.error_occurred.connect(
        errors.append, Qt.ConnectionType.DirectConnection
    )

    receiver.start()

    try:
        assert stopped.wait(3.0), "Receptorul nu s-a oprit."
        assert receiver.wait(3000)
        assert not receiver._running.is_set()
        assert errors
        assert "Simulated adapter disconnect" in errors[0]
    finally:
        receiver.stop()
