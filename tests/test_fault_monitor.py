import pytest
from ecu.ecu_state import ECUState
from ecu.dtc_manager import DTCManager
from ecu.fault_monitor import ECUFaultMonitor


@pytest.fixture
def setup_monitor():
    state = ECUState()
    manager = DTCManager()
    monitor = ECUFaultMonitor(state, manager)
    return state, manager, monitor


def test_low_voltage_generates_dtc_and_freeze_frame(setup_monitor):
    state, manager, monitor = setup_monitor
    state.voltage = 10.5
    monitor.evaluate()
    assert 0x0562 in manager.dtcs
    assert monitor.get_freeze_frame(0x0562)["voltage"] == 10.5


def test_high_temperature_generates_dtc(setup_monitor):
    state, manager, monitor = setup_monitor
    state.coolant_temperature = 121
    monitor.evaluate()
    assert 0x0217 in manager.dtcs
    assert monitor.get_freeze_frame(0x0217)["coolant_temperature"] == 121


@pytest.mark.parametrize(
    "name,code",
    [("rpm_sensor", 0x0335),
     ("vehicle_speed_sensor", 0x0500)]
)
def test_manual_sensor_fault_injection(setup_monitor, name, code):
    state, manager, monitor = setup_monitor
    monitor.set_injection(name, True)
    assert code in manager.dtcs
    assert monitor.get_freeze_frame(code) is not None
    monitor.set_injection(name, False)
    assert name not in monitor.active
    assert code in manager.dtcs


def test_fault_recovery_keeps_stored_dtc(setup_monitor):
    state, manager, monitor = setup_monitor
    state.voltage = 10.0
    monitor.evaluate()
    state.voltage = 12.5
    monitor.evaluate()
    assert 0x0562 in manager.dtcs
    assert "low_voltage" not in monitor.active


def test_dtc_setting_disabled_prevents_generation(setup_monitor):
    state, manager, monitor = setup_monitor
    manager.set_dtc_setting(False)
    state.voltage = 10.0
    monitor.evaluate()
    assert 0x0562 not in manager.dtcs


def test_repeated_evaluation_does_not_duplicate_freeze_frame(setup_monitor):
    state, manager, monitor = setup_monitor
    state.voltage = 10.0
    monitor.evaluate()
    first = monitor.get_freeze_frame(0x0562)
    state.voltage = 9.0
    monitor.evaluate()
    assert monitor.get_freeze_frame(0x0562) == first
