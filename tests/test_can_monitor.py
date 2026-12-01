import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from gui.can_monitor import CANMonitor


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance


class FakeSignal:
    def connect(self, callback):
        pass


class FakeReceiver:
    instances = []

    def __init__(self, bus, logger=None):
        self.bus = bus
        self.logger = logger
        self.running = False
        self.message_received = FakeSignal()
        self.error_occurred = FakeSignal()
        self.receiver_stopped = FakeSignal()
        FakeReceiver.instances.append(self)

    def start(self):
        self.running = True

    def stop(self, timeout=3000):
        self.running = False
        return True

    def isRunning(self):
        return self.running


def make_message(can_id=0x7E0):
    from types import SimpleNamespace
    return SimpleNamespace(
        timestamp=1.0,
        arbitration_id=can_id,
        is_extended_id=False,
        dlc=2,
        data=bytes([0x01, 0x02]),
    )


def test_receiver_restart_preserves_logger(app, monkeypatch):
    import gui.can_monitor as module
    FakeReceiver.instances.clear()
    monkeypatch.setattr(module, "CANReceiver", FakeReceiver)

    monitor = CANMonitor()
    try:
        bus, logger = object(), object()

        assert monitor.start_receiver(bus, logger)
        assert monitor.can_receiver.logger is logger

        assert monitor.stop_receiver()
        monitor.toggle_receiver()

        assert len(FakeReceiver.instances) == 2
        assert FakeReceiver.instances[1].logger is logger
        assert FakeReceiver.instances[1].isRunning()
    finally:
        monitor.stop_receiver()
        monitor.close()


def test_disconnect_disables_receiver_restart(app, monkeypatch):
    import gui.can_monitor as module
    FakeReceiver.instances.clear()
    monkeypatch.setattr(module, "CANReceiver", FakeReceiver)

    monitor = CANMonitor()
    try:
        assert monitor.start_receiver(object(), logger=object())
        assert monitor.stop_receiver()

        monitor.set_connection_available(False)

        assert monitor.receiver_bus is None
        assert monitor.receiver_logger is None
        assert monitor.can_receiver is None
        assert not monitor.stop_receiver_button.isEnabled()

        monitor.toggle_receiver()
        assert len(FakeReceiver.instances) == 1
    finally:
        monitor.close()


def test_reconnect_allows_receiver_start(app, monkeypatch):
    import gui.can_monitor as module
    FakeReceiver.instances.clear()
    monkeypatch.setattr(module, "CANReceiver", FakeReceiver)

    monitor = CANMonitor()
    try:
        bus, logger = object(), object()

        monitor.start_receiver(bus, logger)
        monitor.stop_receiver()
        monitor.set_connection_available(False)

        assert monitor.start_receiver(bus, logger)
        assert monitor.can_receiver.isRunning()
    finally:
        monitor.stop_receiver()
        monitor.close()


def test_filter_displays_only_matching_frames(app):
    monitor = CANMonitor()
    try:
        monitor.can_id_input.setText("7E0")
        monitor.mask_input.setText("7FF")
        monitor.add_filter()

        assert monitor.should_display_message(make_message(0x7E0))
        assert not monitor.should_display_message(make_message(0x7E8))
    finally:
        monitor.close()


def test_pause_counts_received_frames_without_displaying(app):
    monitor = CANMonitor()
    try:
        monitor.is_paused = True

        result = monitor.add_message(make_message())

        assert result is False
        assert monitor.received_count == 1
        assert monitor.paused_count == 1
        assert monitor.traffic_table.rowCount() == 0
    finally:
        monitor.close()


def test_table_respects_maximum_row_limit(app):
    monitor = CANMonitor()
    try:
        monitor.MAX_TABLE_ROWS = 2

        monitor.add_message(make_message())
        monitor.add_message(make_message())
        monitor.add_message(make_message())

        assert monitor.traffic_table.rowCount() == 2
    finally:
        monitor.close()


