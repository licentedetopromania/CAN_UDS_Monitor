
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
    manager.send_message.assert_called_once_with(
        arbitration_id=0x7E0,
        data=bytes([0x30, 0x00, 0x00]),
        is_extended_id=False,
    )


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


def test_response_pending_waits_for_final_positive_response():
    manager = Mock()

    manager.receive_message.side_effect = [
        make_message(data=[0x03, 0x7F, 0x22, 0x78]),
        make_message(data=[0x03, 0x62, 0xF1, 0x90]),
    ]

    handler = ISOTPHandler(
        manager,
        timeout=0.05,
        p2_star_timeout=0.2,
    )

    result = handler.receive(expected_service_id=0x22)

    assert result == bytes([0x62, 0xF1, 0x90])
    assert manager.receive_message.call_count == 2


def test_multiple_response_pending_frames_wait_for_final_response():
    manager = Mock()

    manager.receive_message.side_effect = [
        make_message(data=[0x03, 0x7F, 0x22, 0x78]),
        make_message(data=[0x03, 0x7F, 0x22, 0x78]),
        make_message(data=[0x03, 0x62, 0xF1, 0x90]),
    ]

    handler = ISOTPHandler(
        manager,
        timeout=0.05,
        p2_star_timeout=0.2,
    )

    result = handler.receive(expected_service_id=0x22)

    assert result == bytes([0x62, 0xF1, 0x90])
    assert manager.receive_message.call_count == 3


def test_response_pending_timeout_uses_p2_star():
    manager = Mock()

    pending_response = make_message(
        data=[0x03, 0x7F, 0x22, 0x78]
    )

    call_count = 0

    def receive_side_effect(*args, **kwargs):
        nonlocal call_count
        call_count += 1

        if call_count == 1:
            return pending_response

        return None

    manager.receive_message.side_effect = receive_side_effect

    handler = ISOTPHandler(
        manager,
        timeout=0.05,
        p2_star_timeout=0.05,
    )

    with pytest.raises(TimeoutError, match="răspunsului"):
        handler.receive(expected_service_id=0x22)


def test_diagnostic_session_response_updates_p2_and_p2_star():
    manager = Mock()

    manager.receive_message.return_value = make_message(
        data=[0x06, 0x50, 0x03, 0x00, 0x32, 0x01, 0xF4, 0x00]
    )

    handler = ISOTPHandler(manager)

    result = handler.receive(expected_service_id=0x10)

    assert result == bytes([
        0x50, 0x03, 0x00, 0x32, 0x01, 0xF4
    ])

    assert handler.p2_timeout == pytest.approx(0.05)
    assert handler.p2_star_timeout == pytest.approx(5.0)

def test_isotp_queues_unexpected_response_in_can_manager():
    manager = Mock()
    handler = ISOTPHandler(manager)

    response = bytes([0x62, 0xF1, 0x90])

    handler._queue_unexpected_response(response)

    manager.queue_unsolicited_uds_response.assert_called_once_with(
        response
    )




def test_isotp_queues_interleaved_unsolicited_response_and_continues():
    manager = Mock()
    manager.receive_message.side_effect = [
        make_message(data=[0x02, 0x50, 0x03]),
        make_message(data=[0x03, 0x62, 0xF1, 0x90]),
    ]

    handler = ISOTPHandler(manager, timeout=0.2)

    result = handler.receive(expected_service_id=0x22)

    assert result == bytes([0x62, 0xF1, 0x90])
    manager.queue_unsolicited_uds_response.assert_called_once_with(
        bytes([0x50, 0x03])
    )
    assert manager.receive_message.call_count == 2

def test_receive_multi_frame_uses_configured_flow_control():
    manager = Mock()

    manager.receive_message.side_effect = [
        make_message(data=[0x10, 0x0A, 1, 2, 3, 4, 5, 6]),
        make_message(data=[0x21, 7, 8, 9, 10, 0, 0, 0]),
    ]

    handler = ISOTPHandler(
        manager,
        block_size=8,
        st_min=5,
    )

    result = handler.receive()

    assert result == bytes(range(1, 11))
    manager.send_message.assert_called_once_with(
        arbitration_id=0x7E0,
        data=bytes([0x30, 0x08, 0x05]),
        is_extended_id=False,
    )


