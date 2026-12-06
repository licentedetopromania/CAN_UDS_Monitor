import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from gui import uds_diagnostics as module


def test_worker_emits_activity_after_negative_response(monkeypatch):
    class FakeCanManager:
        connected = True

    class FakeUDSManager:
        def __init__(self, can_manager, **kwargs):
            self.can_manager = can_manager

        def send_request(self, payload):
            self.can_manager.connected = False
            return {"positive": False, "nrc": 0x31}

    monkeypatch.setattr(module, "UDSManager", FakeUDSManager)

    worker = module._LiveDataWorker(
        FakeCanManager(), 0, 1, [{"did": 0xF190}]
    )
    activities = []
    worker.activity_updated.connect(lambda: activities.append(True))

    worker.run()

    assert activities == [True]


def test_worker_does_not_emit_activity_on_timeout(monkeypatch):
    class FakeCanManager:
        connected = True

    class FakeUDSManager:
        def __init__(self, can_manager, **kwargs):
            self.can_manager = can_manager

        def send_request(self, payload):
            self.can_manager.connected = False
            raise TimeoutError("No ECU response")

    monkeypatch.setattr(module, "UDSManager", FakeUDSManager)

    worker = module._LiveDataWorker(
        FakeCanManager(), 0, 1, [{"did": 0xF190}]
    )
    activities = []
    worker.activity_updated.connect(lambda: activities.append(True))

    worker.run()

    assert activities == []