def test_virtual_can_monitor_end_to_end(app):
    import can
    from can_module.can_manager import CANManager

    manager = CANManager()
    channel = "can_monitor_gui_integration"
    assert manager.connect_virtual(channel)

    monitor = CANMonitor()

    def wait_for_received(target, timeout=2.0):
        import time
        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:
            app.processEvents()
            if monitor.received_count >= target:
                return True
            time.sleep(0.01)

        app.processEvents()
        return monitor.received_count >= target

    try:
        assert monitor.start_receiver(manager.bus)

        payload = bytes([0x02, 0x10, 0x01])

        # Fără filtre: ambele cadre trebuie afișate.
        assert manager.send_message(0x7E0, payload)
        assert manager.send_message(0x7E8, payload)

        assert wait_for_received(2)
        assert monitor.displayed_count == 2
        assert monitor.traffic_table.rowCount() == 2

        # Activăm filtrul Standard 7E0.
        monitor.clear_table()
        monitor.can_id_input.setText("7E0")
        monitor.mask_input.setText("7FF")
        monitor.frame_type.setCurrentIndex(0)
        monitor.add_filter()

        # Trimitem 7E0 Standard, 7E8 Standard și 7E0 Extended.
        assert manager.send_message(0x7E0, payload)
        assert manager.send_message(0x7E8, payload)
        assert manager.send_message(
            0x7E0, payload, is_extended_id=True
        )

        assert wait_for_received(5)

        assert monitor.received_count == 5
        assert monitor.displayed_count == 1
        assert monitor.traffic_table.rowCount() == 1

        displayed_id = monitor.traffic_table.item(0, 1).text()
        assert displayed_id == "000007E0"

    finally:
        monitor.stop_receiver()
        monitor.close()
        manager.disconnect()


def test_anomaly_duplicate_prevention(app):
    monitor = CANMonitor()
    try:
        key = (0x123, False)

        first = monitor._set_can_anomaly(
            key, "RATE ANOMALY", "WARNING", "First"
        )
        second = monitor._set_can_anomaly(
            key, "RATE ANOMALY", "WARNING", "Updated"
        )

        assert first == second
        assert len(monitor._can_anomalies) == 1
        assert len(monitor._can_anomaly_active) == 1
        assert monitor._can_anomalies[first]["details"] == "Updated"
    finally:
        monitor.close()


def test_anomaly_severity_escalation(app, monkeypatch):
    import gui.can_monitor as module

    monitor = CANMonitor()
    try:
        clock = [100.0]
        monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])

        key = (0x124, False)

        anomaly_id = monitor._set_can_anomaly(
            key, "RATE ANOMALY", "WARNING", "Persistent"
        )

        clock[0] = 104.0
        monitor.refresh_can_anomalies()

        assert monitor._can_anomalies[anomaly_id]["severity"] == "CRITICAL"
    finally:
        monitor.close()


def test_anomaly_recovery_history_and_statistics(app, monkeypatch):
    import gui.can_monitor as module

    monitor = CANMonitor()
    try:
        clock = [200.0]
        monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])

        key = (0x125, True)

        anomaly_id = monitor._set_can_anomaly(
            key, "MISSING MESSAGE", "CRITICAL", "Missing"
        )

        clock[0] = 203.5

        assert monitor._finish_can_anomaly(anomaly_id)
        assert not monitor._finish_can_anomaly(anomaly_id)

        anomaly = monitor._can_anomalies[anomaly_id]

        assert anomaly["type"] == "MESSAGE RECOVERED"
        assert anomaly["status"] == "RECOVERED"
        assert anomaly["duration"] == 3.5
        assert anomaly["recovered_at"]

        recovery = monitor.get_can_recovery_statistics()

        assert recovery["total_recovered"] == 1
        assert recovery["average_duration_seconds"] == 3.5
        assert recovery["last_duration_seconds"] == 3.5
        assert recovery["active_anomalies"] == 0
        assert recovery["history_events"] == 1
    finally:
        monitor.close()


def test_repeated_anomaly_after_recovery_creates_new_event(app, monkeypatch):
    import gui.can_monitor as module

    monitor = CANMonitor()
    try:
        clock = [300.0]
        monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])

        key = (0x126, False)

        first = monitor._set_can_anomaly(
            key, "RATE ANOMALY", "WARNING", "First event"
        )

        clock[0] = 301.0
        assert monitor._finish_can_anomaly(first)

        clock[0] = 302.0
        second = monitor._set_can_anomaly(
            key, "RATE ANOMALY", "WARNING", "Second event"
        )

        assert second != first
        assert len(monitor._can_anomalies) == 2
        assert monitor._can_anomalies[first]["status"] == "RECOVERED"
        assert monitor._can_anomalies[second]["status"] == "ACTIVE"
    finally:
        monitor.close()


def test_anomaly_history_limit(app):
    monitor = CANMonitor()
    try:
        monitor._can_anomaly_history_limit = 2

        for index in range(3):
            key = (0x200 + index, False)
            anomaly_id = monitor._set_can_anomaly(
                key, "RATE ANOMALY", "WARNING", "Test"
            )
            monitor._finish_can_anomaly(anomaly_id)

        monitor._trim_can_anomaly_history()

        assert len(monitor._can_anomalies) == 2
    finally:
        monitor.close()