def test_receive_multi_frame_sends_flow_control_after_block():
    manager = Mock()

    manager.receive_message.side_effect = [
        make_message(data=[0x10, 25, 1, 2, 3, 4, 5, 6]),
        make_message(data=[0x21, 7, 8, 9, 10, 11, 12, 13]),
        make_message(data=[0x22, 14, 15, 16, 17, 18, 19, 20]),
        make_message(data=[0x23, 21, 22, 23, 24, 25, 0, 0]),
    ]

    handler = ISOTPHandler(manager, block_size=2, st_min=0)

    result = handler.receive()

    assert result == bytes(range(1, 26))
    assert manager.send_message.call_count == 2

    for call in manager.send_message.call_args_list:
        assert call.kwargs["data"] == bytes([0x30, 0x02, 0x00])
        assert call.kwargs["arbitration_id"] == 0x7E0



@pytest.mark.parametrize("value", [0x80, 0xF0, 0xFA, 0xFF])
def test_decode_st_min_rejects_reserved_values(value):
    with pytest.raises(ValueError, match="STmin"):
        ISOTPHandler._decode_st_min(value)


def test_iso_tp_independent_timeouts():
    manager = Mock()
    handler = ISOTPHandler(
        manager,
        timeout=1.0,
        n_bs_timeout=2.0,
        n_cr_timeout=3.0,
    )

    assert handler.timeout == 1.0
    assert handler.n_bs_timeout == 2.0
    assert handler.n_cr_timeout == 3.0


def test_iso_tp_timeout_defaults():
    manager = Mock()
    handler = ISOTPHandler(manager, timeout=1.5)

    assert handler.n_bs_timeout == 1.5
    assert handler.n_cr_timeout == 1.5


@pytest.mark.parametrize(
    "kwargs",
    [
        {"n_bs_timeout": 0},
        {"n_bs_timeout": -1},
        {"n_cr_timeout": 0},
        {"n_cr_timeout": -1},
        {"n_bs_timeout": float("nan")},
        {"n_cr_timeout": float("nan")},
        {"n_bs_timeout": float("inf")},
        {"n_cr_timeout": float("inf")},
        {"n_bs_timeout": True},
        {"n_cr_timeout": False},
    ],
)
def test_iso_tp_rejects_invalid_timeouts(kwargs):
    manager = Mock()

    with pytest.raises(ValueError):
        ISOTPHandler(manager, **kwargs)


def test_iso_tp_p2_timeout_is_independent():
    manager = Mock()
    handler = ISOTPHandler(
        manager,
        timeout=1.0,
        n_bs_timeout=2.0,
        n_cr_timeout=3.0,
        p2_timeout=4.0,
    )

    assert handler.timeout == 1.0
    assert handler.n_bs_timeout == 2.0
    assert handler.n_cr_timeout == 3.0
    assert handler.p2_timeout == 4.0


def test_iso_tp_p2_timeout_defaults_to_timeout():
    handler = ISOTPHandler(Mock(), timeout=1.5)
    assert handler.p2_timeout == 1.5


@pytest.mark.parametrize(
    "value",
    [0, -1, True, float("nan"), float("inf")],
)
def test_iso_tp_rejects_invalid_p2_timeout(value):
    with pytest.raises(ValueError, match="P2"):
        ISOTPHandler(Mock(), p2_timeout=value)


@pytest.mark.parametrize(
    "value",
    [0, -1, True, float("nan"), float("inf")],
)
def test_iso_tp_rejects_invalid_p2_star_timeout(value):
    with pytest.raises(ValueError, match="P2"):
        ISOTPHandler(Mock(), p2_star_timeout=value)


@pytest.mark.parametrize(
    "response",
    [
        bytes([0x50, 0x03, 0x00, 0x32, 0x01]),
        bytes([0x50, 0x03, 0x00, 0x32, 0x01, 0xF4, 0x00]),
    ],
)
def test_session_timing_ignores_invalid_response_length(response):
    handler = ISOTPHandler(
        Mock(),
        p2_timeout=1.0,
        p2_star_timeout=2.0,
    )

    handler._update_session_timing(response, 0x10)

    assert handler.p2_timeout == 1.0
    assert handler.p2_star_timeout == 2.0


