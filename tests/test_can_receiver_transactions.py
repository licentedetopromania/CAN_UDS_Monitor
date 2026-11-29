from types import SimpleNamespace
from unittest.mock import Mock

from can_module.can_receiver import CANReceiver


def make_message(arbitration_id, data):
    return SimpleNamespace(
        arbitration_id=arbitration_id,
        is_extended_id=False,
        data=bytes(data),
    )


def create_active_transaction():
    receiver = CANReceiver(Mock())

    receiver.set_uds_transaction_active(True)

    request = make_message(
        0x7E0,
        [0x03, 0x22, 0xF1, 0x90, 0, 0, 0, 0],
    )

    receiver._handle_tester_request(request)

    return receiver


def test_response_pending_does_not_complete_transaction():
    receiver = create_active_transaction()

    pending_response = make_message(
        0x7E8,
        [0x03, 0x7F, 0x22, 0x78, 0, 0, 0, 0],
    )

    receiver._handle_incoming_message(pending_response)

    assert receiver._has_solicited_response_pending()
    assert receiver._last_tester_service_id == 0x22


def test_final_negative_response_completes_transaction():
    receiver = create_active_transaction()

    final_response = make_message(
        0x7E8,
        [0x03, 0x7F, 0x22, 0x31, 0, 0, 0, 0],
    )

    receiver._handle_incoming_message(final_response)

    assert not receiver._has_solicited_response_pending()
    assert receiver._last_tester_service_id is None


def test_multiple_response_pending_frames_keep_transaction_active():
    receiver = create_active_transaction()

    pending_response = make_message(
        0x7E8,
        [0x03, 0x7F, 0x22, 0x78, 0, 0, 0, 0],
    )

    receiver._handle_incoming_message(pending_response)
    receiver._handle_incoming_message(pending_response)

    assert receiver._has_solicited_response_pending()
    assert receiver._last_tester_service_id == 0x22


def test_multiframe_response_pending_first_frame_keeps_transaction_active():
    receiver = create_active_transaction()

    # Răspuns UDS de 10 bytes:
    # 7F 22 78 11 22 33 44 55 66 77
    first_frame = make_message(
        0x7E8,
        [0x10, 0x0A, 0x7F, 0x22, 0x78, 0x11, 0x22, 0x33],
    )

    receiver._handle_incoming_message(first_frame)

    assert receiver._has_solicited_response_pending()
    assert receiver._last_tester_service_id == 0x22
