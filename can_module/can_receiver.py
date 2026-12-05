
import time
from collections import deque
from threading import Condition, Event, Lock

import can
from PySide6.QtCore import QThread, Signal


class CANReceiver(QThread):
    """Receptor CAN central pentru mesaje UDS, ISO-TP și notificări ROE."""

    message_received = Signal(object)
    error_occurred = Signal(str)
    receiver_stopped = Signal()

    ECU_RESPONSE_ID = 0x7E8
    TESTER_REQUEST_ID = 0x7E0

    FLOW_CONTROL_FRAME = bytes([0x30, 0x00, 0x00])

    def __init__(self, bus, parent=None, logger=None):
        super().__init__(parent)

        self.bus = bus
        self.logger = logger

        self._running = Event()
        self._messages = deque(maxlen=10000)
        self._condition = Condition()

        self.automatic_flow_control = True

        self._state_lock = Lock()
        self._uds_transaction_active = False

        self._roe_notification_callback = None
        self._uds_unsolicited_response_callback = None

        # Cererea testerului și fereastra de răspuns întârziat.
        self._solicited_response_pending = False
        self._solicited_deadline = 0.0
        self._solicited_timeout = 5.0
        self._last_tester_service_id = None

        # True numai dacă cererea a fost trimisă în timpul
        # unei tranzacții UDS active.
        self._solicited_request_was_transactional = False

        self._passive_assembly = None
        self._passive_timeout = 2.0

    # =========================================================
    # THREAD CONTROL
    # =========================================================

    def start(self, *args, **kwargs):
        self._running.set()
        return super().start(*args, **kwargs)

    def run(self):

        while self._running.is_set():

            try:
                message = self.bus.recv(timeout=0.1)

                if message is None:
                    self._expire_passive_assembly()
                    self._expire_solicited_response()
                    continue

                if self.logger is not None:
                    try:
                        self.logger.log_rx(message)
                    except Exception as error:
                        self.error_occurred.emit(
                            f"DataLogger RX error: {error}"
                        )

                consumed = self._handle_incoming_message(message)

                if not consumed:
                    with self._condition:
                        self._messages.append(message)
                        self._condition.notify_all()

                # CAN Monitor primește toate cadrele brute.
                self.message_received.emit(message)

            except (can.CanError, OSError) as error:
                self._running.clear()
                self.error_occurred.emit(
                    f"CAN receiver stopped after bus error: {error}"
                )
                break

            except Exception as error:
                self.error_occurred.emit(str(error))
                time.sleep(0.05)

        with self._condition:
            self._condition.notify_all()

        self.receiver_stopped.emit()

    def stop(self, timeout=3000):

        self._running.clear()

        with self._condition:
            self._condition.notify_all()

        if self.isRunning():
            self.wait(timeout)

        return not self.isRunning()

    # =========================================================
    # CALLBACKS AND TRANSACTION STATE
    # =========================================================

    def set_roe_notification_callback(self, callback):
        self._roe_notification_callback = callback

    def set_uds_unsolicited_response_callback(self, callback):
        self._uds_unsolicited_response_callback = callback

    def set_uds_transaction_active(self, active):

        with self._state_lock:
            self._uds_transaction_active = bool(active)

    def _is_uds_transaction_active(self):

        with self._state_lock:
            return self._uds_transaction_active

    # =========================================================
    # SOLICITED RESPONSE TRACKING
    # =========================================================

    def _handle_tester_request(self, message):

        if message.arbitration_id != self.TESTER_REQUEST_ID:
            return

        if message.is_extended_id or not message.data:
            return

        data = bytes(message.data)
        frame_type = data[0] >> 4

        service_id = None

        if frame_type == 0x0:
            length = data[0] & 0x0F

            if length >= 1 and len(data) >= 2:
                service_id = data[1]

        elif frame_type == 0x1:

            if len(data) >= 3:
                service_id = data[2]

        if service_id is None:
            return

        with self._state_lock:
            self._last_tester_service_id = service_id
            self._solicited_response_pending = True
            self._solicited_deadline = (
                time.monotonic() + self._solicited_timeout
            )

            # Memorăm dacă cererea a aparținut unei tranzacții.
            self._solicited_request_was_transactional = (
                self._uds_transaction_active
            )

    def _has_solicited_response_pending(self):

        with self._state_lock:

            if (
                self._solicited_response_pending
                and time.monotonic() > self._solicited_deadline
            ):
                self._clear_solicited_response_locked()

            return self._solicited_response_pending

    def _clear_solicited_response_locked(self):

        self._solicited_response_pending = False
        self._solicited_deadline = 0.0
        self._last_tester_service_id = None
        self._solicited_request_was_transactional = False

    def _complete_solicited_response(self):

        with self._state_lock:
            self._clear_solicited_response_locked()

    def _expire_solicited_response(self):

        with self._state_lock:

            if (
                self._solicited_response_pending
                and time.monotonic() > self._solicited_deadline
            ):
                self._clear_solicited_response_locked()

    def _get_matching_request_type(self, payload):
        """
        Returnează:
            None: nu există cerere corespunzătoare.
            False: cerere normală, fără tranzacție UDS activă.
            True: cerere trimisă în timpul unei tranzacții UDS.
        """

        payload = bytes(payload)

        if not payload:
            return None

        with self._state_lock:

            if not self._solicited_response_pending:
                return None

            if time.monotonic() > self._solicited_deadline:
                self._clear_solicited_response_locked()
                return None

            request_sid = self._last_tester_service_id

            if request_sid is None:
                return None

            positive_sid = (request_sid + 0x40) & 0xFF

            matches = payload[0] == positive_sid

            if (
                len(payload) >= 2
                and payload[0] == 0x7F
                and payload[1] == request_sid
            ):
                matches = True

            if not matches:
                return None

            return self._solicited_request_was_transactional

    @staticmethod
    def _is_response_pending(payload):
        """
        Identifică răspunsul UDS NRC 0x78:
        7F <Requested SID> 78
        """

        payload = bytes(payload)

        return (
            len(payload) >= 3
            and payload[0] == 0x7F
            and payload[2] == 0x78
        )

    # =========================================================
    # CAN MESSAGE PROCESSING
    # =========================================================

    def _handle_incoming_message(self, message):

        # Cererile testerului sunt păstrate în coada normală.
        if message.arbitration_id == self.TESTER_REQUEST_ID:

            self._handle_tester_request(message)

            return False

        if (
            message.arbitration_id != self.ECU_RESPONSE_ID
            or message.is_extended_id
            or not message.data
        ):
            return False

        frame_type = message.data[0] >> 4

        # Flow Control primit de la ECU trebuie să ajungă
        # la ISOTPHandler.
        if frame_type == 3:
            return False

        # Capturăm starea tranzacției pentru o decizie consecventă.
        uds_transaction_active = self._is_uds_transaction_active()

        # Flow Control automat doar pentru recepția pasivă.
        # În tranzacțiile UDS active, ISOTPHandler gestionează FC.
        if frame_type == 1 and not uds_transaction_active:
            self._send_automatic_flow_control()

        # În timpul unei tranzacții active, toate cadrele ECU
        # sunt păstrate pentru ISOTPHandler.
        if uds_transaction_active:

            self._passive_assembly = None

            if frame_type == 0:
                data = bytes(message.data)

                if len(data) >= 2:
                    length = data[0] & 0x0F

                    if 0 < length <= len(data) - 1:
                        payload = data[1:1 + length]

                        request_type = (
                            self._get_matching_request_type(payload)
                        )

                        # NRC 0x78 este intermediar.
                        # Nu închidem cererea până la răspunsul final.
                        if (
                            request_type is not None
                            and not self._is_response_pending(payload)
                        ):
                            self._complete_solicited_response()

            elif frame_type == 1:
                data = bytes(message.data)

                if len(data) >= 4:
                    payload_prefix = data[2:8]

                    request_type = (
                        self._get_matching_request_type(payload_prefix)
                    )

                    # Verificăm și prefixul First Frame.
                    # Dacă este NRC 0x78, păstrăm cererea activă.
                    if (
                        request_type is not None
                        and not self._is_response_pending(payload_prefix)
                    ):
                        self._complete_solicited_response()

            return False

        # Continuăm asamblarea unui mesaj pasiv Multi Frame.
        if (
            self._passive_assembly is not None
            and frame_type == 2
        ):
            return self._handle_passive_consecutive_frame(message)

        if self._passive_assembly is not None:
            self._passive_assembly = None

        if frame_type == 0:
            return self._handle_single_frame(message)

        if frame_type == 1:
            return self._handle_first_frame(message)

        return False

    # =========================================================
    # PASSIVE PAYLOAD CLASSIFICATION
    # =========================================================

    def _classify_passive_payload(self, payload, source):

        request_type = self._get_matching_request_type(payload)

        if request_type is None:
            self._queue_passive_notification(
                payload,
                source=source,
            )
            return True

        if request_type:
            # Cererea a fost trimisă în timpul unei tranzacții
            # active, dar răspunsul a sosit după tranzacție.
            self._queue_unsolicited_uds_response(payload)
            self._complete_solicited_response()
            return True

        # Cerere normală, fără tranzacție UDS activă.
        # Păstrăm cadrul original în coada CAN.
        self._complete_solicited_response()
        return False

    # =========================================================
    # SINGLE FRAME
    # =========================================================

    def _handle_single_frame(self, message):

        data = bytes(message.data)

        if not data:
            return True

        length = data[0] & 0x0F

        if length == 0 or length > 7:
            return True

        if len(data) < length + 1:
            return True

        payload = data[1:1 + length]

        return self._classify_passive_payload(
            payload,
            source="passive_single_frame",
        )

    # =========================================================
    # MULTI FRAME - FIRST FRAME
    # =========================================================

    def _handle_first_frame(self, message):

        data = bytes(message.data)

        if len(data) < 2:
            return True

        total_length = (
            ((data[0] & 0x0F) << 8)
            | data[1]
        )

        if total_length <= 6 or total_length > 4095:
            return True

        initial_payload = bytearray(data[2:])

        request_type = self._get_matching_request_type(
            initial_payload
        )

        if request_type is None:
            classification = "roe"
            passthrough = False

        elif request_type:
            classification = "uds"
            passthrough = False

        else:
            # Cerere normală fără tranzacție activă.
            # Toate cadrele trebuie păstrate pentru consumator.
            classification = "uds"
            passthrough = True

        self._passive_assembly = {
            "total_length": total_length,
            "payload": initial_payload,
            "expected_sequence": 1,
            "classification": classification,
            "passthrough": passthrough,
            "deadline": time.monotonic() + self._passive_timeout,
        }

        if len(initial_payload) >= total_length:
            return self._finish_passive_assembly()

        return not passthrough

    # =========================================================
    # MULTI FRAME - CONSECUTIVE FRAME
    # =========================================================

    def _handle_passive_consecutive_frame(self, message):

        assembly = self._passive_assembly

        if assembly is None:
            return False

        data = bytes(message.data)

        if len(data) < 2:
            self._passive_assembly = None
            return True

        sequence = data[0] & 0x0F

        if sequence != assembly["expected_sequence"]:
            self._passive_assembly = None
            return True

        assembly["payload"].extend(data[1:])

        assembly["expected_sequence"] = (
            (assembly["expected_sequence"] + 1) & 0x0F
        )

        assembly["deadline"] = (
            time.monotonic() + self._passive_timeout
        )

        if len(assembly["payload"]) >= assembly["total_length"]:
            return self._finish_passive_assembly()

        return not assembly["passthrough"]

    def _finish_passive_assembly(self):

        assembly = self._passive_assembly
        self._passive_assembly = None

        if assembly is None:
            return True

        payload = bytes(
            assembly["payload"][:assembly["total_length"]]
        )

        if not payload:
            return True

        # Cadru Multi Frame destinat consumatorului normal.
        if assembly["passthrough"]:
            self._complete_solicited_response()
            return False

        if assembly["classification"] == "uds":

            request_type = self._get_matching_request_type(payload)

            if request_type:
                self._queue_unsolicited_uds_response(payload)
                self._complete_solicited_response()

            elif request_type is False:
                # Cererea nu a aparținut unei tranzacții.
                # Nu clasificăm răspunsul ca ROE.
                self._complete_solicited_response()

            else:
                self._queue_passive_notification(
                    payload,
                    source="passive_multi_frame",
                )

        else:
            self._queue_passive_notification(
                payload,
                source="passive_multi_frame",
            )

        return True

    def _expire_passive_assembly(self):

        assembly = self._passive_assembly

        if assembly is None:
            return

        if time.monotonic() > assembly["deadline"]:
            self._passive_assembly = None

    # =========================================================
    # FLOW CONTROL
    # =========================================================

    def _send_automatic_flow_control(self):

        if not self.automatic_flow_control:
            return

        try:
            message = can.Message(
                arbitration_id=self.TESTER_REQUEST_ID,
                data=self.FLOW_CONTROL_FRAME,
                is_extended_id=False,
                is_fd=False,
            )

            self.bus.send(message)

        except (can.CanError, ValueError) as error:
            self.error_occurred.emit(
                f"Eroare la trimiterea Flow Control: {error}"
            )

    # =========================================================
    # ROE NOTIFICATIONS
    # =========================================================

    def _queue_passive_notification(self, payload, source):

        callback = self._roe_notification_callback

        if callback is None:
            return

        metadata = {
            "rx_id": self.ECU_RESPONSE_ID,
            "is_extended_id": False,
            "source": source,
        }

        try:
            callback(payload, metadata)

        except Exception as error:
            self.error_occurred.emit(
                f"Eroare notificare ROE: {error}"
            )

    # =========================================================
    # UNSOLICITED UDS RESPONSES
    # =========================================================

    def _queue_unsolicited_uds_response(self, payload):

        callback = self._uds_unsolicited_response_callback

        if callback is None:
            return

        metadata = {
            "rx_id": self.ECU_RESPONSE_ID,
            "is_extended_id": False,
            "source": "unsolicited_uds_response",
        }

        try:
            callback(payload, metadata)

        except Exception as error:
            self.error_occurred.emit(
                f"Eroare răspuns UDS nesolicitat: {error}"
            )

    # =========================================================
    # MESSAGE QUEUE
    # =========================================================

    def receive_message(
        self,
        timeout=0.1,
        arbitration_id=None,
        is_extended_id=None,
        frame_types=None,
    ):

        deadline = time.monotonic() + timeout

        with self._condition:

            while True:

                if (
                    not self._running.is_set()
                    and not self._messages
                ):
                    return None

                for index, message in enumerate(self._messages):

                    if (
                        arbitration_id is not None
                        and message.arbitration_id != arbitration_id
                    ):
                        continue

                    if (
                        is_extended_id is not None
                        and message.is_extended_id != is_extended_id
                    ):
                        continue

                    if frame_types is not None:

                        if not message.data:
                            continue

                        frame_type = message.data[0] >> 4

                        if frame_type not in frame_types:
                            continue

                    del self._messages[index]
                    return message

                remaining = deadline - time.monotonic()

                if remaining <= 0:
                    return None

                self._condition.wait(remaining)

    def receive_flow_control(
        self,
        timeout=0.1,
        arbitration_id=0x7E8,
        is_extended_id=False,
    ):

        deadline = time.monotonic() + timeout

        while True:

            remaining = deadline - time.monotonic()

            if remaining <= 0:
                return None

            message = self.receive_message(
                timeout=remaining,
                arbitration_id=arbitration_id,
                is_extended_id=is_extended_id,
                frame_types={3},
            )

            if message is not None:
                return message

    def clear_queue(self):

        with self._condition:
            self._messages.clear()

    def get_queue_size(self):

        with self._condition:
            return len(self._messages)
