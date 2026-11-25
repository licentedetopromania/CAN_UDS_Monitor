
import time
from collections import deque
from threading import Condition, Event, Lock

import can
from PySide6.QtCore import QThread, Signal


class CANReceiver(QThread):
    """
    Receptor CAN central.

    Responsabilități:
    - Citește cadrele CAN într-un singur thread.
    - Păstrează mesajele pentru consumatorii UDS.
    - Permite recepționarea cadrelor Flow Control de către ISOTPHandler.
    - Gestionează Flow Control automat pentru răspunsurile ECU Multi Frame.
    - Detectează notificările ROE pasive.
    - Asamblează notificările ISO-TP Multi Frame.
    """

    message_received = Signal(object)
    error_occurred = Signal(str)
    receiver_stopped = Signal()

    ECU_RESPONSE_ID = 0x7E8
    TESTER_REQUEST_ID = 0x7E0

    FLOW_CONTROL_FRAME = bytes([0x30, 0x00, 0x00])

    def __init__(self, bus, parent=None):
        super().__init__(parent)

        self.bus = bus

        self._running = Event()

        self._messages = deque(maxlen=10000)
        self._condition = Condition()

        self.automatic_flow_control = True

        self._state_lock = Lock()
        self._uds_transaction_active = False

        self._roe_notification_callback = None

        self._solicited_response_pending = False
        self._solicited_deadline = 0.0
        self._solicited_timeout = 2.0

        self._passive_assembly = None
        self._passive_timeout = 2.0

    # =========================================================
    # THREAD CONTROL
    # =========================================================

    def start(self, *args, **kwargs):
        """Activează receptorul înainte de pornirea thread-ului Qt."""

        self._running.set()

        return super().start(*args, **kwargs)

    def run(self):
        """Bucla principală de recepție CAN."""

        while self._running.is_set():

            try:
                message = self.bus.recv(timeout=0.1)

                if message is None:
                    self._expire_passive_assembly()
                    self._expire_solicited_response()
                    continue

                consumed = self._handle_incoming_message(message)

                if not consumed:

                    with self._condition:
                        self._messages.append(message)
                        self._condition.notify_all()

                    self.message_received.emit(message)

            except Exception as error:

                self.error_occurred.emit(str(error))

                time.sleep(0.05)

        with self._condition:
            self._condition.notify_all()

        self.receiver_stopped.emit()

    def stop(self, timeout=3000):
        """
        Oprește receptorul și așteaptă terminarea thread-ului.

        Returnează True dacă thread-ul s-a oprit.
        Returnează False dacă timeout-ul a expirat.
        """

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
        """Configurează callback-ul pentru notificările ROE."""

        self._roe_notification_callback = callback

    def set_uds_transaction_active(self, active):
        """
        Marchează existența unei tranzacții UDS active.

        În timpul unei tranzacții UDS, cadrele ECU sunt lăsate
        în coada normală pentru ISOTPHandler.
        """

        with self._state_lock:

            self._uds_transaction_active = bool(active)

            if not active:
                self._solicited_response_pending = False
                self._solicited_deadline = 0.0

    def _is_uds_transaction_active(self):

        with self._state_lock:
            return self._uds_transaction_active

    # =========================================================
    # SOLICITED RESPONSE TRACKING
    # =========================================================

    def _handle_tester_request(self, message):
        """Detectează o cerere transmisă de tester."""

        if message.arbitration_id != self.TESTER_REQUEST_ID:
            return

        if message.is_extended_id or not message.data:
            return

        frame_type = message.data[0] >> 4

        if frame_type not in (0, 1):
            return

        with self._state_lock:

            self._solicited_response_pending = True

            self._solicited_deadline = (
                time.monotonic() + self._solicited_timeout
            )

    def _has_solicited_response_pending(self):

        with self._state_lock:

            if (
                self._solicited_response_pending
                and time.monotonic() > self._solicited_deadline
            ):

                self._solicited_response_pending = False
                self._solicited_deadline = 0.0

            return self._solicited_response_pending

    def _complete_solicited_response(self):

        with self._state_lock:

            self._solicited_response_pending = False
            self._solicited_deadline = 0.0

    def _expire_solicited_response(self):

        with self._state_lock:

            if (
                self._solicited_response_pending
                and time.monotonic() > self._solicited_deadline
            ):

                self._solicited_response_pending = False
                self._solicited_deadline = 0.0

    # =========================================================
    # CAN MESSAGE PROCESSING
    # =========================================================

    def _handle_incoming_message(self, message):
        """
        Procesează cadrele CAN.

        True:
            Mesajul a fost consumat intern.

        False:
            Mesajul trebuie păstrat în coada normală.
        """

        # Detectăm cererile testerului.
        if message.arbitration_id == self.TESTER_REQUEST_ID:

            self._handle_tester_request(message)

            return False

        # Procesăm numai răspunsurile ECU standard.
        if (
            message.arbitration_id != self.ECU_RESPONSE_ID
            or message.is_extended_id
            or not message.data
        ):

            return False

        frame_type = message.data[0] >> 4

        # IMPORTANT:
        # Flow Control primit de la ECU trebuie păstrat în coadă.
        # ISOTPHandler._wait_for_flow_control() îl consumă.
        if frame_type == 3:
            return False

        # ECU a trimis First Frame.
        # Trimitem FC imediat, inclusiv pentru răspunsurile UDS.
        if frame_type == 1:

            self._send_automatic_flow_control()

        # Dacă există o tranzacție UDS activă, toate cadrele
        # trebuie să ajungă la ISOTPHandler.
        if self._is_uds_transaction_active():

            self._passive_assembly = None

            return False

        # Continuăm asamblarea unei notificări Multi Frame.
        if (
            self._passive_assembly is not None
            and frame_type == 2
        ):

            return self._handle_passive_consecutive_frame(message)

        # Dacă a început un mesaj nou, abandonăm asamblarea veche.
        if self._passive_assembly is not None:

            self._passive_assembly = None

        # Single Frame.
        if frame_type == 0:

            return self._handle_single_frame(message)

        # First Frame.
        if frame_type == 1:

            return self._handle_first_frame(message)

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

        # Răspuns solicitat de tester.
        if (
            self._is_uds_transaction_active()
            or self._has_solicited_response_pending()
        ):

            self._complete_solicited_response()

            return False

        payload = data[1:1 + length]

        self._queue_passive_notification(
            payload,
            source="passive_single_frame",
        )

        return True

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

        if total_length <= 6:
            return True

        if total_length > 4095:
            return True

        # Un răspuns solicitat nu trebuie asamblat aici.
        if (
            self._is_uds_transaction_active()
            or self._has_solicited_response_pending()
        ):

            return False

        self._passive_assembly = {

            "total_length": total_length,

            "payload": bytearray(data[2:]),

            "expected_sequence": 1,

            "deadline": (
                time.monotonic() + self._passive_timeout
            ),

        }

        if (
            len(self._passive_assembly["payload"])
            >= total_length
        ):

            self._finish_passive_assembly()

        return True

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

        if (
            len(assembly["payload"])
            >= assembly["total_length"]
        ):

            self._finish_passive_assembly()

        return True

    def _finish_passive_assembly(self):

        assembly = self._passive_assembly

        self._passive_assembly = None

        if assembly is None:
            return

        payload = bytes(
            assembly["payload"][
                :assembly["total_length"]
            ]
        )

        if payload:

            self._queue_passive_notification(
                payload,
                source="passive_multi_frame",
            )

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
    # MESSAGE QUEUE
    # =========================================================

    def receive_message(
        self,
        timeout=0.1,
        arbitration_id=None,
        is_extended_id=None,
        frame_types=None,
    ):
        """
        Citește primul mesaj care corespunde filtrelor.

        Mesajele care nu corespund filtrelor sunt păstrate
        în coadă și pot fi citite ulterior.
        """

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

                    # Eliminăm numai mesajul găsit.
                    # Restul mesajelor rămân în coadă.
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
