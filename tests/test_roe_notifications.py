
import time

from can_module.can_manager import CANManager
from can_module.can_receiver import CANReceiver


def create_can_receiver(channel):
    manager = CANManager()
    assert manager.connect_virtual(channel)

    receiver = CANReceiver(manager.bus)
    manager.set_receiver(receiver)
    receiver.start()

    return manager, receiver


def cleanup_can_receiver(manager, receiver):
    if receiver.isRunning():
        receiver.stop()

    manager.set_receiver(None)
    manager.disconnect()


def test_roe_single_frame_notification():
    manager, receiver = create_can_receiver(
        "roe_single_frame_test"
    )

    try:
        payload = bytes([
            0x62, 0xF1, 0x90, 0x11, 0x22
        ])

        frame = bytes([len(payload)]) + payload

        manager.send_message(
            arbitration_id=0x7E8,
            data=frame
        )

        notification = manager.receive_roe_notification(
            timeout=1.0
        )

        assert notification is not None
        assert notification["payload"] == payload
        assert notification["metadata"]["source"] == (
            "passive_single_frame"
        )

    finally:
        cleanup_can_receiver(manager, receiver)


def test_roe_multi_frame_notification():
    manager, receiver = create_can_receiver(
        "roe_multi_frame_test"
    )

    try:
        payload = bytes([
            0x62, 0xF1, 0x90, 0x11, 0x22, 0x33,
            0x44, 0x55, 0x66, 0x77, 0x88, 0x99,
            0xAA
        ])

        first_frame = bytes([
            0x10, len(payload)
        ]) + payload[:6]

        consecutive_frame = bytes([
            0x21
        ]) + payload[6:]

        manager.send_message(
            arbitration_id=0x7E8,
            data=first_frame
        )

        time.sleep(0.1)

        manager.send_message(
            arbitration_id=0x7E8,
            data=consecutive_frame
        )

        notification = manager.receive_roe_notification(
            timeout=1.0
        )

        assert notification is not None
        assert notification["payload"] == payload
        assert notification["metadata"]["source"] == (
            "passive_multi_frame"
        )

    finally:
        cleanup_can_receiver(manager, receiver)


def test_normal_uds_response_is_not_roe_notification():
    manager, receiver = create_can_receiver(
        "roe_normal_response_test"
    )

    try:
        request = bytes([0x02, 0x10, 0x01])
        response = bytes([0x02, 0x50, 0x01])

        manager.send_message(
            arbitration_id=0x7E0,
            data=request
        )

        time.sleep(0.1)

        manager.send_message(
            arbitration_id=0x7E8,
            data=response
        )

        received = receiver.receive_message(
            timeout=1.0,
            arbitration_id=0x7E8
        )

        assert received is not None
        assert bytes(received.data[:3]) == response

        notification = manager.receive_roe_notification(
            timeout=0
        )

        assert notification is None

    finally:
        cleanup_can_receiver(manager, receiver)


def test_multiple_roe_notifications_are_preserved():
    manager, receiver = create_can_receiver(
        "roe_multiple_notifications_test"
    )

    try:
        payloads = [
            bytes([0x62, 0xF1, 0x90]),
            bytes([0x62, 0xF4, 0x0C]),
            bytes([0x62, 0xF4, 0x05])
        ]

        for payload in payloads:
            frame = bytes([len(payload)]) + payload

            manager.send_message(
                arbitration_id=0x7E8,
                data=frame
            )

            time.sleep(0.05)

        notifications = []

        for _ in payloads:
            notification = manager.receive_roe_notification(
                timeout=1.0
            )

            assert notification is not None
            notifications.append(notification["payload"])

        assert notifications == payloads
        assert manager.get_roe_notification_count() == 0

    finally:
        cleanup_can_receiver(manager, receiver)


def test_roe_notification_metadata_contains_source():
    manager, receiver = create_can_receiver(
        "roe_metadata_test"
    )

    try:
        payload = bytes([0x62, 0xF1, 0x90])

        manager.send_message(
            arbitration_id=0x7E8,
            data=bytes([len(payload)]) + payload
        )

        notification = manager.receive_roe_notification(
            timeout=1.0
        )

        assert notification is not None

        metadata = notification["metadata"]

        assert metadata["rx_id"] == 0x7E8
        assert metadata["is_extended_id"] is False
        assert metadata["source"] == "passive_single_frame"

    finally:
        cleanup_can_receiver(manager, receiver)
