from ecu.ecu_simulator import ECUSimulator
from ecu.ecu_state import ECUState
from ecu.dtc_manager import DTCManager
from ecu.fault_monitor import ECUFaultMonitor


def make_monitor():
    state = ECUState()
    manager = DTCManager()
    monitor = ECUFaultMonitor(state, manager)
    return state, manager, monitor


def test_auto_dtc_status_tracks_failure_and_recovery():
    state, manager, monitor = make_monitor()
    state.voltage = 10.5
    monitor.evaluate()

    entry = manager.dtcs[0x0562]
    assert entry["status"] & manager.TEST_FAILED
    assert entry["status"] & manager.PENDING_DTC
    assert entry["status"] & manager.TEST_FAILED_SINCE_LAST_CLEAR
    assert entry["freeze_frame"]["voltage"] == 10.5

    state.voltage = 12.5
    monitor.evaluate()
    assert not (entry["status"] & manager.TEST_FAILED)
    assert entry["status"] & manager.PENDING_DTC


def test_dtc_becomes_confirmed_after_two_failed_cycles():
    state, manager, monitor = make_monitor()
    state.voltage = 10.5

    monitor.start_operation_cycle()
    monitor.evaluate()
    monitor.end_operation_cycle()
    assert not (manager.dtcs[0x0562]["status"] & manager.CONFIRMED_DTC)

    monitor.start_operation_cycle()
    monitor.evaluate()
    monitor.end_operation_cycle()
    assert manager.dtcs[0x0562]["status"] & manager.CONFIRMED_DTC


def test_good_cycle_breaks_consecutive_failure_sequence():
    state, manager, monitor = make_monitor()
    state.voltage = 10.5

    monitor.start_operation_cycle()
    monitor.evaluate()
    monitor.end_operation_cycle()

    state.voltage = 12.5
    monitor.start_operation_cycle()
    monitor.evaluate()
    monitor.end_operation_cycle()

    state.voltage = 10.5
    monitor.start_operation_cycle()
    monitor.evaluate()
    monitor.end_operation_cycle()

    assert not (manager.dtcs[0x0562]["status"] & manager.CONFIRMED_DTC)


def test_clear_while_fault_present_allows_detection_again():
    state, manager, monitor = make_monitor()
    state.voltage = 10.0
    monitor.evaluate()
    manager.clear_dtcs()
    monitor.evaluate()

    assert 0x0562 in manager.dtcs
    assert monitor.get_freeze_frame(0x0562) is not None


def test_freeze_frame_is_stored_in_dtc_record():
    state, manager, monitor = make_monitor()
    state.voltage = 10.2
    monitor.evaluate()

    saved = manager.dtcs[0x0562]["freeze_frame"]
    state.voltage = 9.0
    monitor.evaluate()

    assert manager.dtcs[0x0562]["freeze_frame"] == saved


def test_operation_cycle_api_on_simulator():
    ecu = ECUSimulator()
    assert ecu.start_operation_cycle() == 1
    assert ecu.end_operation_cycle() == 1


def test_duplicate_cycle_start_and_end_are_rejected():
    _, _, monitor = make_monitor()
    try:
        monitor.end_operation_cycle()
    except RuntimeError:
        pass
    else:
        raise AssertionError("End fără start trebuia respins.")

    monitor.start_operation_cycle()
    try:
        monitor.start_operation_cycle()
    except RuntimeError:
        pass
    else:
        raise AssertionError("Start duplicat trebuia respins.")
