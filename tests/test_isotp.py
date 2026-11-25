
from unittest.mock import Mock

import pytest

from transport.isotp_handler import ISOTPHandler


def make_message(arbitration_id=0x7E8, data=b"", is_extended_id=False):
    return Mock(
        arbitration_id=arbitration_id,
        is_extended_id=is_extended_id,
        data=bytes(data),
    )


def test_send_single_frame():
    manager = Mock()
    manager.connected = True

    handler = ISOTPHandler(manager)

    handler.send([0x02, 0x10, 0x01])

    manager.send_message.assert_called_once_with(
        arbitration_id=0x7E0,
        data=bytes([3, 0x02, 0x10, 0x01, 0, 0, 0, 0]),
        is_extended_id=False,
    )


def test_receive_single_frame():
    manager = Mock()
    manager.receive_message.return_value = make_message(
        data=[3, 0x50, 0x01, 0x00]
    )

    handler = ISOTPHandler(manager)

    result = handler.receive()

    assert result == bytes([0x50, 0x01, 0x00])


def test_send_rejects_empty_payload():
    manager = Mock()
    handler = ISOTPHandler(manager)

    with pytest.raises(ValueError):
        handler.send([])


def test_send_rejects_payload_over_limit():
    manager = Mock()
    handler = ISOTPHandler(manager)

    with pytest.raises(ValueError):
        handler.send(bytes(4096))


def test_send_multi_frame():
    manager = Mock()
    manager.receive_message.return_value = make_message(
        data=[0x30, 0x00, 0x00]
    )

    handler = ISOTPHandler(manager)

    payload = bytes(range(20))
    result = handler.send(payload)

    assert result is True
    assert manager.send_message.call_count == 3

    sent_frames = [
        call.kwargs["data"]
        for call in manager.send_message.call_args_list
    ]

    assert sent_frames[0][0] == 0x10
    assert sent_frames[1][0] == 0x21
    assert sent_frames[2][0] == 0x22


def test_receive_multi_frame():
    manager = Mock()

    manager.receive_message.side_effect = [
        make_message(
            data=[0x10, 0x0A, 1, 2, 3, 4, 5, 6]
        ),
        make_message(
            data=[0x21, 7, 8, 9, 10, 0, 0, 0]
        ),
    ]

    handler = ISOTPHandler(manager)

    result = handler.receive()

    assert result == bytes(range(1, 11))

    # Flow Control este gestionat de CANReceiver,
    # nu de ISOTPHandler.
    manager.send_message.assert_not_called()


def test_send_multi_frame_flow_control_timeout():
    manager = Mock()
    manager.receive_message.return_value = None

    handler = ISOTPHandler(manager, timeout=0.05)

    with pytest.raises(TimeoutError, match="Flow Control"):
        handler.send(bytes(range(20)))


def test_send_multi_frame_flow_control_overflow():
    manager = Mock()
    manager.receive_message.return_value = make_message(
        data=[0x32, 0x00, 0x00]
    )

    handler = ISOTPHandler(manager)

    with pytest.raises(RuntimeError, match="respins"):
        handler.send(bytes(range(20)))


def test_send_multi_frame_invalid_flow_control_status():
    manager = Mock()
    manager.receive_message.return_value = make_message(
        data=[0x33, 0x00, 0x00]
    )

    handler = ISOTPHandler(manager)

    with pytest.raises(RuntimeError, match="necunoscut"):
        handler.send(bytes(range(20)))


def test_send_multi_frame_ignores_wrong_can_id():
    manager = Mock()

    manager.receive_message.side_effect = [
        make_message(
            arbitration_id=0x123,
            data=[0x30, 0x00, 0x00]
        ),
        make_message(
            data=[0x30, 0x00, 0x00]
        ),
    ]

    handler = ISOTPHandler(manager)

    assert handler.send(bytes(range(20))) is True

    assert manager.receive_message.call_count == 2


def test_receive_multi_frame_rejects_invalid_sequence_number():
    manager = Mock()

    manager.receive_message.side_effect = [
        make_message(
            data=[0x10, 0x0A, 1, 2, 3, 4, 5, 6]
        ),
        make_message(
            data=[0x22, 7, 8, 9, 10, 0, 0, 0]
        ),
    ]

    handler = ISOTPHandler(manager)

    with pytest.raises(ValueError, match="Sequence Number"):
        handler.receive()


def test_receive_multi_frame_consecutive_frame_timeout():
    manager = Mock()

    manager.receive_message.side_effect = (
        lambda *args, **kwargs: (
            make_message(
                data=[0x10, 0x0A, 1, 2, 3, 4, 5, 6]
            )
            if manager.receive_message.call_count == 1
            else None
        )
    )

    handler = ISOTPHandler(manager, timeout=0.05)

    with pytest.raises(TimeoutError, match="Consecutive Frame"):
        handler.receive()


@pytest.mark.parametrize(
    "value, expected",
    [
        (0x00, 0.0),
        (0x01, 0.001),
        (0x05, 0.005),
        (0x7F, 0.127),
        (0xF1, 0.0001),
        (0xF5, 0.0005),
        (0xF9, 0.0009),
        (0x80, 0.0),
        (0xF0, 0.0),
        (0xFA, 0.0),
    ],
)
def test_decode_st_min(value, expected):
    result = ISOTPHandler._decode_st_min(value)

    assert result == pytest.approx(expected)


def test_send_multi_frame_respects_block_size():
    manager = Mock()

    manager.receive_message.side_effect = [
        make_message(data=[0x30, 0x01, 0x00]),
        make_message(data=[0x30, 0x01, 0x00]),
    ]

    handler = ISOTPHandler(manager)

    payload = bytes(range(20))

    assert handler.send(payload) is True

    assert manager.send_message.call_count == 3
    assert manager.receive_message.call_count == 2

    sent_frames = [
        call.kwargs["data"]
        for call in manager.send_message.call_args_list
    ]

    assert sent_frames[0][0] == 0x10
    assert sent_frames[1][0] == 0x21
    assert sent_frames[2][0] == 0x22


def test_send_multi_frame_flow_control_wait_then_continue():
    manager = Mock()

    manager.receive_message.side_effect = [
        make_message(data=[0x31, 0x00, 0x00]),
        make_message(data=[0x30, 0x00, 0x00]),
    ]

    handler = ISOTPHandler(
        manager,
        timeout=0.5,
        max_wait_frames=3,
    )

    payload = bytes(range(20))

    assert handler.send(payload) is True

    assert manager.receive_message.call_count == 2
    assert manager.send_message.call_count == 3


def test_send_multi_frame_flow_control_wait_limit_exceeded():
    manager = Mock()

    manager.receive_message.side_effect = [
        make_message(data=[0x31, 0x00, 0x00]),
        make_message(data=[0x31, 0x00, 0x00]),
        make_message(data=[0x31, 0x00, 0x00]),
    ]

    handler = ISOTPHandler(
        manager,
        timeout=0.5,
        max_wait_frames=2,
    )

    with pytest.raises(TimeoutError, match="maxim"):
        handler.send(bytes(range(20)))

    assert manager.send_message.call_count == 1
    assert manager.receive_message.call_count == 3
