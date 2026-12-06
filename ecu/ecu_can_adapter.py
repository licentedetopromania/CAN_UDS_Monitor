
import threading
import time

import can


class ECUCANAdapter:
    """Leagă ECU Simulator de o magistrală CAN virtuală."""

    RECOVERY_SERVICES = {
        0x11,
        0x28,
    }

    def __init__(
        self,
        simulator,
        channel="integration_test",
        tx_id=0x7E8,
        rx_id=0x7E0,
        timeout=30.0
    ):
        self.simulator = simulator
        self.channel = channel
        self.tx_id = tx_id
        self.rx_id = rx_id
        self.timeout = timeout

        self.bus = None
        self._running = threading.Event()
        self._thread = None
        self.error = None
        self._pending_roe_notification = None

    @staticmethod
    def _log(message):
        text = str(message)
        lowered = text.lower()
        error_markers = (
            "error", "failed", "failure", "invalid",
            "exception", "timed out",
            "unavailable", "no response", "too short",
            "ignored", "disabled", "not initialized",
        )
        is_timeout_error = (
            "timeout" in lowered and "timeout=" not in lowered
        )
        if is_timeout_error or any(
            marker in lowered for marker in error_markers
        ):
            print(f"[ECU CAN Adapter] {text}", flush=True)

    def start(self):
        if self._running.is_set():
            return

        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError(
                "ECU CAN Adapter: firul anterior încă rulează."
            )

        self.error = None

        try:
            self.bus = can.Bus(
                interface="virtual",
                channel=self.channel,
                receive_own_messages=False
            )

            self._running.set()

            self._thread = threading.Thread(
                target=self._run,
                daemon=True
            )

            self._thread.start()

            self._log(
                f"Started on channel={self.channel}, "
                f"RX=0x{self.rx_id:X}, TX=0x{self.tx_id:X}, "
                f"timeout={self.timeout}s"
            )

        except Exception as error:
            self.error = error
            self._running.clear()

            if self.bus is not None:
                self.bus.shutdown()
                self.bus = None

            raise

    def stop(self):
        self._running.clear()

        if self._thread is not None:
            self._thread.join(timeout=3.0)

            if self._thread.is_alive():
                raise TimeoutError(
                    "ECU CAN Adapter: firul de execuție "
                    "nu s-a oprit în intervalul de 3 secunde."
                )

        if self.bus is not None:
            self.bus.shutdown()
            self.bus = None

        self._log("Stopped.")

    def _run(self):
        try:
            while self._running.is_set():

                # Verificăm periodic evenimentele chiar dacă
                # testerul nu trimite cereri CAN.
                message = self.bus.recv(timeout=0.025)

                if message is None:
                    self._send_pending_roe_notifications()
                    continue

                if message.arbitration_id != self.rx_id:
                    self._send_pending_roe_notifications()
                    continue

                if message.is_extended_id:
                    self._send_pending_roe_notifications()
                    continue

                data = bytes(message.data)

                self._log(
                    f"Received CAN ID=0x{message.arbitration_id:X}, "
                    f"DLC={len(data)}, DATA={data.hex(' ').upper()}"
                )

                if not data:
                    self._send_pending_roe_notifications()
                    continue

                frame_type = data[0] >> 4

                if frame_type == 0x0:
                    length = data[0] & 0x0F

                    if length > 7 or length > len(data) - 1:
                        self._log("Invalid ISO-TP Single Frame.")
                        self._send_pending_roe_notifications()
                        continue

                    request = data[1:1 + length]

                elif frame_type == 0x1:
                    self._log("ISO-TP First Frame detected.")

                    request = self._receive_multi_frame(data)

                    if request is None:
                        self._log(
                            "Multi-frame reception failed or timed out."
                        )
                        self._send_pending_roe_notifications()
                        continue

                else:
                    self._log(
                        f"Ignored ISO-TP frame type: 0x{frame_type:X}"
                    )
                    self._send_pending_roe_notifications()
                    continue

                if not request:
                    self._log("Empty UDS request.")
                    self._send_pending_roe_notifications()
                    continue

                self._log(
                    f"Complete UDS request: "
                    f"{request.hex(' ').upper()}"
                )

                service_id = request[0]

                is_recovery_request = (
                    service_id in self.RECOVERY_SERVICES
                )

                if (
                    not self.simulator.rx_enabled
                    and not is_recovery_request
                ):
                    self._log("Request ignored: ECU Rx is disabled.")
                    self._send_pending_roe_notifications()
                    continue

                response = self.simulator.process_request(request)

                if response is None:
                    self._log("Simulator returned no response.")
                else:
                    response = bytes(response)

                    self._log(
                        f"UDS response: {response.hex(' ').upper()}"
                    )

                    if (
                        not self.simulator.tx_enabled
                        and not is_recovery_request
                    ):
                        self._log(
                            "Response ignored: ECU Tx is disabled."
                        )
                    else:
                        self._send_response(response)

                # Notificările sunt trimise după răspunsul normal.
                # Nu există două transmisii simultane pe același bus.
                self._send_pending_roe_notifications()

        except Exception as error:
            if self._running.is_set():
                self.error = error
                self._log(
                    f"ERROR: {type(error).__name__}: {error}"
                )

        finally:
            self._running.clear()
            bus = self.bus
            self.bus = None
            if bus is not None:
                try:
                    bus.shutdown()
                except Exception as error:
                    self._log(f"CAN bus cleanup error: {error}")

    # --------------------------------------------------
    # RESPONSE ON EVENT - ASYNCHRONOUS TRANSMISSION
    # --------------------------------------------------

    def _send_pending_roe_notifications(self):
        """Transmite notificările ROE și păstrează notificarea
        curentă dacă transmisia eșuează.
        """
        if not self._running.is_set():
            return

        if not self.simulator.tx_enabled:
            return

        getter = getattr(
            self.simulator,
            "get_pending_response_on_event",
            None
        )

        if getter is None:
            return

        for _ in range(10):
            if not self._running.is_set():
                return

            if not self.simulator.tx_enabled:
                return

            if self._pending_roe_notification is None:
                self._pending_roe_notification = getter()

            notification = self._pending_roe_notification

            if notification is None:
                return

            response = notification.get("response")

            if not response:
                self._pending_roe_notification = None
                continue

            response = bytes(response)
            event_id = notification.get("event_id", "?")
            event_type = notification.get("event_type", "unknown")

            self._log(
                f"ROE notification: event_id={event_id}, "
                f"type={event_type}, "
                f"response={response.hex(' ').upper()}"
            )

            self._send_response(response)
            self._pending_roe_notification = None

    # --------------------------------------------------
    # CAN TRANSMISSION
    # --------------------------------------------------

    def _send_frame(self, data):
        padded_data = bytes(data).ljust(8, b"\x00")

        message = can.Message(
            arbitration_id=self.tx_id,
            data=padded_data,
            is_extended_id=False
        )

        self.bus.send(message)

        self._log(
            f"Sent CAN ID=0x{self.tx_id:X}, "
            f"DATA={padded_data.hex(' ').upper()}"
        )

    # --------------------------------------------------
    # ISO-TP MULTI-FRAME REQUEST RECEPTION
    # --------------------------------------------------

    def _receive_multi_frame(self, first_frame):
        if len(first_frame) < 2:
            self._log("First Frame too short.")
            return None

        total_length = (
            ((first_frame[0] & 0x0F) << 8)
            | first_frame[1]
        )

        self._log(
            f"First Frame declares UDS length={total_length}"
        )

        if total_length <= 6 or total_length > 4095:
            self._log("Invalid First Frame length.")
            return None

        payload = bytearray(first_frame[2:])[:total_length]

        self._send_frame([0x30, 0x00, 0x00])

        self._log(
            f"Flow Control sent. Waiting up to {self.timeout}s "
            "for Consecutive Frame..."
        )

        expected_sequence = 1
        deadline = time.monotonic() + self.timeout

        while len(payload) < total_length:
            if not self._running.is_set():
                return None

            remaining_time = deadline - time.monotonic()

            if remaining_time <= 0:
                self._log(
                    f"Consecutive Frame timeout. "
                    f"Received {len(payload)}/{total_length} bytes."
                )
                return None

            message = self.bus.recv(
                timeout=min(0.1, remaining_time)
            )

            if message is None:
                continue

            data = bytes(message.data)

            self._log(
                f"Multi-frame receiver got CAN ID="
                f"0x{message.arbitration_id:X}, "
                f"DATA={data.hex(' ').upper()}"
            )

            if message.arbitration_id != self.rx_id:
                continue

            if message.is_extended_id:
                continue

            if not data or (data[0] >> 4) != 0x2:
                continue

            sequence = data[0] & 0x0F

            if sequence != expected_sequence:
                self._log(
                    f"Wrong sequence number: expected "
                    f"{expected_sequence}, received {sequence}."
                )
                return None

            payload.extend(data[1:])

            self._log(
                f"Consecutive Frame accepted. "
                f"Received {min(len(payload), total_length)}"
                f"/{total_length} bytes."
            )

            expected_sequence = (expected_sequence + 1) & 0x0F
            deadline = time.monotonic() + self.timeout

        complete_request = bytes(payload[:total_length])

        self._log(
            f"Multi-frame request assembled: "
            f"{complete_request.hex(' ').upper()}"
        )

        return complete_request

    # --------------------------------------------------
    # ISO-TP FLOW CONTROL
    # --------------------------------------------------

    def _wait_for_flow_control(self):
        deadline = time.monotonic() + self.timeout

        while self._running.is_set():
            remaining_time = deadline - time.monotonic()

            if remaining_time <= 0:
                return None

            message = self.bus.recv(
                timeout=min(0.1, remaining_time)
            )

            if message is None:
                continue

            if message.arbitration_id != self.rx_id:
                continue

            if message.is_extended_id:
                continue

            data = bytes(message.data)

            if data and (data[0] >> 4) == 0x3 and len(data) >= 3:
                return data

        return None

    # --------------------------------------------------
    # ISO-TP RESPONSE TRANSMISSION
    # --------------------------------------------------

    def _send_response(self, response):
        response = bytes(response)

        if not response:
            return

        if len(response) <= 7:
            self._log("Sending ISO-TP Single Frame response.")
            self._send_frame([len(response)] + list(response))
            return

        if len(response) > 4095:
            raise ValueError(
                "Răspunsul depășește limita ISO-TP."
            )

        length = len(response)

        first_frame = [
            0x10 | ((length >> 8) & 0x0F),
            length & 0xFF
        ] + list(response[:6])

        self._log("Sending ISO-TP First Frame response.")
        self._send_frame(first_frame)

        remaining = response[6:]
        sequence = 1

        while remaining and self._running.is_set():
            flow_control = self._wait_for_flow_control()

            if flow_control is None:
                if not self._running.is_set():
                    return

                raise TimeoutError(
                    "ECU: Flow Control timeout."
                )

            status = flow_control[0] & 0x0F

            if status == 0x02:
                raise RuntimeError(
                    "Testerul a respins transmisia."
                )

            if status == 0x01:
                continue

            if status != 0x00:
                raise RuntimeError("Flow Control invalid.")

            block_size = flow_control[1]
            st_min = self._decode_st_min(flow_control[2])
            frames_in_block = 0

            while remaining and self._running.is_set():
                chunk = remaining[:7]
                remaining = remaining[7:]

                self._send_frame(
                    [0x20 | (sequence & 0x0F)] + list(chunk)
                )

                sequence = (sequence + 1) & 0x0F
                frames_in_block += 1

                if st_min > 0 and remaining:
                    time.sleep(st_min)

                if block_size and frames_in_block >= block_size:
                    break

    @staticmethod
    def _decode_st_min(value):
        if 0x00 <= value <= 0x7F:
            return value / 1000.0

        if 0xF1 <= value <= 0xF9:
            return (value - 0xF0) / 10000.0

        return 0.0
