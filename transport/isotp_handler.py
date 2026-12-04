
import time
import math


class ISOTPHandler:
    """Gestionează transportul ISO-TP peste CAN."""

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
        p2_star_timeout=5.0,
        n_bs_timeout=None,
        n_cr_timeout=None,
        p2_timeout=None,
        max_response_time=None,
    ):
        if timeout <= 0:
            raise ValueError("Timeout-ul trebuie să fie pozitiv.")

        if (
            isinstance(p2_star_timeout, bool)
            or not isinstance(p2_star_timeout, (int, float))
            or not math.isfinite(p2_star_timeout)
            or p2_star_timeout <= 0
        ):
            raise ValueError(
                "P2* timeout trebuie să fie un număr finit pozitiv."
            )

        if not isinstance(block_size, int) or not 0 <= block_size <= 255:
            raise ValueError("Block Size trebuie să fie între 0 și 255.")

        if not isinstance(st_min, int) or not 0 <= st_min <= 255:
            raise ValueError("STmin trebuie să fie între 0 și 255.")

        if not isinstance(max_wait_frames, int) or max_wait_frames < 0:
            raise ValueError("max_wait_frames trebuie să fie >= 0.")

        self.can_manager = can_manager
        self.tx_id = tx_id
        self.rx_id = rx_id
        self.is_extended_id = is_extended_id

        # Timeout ISO-TP pentru Flow Control și Consecutive Frames.
        self.timeout = timeout

        self.n_bs_timeout = timeout if n_bs_timeout is None else n_bs_timeout
        self.n_cr_timeout = timeout if n_cr_timeout is None else n_cr_timeout

        for name, value in (
            ("N_Bs", self.n_bs_timeout),
            ("N_Cr", self.n_cr_timeout),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError(
                    f"Timeout-ul {name} trebuie să fie un număr finit pozitiv."
                )

        # Temporizări UDS.
        self.p2_timeout = timeout if p2_timeout is None else p2_timeout

        if (
            isinstance(self.p2_timeout, bool)
            or not isinstance(self.p2_timeout, (int, float))
            or not math.isfinite(self.p2_timeout)
            or self.p2_timeout <= 0
        ):
            raise ValueError("P2 timeout trebuie să fie un număr finit pozitiv.")

        self.p2_star_timeout = p2_star_timeout

        if max_response_time is not None and (
            isinstance(max_response_time, bool)
            or not isinstance(max_response_time, (int, float))
            or not math.isfinite(max_response_time)
            or max_response_time <= 0
        ):
            raise ValueError(
                "Limita totală de răspuns trebuie să fie pozitivă."
            )

        self.max_response_time = max_response_time

        self.block_size = block_size
        self.st_min = st_min
        self.max_wait_frames = max_wait_frames

        self._transaction_started = False

    # ---------------------------------------------------------
    # Gestionarea tranzacției UDS
    # ---------------------------------------------------------

    def _begin_transaction(self):
        if self._transaction_started:
            return

        begin = getattr(
            type(self.can_manager),
            "begin_uds_transaction",
            None,
        )

        if begin is not None:
            self.can_manager.begin_uds_transaction()

        self._transaction_started = True

    def _end_transaction(self):
        if not self._transaction_started:
            return

        end = getattr(
            type(self.can_manager),
            "end_uds_transaction",
            None,
        )

        if end is not None:
            self.can_manager.end_uds_transaction()

        self._transaction_started = False

    # ---------------------------------------------------------
    # Validări și transmitere CAN
    # ---------------------------------------------------------

    @staticmethod
    def _validate_frame_length(data):
        if not data:
            raise ValueError("Cadrul CAN nu poate fi gol.")

        if len(data) > 8:
            raise ValueError("Cadrul CAN depășește 8 bytes.")

    def send_frame(self, data):
        data = bytes(data)
        self._validate_frame_length(data)

        self.can_manager.send_message(
            arbitration_id=self.tx_id,
            data=data,
            is_extended_id=self.is_extended_id,
        )

    def send_flow_control(self):
        frame = bytes([
            0x30,
            self.block_size,
            self.st_min,
        ])
        self.send_frame(frame)

    # ---------------------------------------------------------
    # Recepție CAN
    # ---------------------------------------------------------

    def _matches_response(self, message):
        return (
            message.arbitration_id == self.rx_id
            and message.is_extended_id == self.is_extended_id
        )

    def _receive_can_message(self, timeout=None, frame_types=None):
        if timeout is None:
            timeout = self.timeout

        return self.can_manager.receive_message(
            timeout=timeout,
            arbitration_id=self.rx_id,
            is_extended_id=self.is_extended_id,
            frame_types=frame_types,
        )

    def _receive_flow_control_frame(self, timeout=None):
        if timeout is None:
            timeout = self.timeout

        # Verificăm metoda pe clasa reală, nu pe instanță.
        # Astfel evităm metodele fictive create automat de Mock.
        receive_flow_control = getattr(
            type(self.can_manager),
            "receive_flow_control",
            None,
        )

        if receive_flow_control is not None:
            return self.can_manager.receive_flow_control(
                timeout=timeout,
                arbitration_id=self.rx_id,
                is_extended_id=self.is_extended_id,
            )

        return self._receive_can_message(
            timeout=timeout,
            frame_types={0x3},
        )

    # ---------------------------------------------------------
    # STmin
    # ---------------------------------------------------------

    @staticmethod
    def _decode_st_min(value):
        value = int(value)

        if 0x00 <= value <= 0x7F:
            return value / 1000.0

        if 0xF1 <= value <= 0xF9:
            return (value - 0xF0) / 10000.0

        raise ValueError(
            f"Valoare STmin rezervată sau invalidă: 0x{value:02X}"
        )

    # ---------------------------------------------------------
    # Transmitere ISO-TP
    # ---------------------------------------------------------

    def send(self, payload):
        payload = bytes(payload)

        if not payload:
            raise ValueError("Payload-ul ISO-TP nu poate fi gol.")

        if len(payload) > 4095:
            raise ValueError(
                "Payload-ul ISO-TP depășește limita de 4095 bytes."
            )

        self._begin_transaction()

        try:
            # Single Frame
            if len(payload) <= 7:
                frame = bytes([len(payload)]) + payload
                frame += bytes(8 - len(frame))
                self.send_frame(frame)
                return True

            # First Frame
            length = len(payload)

            first_frame = bytes([
                0x10 | ((length >> 8) & 0x0F),
                length & 0xFF,
            ]) + payload[:6]

            self.send_frame(first_frame)

            offset = 6
            sequence_number = 1

            # Primul Flow Control este obligatoriu.
            flow_control = self._wait_for_flow_control()

            block_size = flow_control[1]
            st_min_delay = self._decode_st_min(flow_control[2])
            sent_in_block = 0

            while offset < length:
                # BS=0: toate cadrele pot fi trimise fără
                # solicitarea unui alt Flow Control.
                if (
                    block_size != 0
                    and sent_in_block >= block_size
                ):
                    flow_control = self._wait_for_flow_control()

                    block_size = flow_control[1]
                    st_min_delay = self._decode_st_min(
                        flow_control[2]
                    )
                    sent_in_block = 0

                chunk = payload[offset:offset + 7]

                consecutive_frame = bytes([
                    0x20 | (sequence_number & 0x0F)
                ]) + chunk

                consecutive_frame += bytes(
                    8 - len(consecutive_frame)
                )

                if st_min_delay > 0:
                    time.sleep(st_min_delay)

                self.send_frame(consecutive_frame)

                offset += len(chunk)
                sequence_number = (sequence_number + 1) & 0x0F
                sent_in_block += 1

            return True

        except Exception:
            self._end_transaction()
            raise

    def _wait_for_flow_control(self):
        deadline = time.monotonic() + self.n_bs_timeout
        wait_frames = 0

        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()

            message = self._receive_flow_control_frame(timeout=remaining)

            if message is None:
                continue

            if not self._matches_response(message):
                continue

            data = bytes(message.data)
            self._validate_frame_length(data)

            if (data[0] >> 4) != 0x3:
                continue

            if len(data) < 3:
                raise ValueError(
                    "Cadrul Flow Control este incomplet."
                )

            flow_status = data[0] & 0x0F

            # CTS
            if flow_status == 0x0:
                return data

            # WAIT
            if flow_status == 0x1:
                wait_frames += 1

                if wait_frames > self.max_wait_frames:
                    raise TimeoutError(
                        "A fost depășit numărul maxim de Flow Control WAIT."
                    )

                continue

            # OVERFLOW
            if flow_status == 0x2:
                raise RuntimeError(
                    "Transmiterea ISO-TP a fost respinsă de ECU (Overflow)."
                )

            raise RuntimeError(
                "Flow Control cu status necunoscut."
            )

        raise TimeoutError(
            "Timeout la așteptarea cadrului Flow Control."
        )

    # ---------------------------------------------------------
    # Validarea răspunsurilor UDS
    # ---------------------------------------------------------

    @staticmethod
    def _is_expected_response(
        response,
        expected_service_id,
        expected_subfunction=None,
    ):
        response = bytes(response)

        if not response:
            return False

        # Răspuns negativ: 7F <SID solicitat> <NRC>
        if response[0] == 0x7F:
            return (
                len(response) >= 2
                and response[1] == expected_service_id
            )

        # Răspuns pozitiv: SID solicitat + 0x40
        if response[0] != expected_service_id + 0x40:
            return False

        if expected_subfunction is not None:
            return (
                len(response) >= 2
                and (response[1] & 0x7F) == expected_subfunction
            )

        return True

    @staticmethod
    def _is_response_pending(response, expected_service_id):
        response = bytes(response)

        return (
            len(response) >= 3
            and response[0] == 0x7F
            and response[1] == expected_service_id
            and response[2] == 0x78
        )

    def _update_session_timing(
        self, response, expected_service_id, expected_subfunction=None
    ):
        """
        Actualizează P2 și P2* din răspunsul Diagnostic Session Control.

        P2 este exprimat în milisecunde.
        P2* este exprimat în unități de 10 milisecunde.
        """
        response = bytes(response)

        if expected_service_id != 0x10:
            return

        if len(response) != 6 or response[0] != 0x50:
            return

        if (
            expected_subfunction is not None
            and (response[1] & 0x7F) != expected_subfunction
        ):
            return

        p2_ms = int.from_bytes(response[2:4], "big")
        p2_star_units = int.from_bytes(response[4:6], "big")

        if p2_ms > 0:
            self.p2_timeout = p2_ms / 1000.0

        if p2_star_units > 0:
            self.p2_star_timeout = p2_star_units / 100.0

    def _queue_unexpected_response(self, response):
        queue_method = getattr(
            self.can_manager,
            "queue_unsolicited_uds_response",
            None,
        )

        if callable(queue_method):
            queue_method(bytes(response))

    # ---------------------------------------------------------
    # Recepție ISO-TP
    # ---------------------------------------------------------

    def receive(self, expected_service_id=None, expected_subfunction=None):
        if expected_service_id is not None:
            if not isinstance(expected_service_id, int):
                raise ValueError(
                    "Service ID trebuie să fie un număr întreg."
                )

            if not 0 <= expected_service_id <= 0xFF:
                raise ValueError(
                    "Service ID trebuie să fie între 0 și 255."
                )

        if expected_subfunction is not None:
            if (
                not isinstance(expected_subfunction, int)
                or isinstance(expected_subfunction, bool)
                or not 0 <= expected_subfunction <= 0x7F
            ):
                raise ValueError(
                    "Subfuncția așteptată trebuie să fie între 0 și 127."
                )

            if expected_service_id != 0x10:
                raise ValueError(
                    "Subfuncția așteptată este suportată aici doar pentru SID 0x10."
                )

        try:
            return self._receive_response(
                expected_service_id,
                expected_subfunction,
            )
        finally:
            self._end_transaction()

    def _receive_response(self, expected_service_id, expected_subfunction=None):
        receiver = getattr(self.can_manager, "receiver", None)

        start_time = time.monotonic()
        overall_deadline = (
            start_time + self.max_response_time
            if self.max_response_time is not None
            else None
        )
        deadline = start_time + self.p2_timeout

        while True:
            now = time.monotonic()

            if now >= deadline:
                break

            if overall_deadline is not None and now >= overall_deadline:
                break

            remaining_time = deadline - now
            if overall_deadline is not None:
                remaining_time = min(
                    remaining_time,
                    overall_deadline - now,
                )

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

            # Single Frame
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

            # First Frame
            elif frame_type == 0x1:
                response = self._receive_multi_frame(
                    data, overall_deadline=overall_deadline
                )

            else:
                continue

            if expected_service_id is None:
                return response

            if not self._is_expected_response(
                response,
                expected_service_id,
                expected_subfunction,
            ):
                self._queue_unexpected_response(response)
                continue

            # NRC 0x78: ECU încă procesează cererea.
            if self._is_response_pending(
                response,
                expected_service_id,
            ):
                print(
                    "[ISOTP] Response Pending primit pentru SID",
                    hex(expected_service_id),
                    "- se așteaptă răspunsul final.",
                    flush=True,
                )

                deadline = (
                    time.monotonic() + self.p2_star_timeout
                )
                continue

            # Actualizare P2/P2* după Diagnostic Session Control.
            self._update_session_timing(
                response,
                expected_service_id,
                expected_subfunction,
            )

            return response

        raise TimeoutError(
            "Timeout la recepția răspunsului ISO-TP așteptat."
        )

    def _receive_multi_frame(self, first_frame, overall_deadline=None):
        first_frame = bytes(first_frame)
        self._validate_frame_length(first_frame)

        if (first_frame[0] >> 4) != 0x1:
            raise ValueError(
                "Cadrul primit nu este First Frame."
            )

        total_length = (
            ((first_frame[0] & 0x0F) << 8)
            | first_frame[1]
        )

        if total_length <= 6:
            raise ValueError(
                "Lungimea First Frame este invalidă."
            )

        if total_length > 4095:
            raise ValueError(
                "Lungimea mesajului depășește limita ISO-TP."
            )

        response = bytearray(first_frame[2:8])
        expected_sequence_number = 1
        received_in_block = 0

        # Acordăm permisiunea inițială de transmitere.
        self.send_flow_control()

        while len(response) < total_length:
            deadline = time.monotonic() + self.n_cr_timeout
            if overall_deadline is not None:
                deadline = min(deadline, overall_deadline)

            message = None

            while time.monotonic() < deadline:
                remaining = deadline - time.monotonic()

                message = self._receive_can_message(
                    timeout=min(0.05, remaining),
                    frame_types={0x2},
                )

                if message is None:
                    continue

                if not self._matches_response(message):
                    message = None
                    continue

                break

            if message is None:
                raise TimeoutError(
                    "Timeout la recepția Consecutive Frame."
                )

            data = bytes(message.data)
            self._validate_frame_length(data)

            if len(data) < 2:
                raise ValueError(
                    "Cadrul Consecutive Frame nu conține date."
                )

            if (data[0] >> 4) != 0x2:
                continue

            sequence_number = data[0] & 0x0F

            if sequence_number != expected_sequence_number:
                raise ValueError(
                    "Sequence Number invalid în Consecutive Frame."
                )

            response.extend(data[1:8])

            expected_sequence_number = (
                expected_sequence_number + 1
            ) & 0x0F

            received_in_block += 1

            # BS=0 înseamnă bloc nelimitat.
            if (
                self.block_size > 0
                and received_in_block >= self.block_size
                and len(response) < total_length
            ):
                self.send_flow_control()
                received_in_block = 0

        return bytes(response[:total_length])
