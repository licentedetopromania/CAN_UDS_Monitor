
import time


class ISOTPHandler:
    """Implementare ISO-TP pentru CAN clasic."""

    def __init__(
        self,
        can_manager,
        tx_id=0x7E0,
        rx_id=0x7E8,
        is_extended_id=False,
        timeout=1.0,
        block_size=0,
        st_min=0,
        max_wait_frames=3,
    ):
        if timeout <= 0:
            raise ValueError("Timeout-ul trebuie să fie pozitiv.")

        if not 0 <= block_size <= 255:
            raise ValueError(
                "Block Size trebuie să fie între 0 și 255."
            )

        if not 0 <= st_min <= 255:
            raise ValueError(
                "STmin trebuie să fie între 0 și 255."
            )

        if not isinstance(max_wait_frames, int) or max_wait_frames < 0:
            raise ValueError(
                "max_wait_frames trebuie să fie un număr întreg pozitiv sau zero."
            )

        self.can_manager = can_manager
        self.tx_id = tx_id
        self.rx_id = rx_id
        self.is_extended_id = is_extended_id
        self.timeout = timeout
        self.block_size = block_size
        self.st_min = st_min
        self.max_wait_frames = max_wait_frames

        self._transaction_started = False

    def _begin_transaction(self):
        if self._transaction_started:
            return

        method = getattr(
            type(self.can_manager),
            "begin_uds_transaction",
            None,
        )

        if callable(method):
            self.can_manager.begin_uds_transaction()
            self._transaction_started = True

    def _end_transaction(self):
        if not self._transaction_started:
            return

        method = getattr(
            type(self.can_manager),
            "end_uds_transaction",
            None,
        )

        try:
            if callable(method):
                self.can_manager.end_uds_transaction()
        finally:
            self._transaction_started = False

    def send_frame(self, arbitration_id, data):
        data = bytes(data)

        if not data:
            raise ValueError("Cadrul CAN nu poate fi gol.")

        if len(data) > 8:
            raise ValueError(
                "Cadrul depășește limita de 8 octeți CAN clasic."
            )

        return self.can_manager.send_message(
            arbitration_id=arbitration_id,
            data=data,
            is_extended_id=self.is_extended_id,
        )

    def send_flow_control(self):
        data = bytes([
            0x30,
            self.block_size,
            self.st_min,
        ])

        self.send_frame(self.tx_id, data)

    @staticmethod
    def _validate_frame_length(data):
        if not data:
            raise ValueError("Cadru ISO-TP gol.")

        if len(data) > 8:
            raise ValueError(
                "Cadrul depășește limita CAN clasică de 8 octeți."
            )

    def _matches_response(self, message):
        return (
            message.arbitration_id == self.rx_id
            and message.is_extended_id == self.is_extended_id
        )

    def _receive_can_message(self, timeout, frame_types=None):
        receiver_method = getattr(
            type(self.can_manager),
            "receive_message",
            None,
        )

        if receiver_method is None or frame_types is None:
            return self.can_manager.receive_message(timeout=timeout)

        return self.can_manager.receive_message(
            timeout=timeout,
            arbitration_id=self.rx_id,
            is_extended_id=self.is_extended_id,
            frame_types=frame_types,
        )

    def _receive_flow_control_frame(self, timeout):
        manager_method = getattr(
            type(self.can_manager),
            "receive_flow_control",
            None,
        )

        if callable(manager_method):
            return self.can_manager.receive_flow_control(
                timeout=timeout,
                arbitration_id=self.rx_id,
                is_extended_id=self.is_extended_id,
            )

        return self._receive_can_message(
            timeout,
            frame_types={0x3},
        )

    def send(self, payload):
        payload = bytes(payload)

        if not payload:
            raise ValueError(
                "Mesajul ISO-TP nu poate fi gol."
            )

        if len(payload) > 4095:
            raise ValueError(
                "Mesajul depășește limita ISO-TP clasică."
            )

        self._begin_transaction()

        try:
            # Single Frame
            if len(payload) <= 7:
                frame = bytes([len(payload)]) + payload
                frame = frame.ljust(8, b"\x00")

                self.send_frame(self.tx_id, frame)
                return True

            # First Frame
            length = len(payload)

            first_frame = bytes([
                0x10 | ((length >> 8) & 0x0F),
                length & 0xFF,
            ]) + payload[:6]

            self.send_frame(self.tx_id, first_frame)

            flow_control = self._wait_for_flow_control()

            block_size = flow_control[1]
            st_min = self._decode_st_min(flow_control[2])

            remaining = payload[6:]
            sequence_number = 1
            frames_in_block = 0

            while remaining:
                chunk = remaining[:7]
                remaining = remaining[7:]

                frame = bytes([
                    0x20 | (sequence_number & 0x0F)
                ]) + chunk

                frame = frame.ljust(8, b"\x00")
                self.send_frame(self.tx_id, frame)

                sequence_number = (
                    sequence_number + 1
                ) & 0x0F

                frames_in_block += 1

                if remaining and block_size:
                    if frames_in_block >= block_size:
                        flow_control = self._wait_for_flow_control()

                        block_size = flow_control[1]
                        st_min = self._decode_st_min(
                            flow_control[2]
                        )

                        frames_in_block = 0

                if remaining and st_min > 0:
                    time.sleep(st_min)

            return True

        except Exception:
            self._end_transaction()
            raise

    def _wait_for_flow_control(self):
        deadline = time.monotonic() + self.timeout
        wait_frames = 0

        while True:
            remaining_time = deadline - time.monotonic()

            if remaining_time <= 0:
                raise TimeoutError(
                    "Nu a fost primit Flow Control valid în intervalul permis."
                )

            message = self._receive_flow_control_frame(
                timeout=min(0.05, remaining_time)
            )

            if message is None:
                continue

            if not self._matches_response(message):
                continue

            data = bytes(message.data)

            if not data:
                continue

            self._validate_frame_length(data)

            if (data[0] >> 4) != 0x3:
                continue

            if len(data) < 3:
                raise ValueError("Flow Control incomplet.")

            flow_status = data[0] & 0x0F

            if flow_status == 0x00:
                return data

            if flow_status == 0x01:
                wait_frames += 1

                if wait_frames > self.max_wait_frames:
                    raise TimeoutError(
                        "Numărul maxim de cadre Flow Control Wait a fost depășit."
                    )

                deadline = time.monotonic() + self.timeout
                continue

            if flow_status == 0x02:
                raise RuntimeError(
                    "ECU a respins transmisia ISO-TP "
                    "prin Flow Control Overflow."
                )

            raise RuntimeError(
                "Flow Control cu status necunoscut."
            )

    @staticmethod
    def _is_expected_response(response, expected_service_id):
        if not response:
            return False

        if response[0] == 0x7F:
            return (
                len(response) >= 2
                and response[1] == expected_service_id
            )

        expected_positive_sid = (
            expected_service_id + 0x40
        ) & 0xFF

        return response[0] == expected_positive_sid

    def _queue_unexpected_response(self, response):
        """
        Păstrează separat răspunsurile UDS care nu corespund
        serviciului solicitat. Nu le introduce în coada ROE.
        """

        queue_method = getattr(
            self.can_manager,
            "queue_unsolicited_uds_response",
            None,
        )

        if callable(queue_method):
            queue_method(
                response,
                metadata={
                    "rx_id": self.rx_id,
                    "is_extended_id": self.is_extended_id,
                    "source": "unsolicited_uds_response",
                },
            )

    def receive(self, expected_service_id=None):
        if expected_service_id is not None:
            if not isinstance(expected_service_id, int):
                raise TypeError(
                    "expected_service_id trebuie să fie întreg."
                )

            if not 0 <= expected_service_id <= 0xFF:
                raise ValueError(
                    "expected_service_id trebuie să fie între 0 și 255."
                )

        try:
            return self._receive_response(expected_service_id)
        finally:
            self._end_transaction()

    def _receive_response(self, expected_service_id):
        deadline = time.monotonic() + self.timeout

        while time.monotonic() < deadline:
            remaining_time = deadline - time.monotonic()

            message = self._receive_can_message(
                timeout=min(0.05, remaining_time),
                frame_types={0x0, 0x1},
            )

            if message is None:
                continue

            if not self._matches_response(message):
                continue

            data = bytes(message.data)

            if not data:
                continue

            self._validate_frame_length(data)

            frame_type = data[0] >> 4

            if frame_type == 0x0:
                length = data[0] & 0x0F

                if length == 0:
                    raise ValueError(
                        "Single Frame cu lungime zero."
                    )

                if length > 7:
                    raise ValueError(
                        "Single Frame depășește limita ISO-TP clasică."
                    )

                if length > len(data) - 1:
                    raise ValueError(
                        "Single Frame cu lungime invalidă."
                    )

                response = data[1:1 + length]

            elif frame_type == 0x1:
                response = self._receive_multi_frame(data)

            else:
                continue

            if expected_service_id is None:
                return response

            if self._is_expected_response(
                response,
                expected_service_id,
            ):
                return response

            self._queue_unexpected_response(response)

        raise TimeoutError(
            "Timeout la recepția răspunsului ISO-TP așteptat."
        )

    def _receive_multi_frame(self, first_frame):
        self._validate_frame_length(first_frame)

        if len(first_frame) != 8:
            raise ValueError(
                "First Frame ISO-TP trebuie să conțină 8 octeți."
            )

        total_length = (
            ((first_frame[0] & 0x0F) << 8)
            | first_frame[1]
        )

        if total_length <= 6:
            raise ValueError(
                "Lungime invalidă pentru First Frame."
            )

        payload = bytearray(first_frame[2:8])
        payload = payload[:total_length]

        # CANReceiver trimite automat Flow Control.

        expected_sequence = 1

        while len(payload) < total_length:
            deadline = time.monotonic() + self.timeout
            message = None

            while time.monotonic() < deadline:
                remaining_time = deadline - time.monotonic()

                candidate = self._receive_can_message(
                    timeout=min(0.05, remaining_time),
                    frame_types={0x2},
                )

                if candidate is None:
                    continue

                if not self._matches_response(candidate):
                    continue

                candidate_data = bytes(candidate.data)

                if not candidate_data:
                    continue

                self._validate_frame_length(candidate_data)

                if (candidate_data[0] >> 4) == 0x2:
                    message = candidate_data
                    break

            if message is None:
                raise TimeoutError(
                    "Timeout la Consecutive Frame."
                )

            if len(message) < 2:
                raise ValueError(
                    "Consecutive Frame incomplet."
                )

            sequence = message[0] & 0x0F

            if sequence != expected_sequence:
                raise ValueError(
                    "Sequence Number ISO-TP invalid."
                )

            payload.extend(message[1:])
            expected_sequence = (
                expected_sequence + 1
            ) & 0x0F

        return bytes(payload[:total_length])

    @staticmethod
    def _decode_st_min(value):
        if 0x00 <= value <= 0x7F:
            return value / 1000.0

        if 0xF1 <= value <= 0xF9:
            return (value - 0xF0) / 10000.0

        return 0.0