def test_session_timing_ignores_wrong_service_id():
    handler = ISOTPHandler(
        Mock(),
        p2_timeout=1.0,
        p2_star_timeout=2.0,
    )

    response = bytes([0x50, 0x03, 0x00, 0x32, 0x01, 0xF4])
    handler._update_session_timing(response, 0x22)

    assert handler.p2_timeout == 1.0
    assert handler.p2_star_timeout == 2.0



def test_expected_subfunction_validation_for_session_control():
    assert ISOTPHandler._is_expected_response(
        bytes([0x50, 0x03, 0x00, 0x32, 0x01, 0xF4]),
        0x10,
        0x03,
    )

    assert not ISOTPHandler._is_expected_response(
        bytes([0x50, 0x02, 0x00, 0x32, 0x01, 0xF4]),
        0x10,
        0x03,
    )


def test_receive_ignores_wrong_session_subfunction():
    manager = Mock()
    wrong_response = bytes([0x50, 0x02, 0x00, 0x64, 0x00, 0xC8])
    correct_response = bytes([0x50, 0x03, 0x00, 0x32, 0x01, 0xF4])

    manager.receive_message.side_effect = [
        make_message(data=[0x06, *wrong_response, 0x00]),
        make_message(data=[0x06, *correct_response, 0x00]),
    ]

    handler = ISOTPHandler(manager, timeout=0.2)

    result = handler.receive(
        expected_service_id=0x10,
        expected_subfunction=0x03,
    )

    assert result == correct_response
    manager.queue_unsolicited_uds_response.assert_called_once_with(
        wrong_response
    )
    assert handler.p2_timeout == pytest.approx(0.05)
    assert handler.p2_star_timeout == pytest.approx(5.0)


def test_session_control_accepts_suppress_positive_response_bit():
    manager = Mock()
    response = bytes([0x50, 0x83, 0x00, 0x32, 0x01, 0xF4])

    manager.receive_message.return_value = make_message(
        data=[0x06, *response, 0x00]
    )

    handler = ISOTPHandler(manager)

    result = handler.receive(
        expected_service_id=0x10,
        expected_subfunction=0x03,
    )

    assert result == response
    assert handler.p2_timeout == pytest.approx(0.05)
    assert handler.p2_star_timeout == pytest.approx(5.0)


def test_session_timing_does_not_update_for_wrong_subfunction():
    handler = ISOTPHandler(
        Mock(),
        p2_timeout=1.0,
        p2_star_timeout=2.0,
    )

    response = bytes([0x50, 0x02, 0x00, 0x32, 0x01, 0xF4])

    handler._update_session_timing(
        response,
        0x10,
        expected_subfunction=0x03,
    )

    assert handler.p2_timeout == 1.0
    assert handler.p2_star_timeout == 2.0



def test_receive_multi_frame_sequence_number_rollover():
    manager = Mock()

    payload = bytes(range(1, 120))
    first_frame = [
        0x10, len(payload),
        *payload[:6],
    ]

    frames = [
        make_message(data=first_frame)
    ]

    offset = 6
    sequence_number = 1

    while offset < len(payload):
        chunk = payload[offset:offset + 7]
        frame = [0x20 | sequence_number, *chunk]
        frame.extend([0] * (8 - len(frame)))
        frames.append(make_message(data=frame))

        offset += len(chunk)
        sequence_number = (sequence_number + 1) & 0x0F

    manager.receive_message.side_effect = frames

    handler = ISOTPHandler(manager)
    result = handler.receive()

    assert result == payload

    sent_frames = [
        call.kwargs["data"]
        for call in manager.send_message.call_args_list
    ]

    assert sent_frames[0] == bytes([0x30, 0x00, 0x00])
    received_frame_headers = [
        frame.data[0] for frame in frames[1:]
    ]

    assert 0x2F in received_frame_headers
    assert 0x20 in received_frame_headers




def test_receive_multi_frame_rejects_short_consecutive_frame():
    manager = Mock()
    manager.receive_message.side_effect = [
        make_message(data=[0x10, 0x0A, 1, 2, 3, 4, 5, 6]),
        make_message(data=[0x21]),
    ]

    handler = ISOTPHandler(manager)

    with pytest.raises(ValueError, match="nu conține date"):
        handler.receive()
