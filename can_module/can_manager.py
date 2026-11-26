
import threading
import time
from collections import deque

import can


class CANManager:
    """Gestionează conexiunea CAN și cozile de mesaje și notificări."""

    def __init__(self):
        self.bus = None
        self.connected = False
        self.interface = None
        self.channel = None
        self.receiver = None

        # Coada notificărilor ROE.
        self._roe_notifications = deque(maxlen=1000)
        self._roe_condition = threading.Condition()

        # Coada răspunsurilor UDS nesolicitate.
        self._uds_unsolicited_responses = deque(maxlen=1000)
        self._uds_unsolicited_condition = threading.Condition()

        # Permite o singură tranzacție UDS activă la un moment dat.
        self._uds_transaction_lock = threading.Lock()
        self._uds_transaction_active = False

    def connect_virtual(self, channel="can_test"):
        if self.connected:
            return True

        try:
            self.bus = can.Bus(
                interface="virtual",
                channel=channel,
                receive_own_messages=True,
            )

            self.interface = "virtual"
            self.channel = channel
            self.connected = True
            return True

        except (can.CanError, ValueError) as error:
            self.bus = None
            self.connected = False
            self.interface = None
            self.channel = None

            print(f"Eroare conectare CAN: {error}")
            return False

    def set_receiver(self, receiver):
        """Asociază receptorul central și callback-urile notificărilor."""

        self.receiver = receiver

        if receiver is not None:

            # Callback pentru notificările ROE.
            callback_setter = getattr(
                receiver,
                "set_roe_notification_callback",
                None,
            )

            if callable(callback_setter):
                callback_setter(self.queue_roe_notification)

            # Callback separat pentru răspunsurile UDS nesolicitate.
            uds_callback_setter = getattr(
                receiver,
                "set_uds_unsolicited_response_callback",
                None,
            )

            if callable(uds_callback_setter):
                uds_callback_setter(
                    self.queue_unsolicited_uds_response
                )

            # Sincronizarea stării tranzacției UDS.
            transaction_setter = getattr(
                receiver,
                "set_uds_transaction_active",
                None,
            )

            if callable(transaction_setter):
                transaction_setter(
                    self._uds_transaction_active
                )

    @property
    def automatic_flow_control(self):
        return bool(
            self.receiver is not None
            and getattr(
                self.receiver,
                "automatic_flow_control",
                False,
            )
        )

    @property
    def uds_transaction_active(self):
        with self._uds_transaction_lock:
            return self._uds_transaction_active

    def begin_uds_transaction(self):
        """
        Marchează începutul unei cereri UDS.

        Nu permite două tranzacții simultane, deoarece acestea ar
        concura pentru aceleași cadre CAN.
        """

        if not self._uds_transaction_lock.acquire(blocking=False):
            raise RuntimeError(
                "Există deja o tranzacție UDS activă."
            )

        self._uds_transaction_active = True

        if self.receiver is not None:
            setter = getattr(
                self.receiver,
                "set_uds_transaction_active",
                None,
            )

            if callable(setter):
                setter(True)

    def end_uds_transaction(self):
        """Marchează sfârșitul tranzacției UDS active."""

        if not self._uds_transaction_active:
            return

        self._uds_transaction_active = False

        if self.receiver is not None:
            setter = getattr(
                self.receiver,
                "set_uds_transaction_active",
                None,
            )

            if callable(setter):
                setter(False)

        if self._uds_transaction_lock.locked():
            self._uds_transaction_lock.release()

    def disconnect(self):
        self.end_uds_transaction()
        self.receiver = None

        if self.bus is not None:
            self.bus.shutdown()

        self.bus = None
        self.connected = False
        self.interface = None
        self.channel = None

    def send_message(
        self,
        arbitration_id,
        data,
        is_extended_id=False,
    ):
        if not self.connected or self.bus is None:
            raise RuntimeError(
                "Magistrala CAN nu este conectată."
            )

        if not isinstance(data, (bytes, bytearray)):
            raise TypeError(
                "Datele CAN trebuie să fie bytes."
            )

        if len(data) > 8:
            raise ValueError(
                "CAN clasic permite maximum 8 bytes."
            )

        if not isinstance(arbitration_id, int):
            raise TypeError(
                "CAN ID trebuie să fie număr întreg."
            )

        max_id = (
            0x1FFFFFFF
            if is_extended_id
            else 0x7FF
        )

        if not 0 <= arbitration_id <= max_id:
            raise ValueError(
                "CAN ID invalid pentru formatul selectat."
            )

        message = can.Message(
            arbitration_id=arbitration_id,
            data=data,
            is_extended_id=is_extended_id,
            is_fd=False,
        )

        self.bus.send(message)
        return message

    def receive_message(
        self,
        timeout=0.1,
        arbitration_id=None,
        is_extended_id=None,
        frame_types=None,
    ):
        if not self.connected:
            return None

        if self.receiver is None:
            raise RuntimeError(
                "Receptorul central CAN nu este configurat."
            )

        return self.receiver.receive_message(
            timeout=timeout,
            arbitration_id=arbitration_id,
            is_extended_id=is_extended_id,
            frame_types=frame_types,
        )

    def receive_flow_control(
        self,
        timeout=0.1,
        arbitration_id=0x7E8,
        is_extended_id=False,
    ):
        if not self.connected:
            return None

        if self.receiver is None:
            raise RuntimeError(
                "Receptorul central CAN nu este configurat."
            )

        return self.receiver.receive_flow_control(
            timeout=timeout,
            arbitration_id=arbitration_id,
            is_extended_id=is_extended_id,
        )

    # ---------------------------------------------------------
    # UDS Response On Event - notification queue
    # ---------------------------------------------------------

    def queue_roe_notification(self, payload, metadata=None):
        payload = bytes(payload)

        if not payload:
            raise ValueError(
                "Notificarea ROE nu poate fi goală."
            )

        notification = {
            "payload": payload,
            "metadata": metadata,
            "timestamp": time.time(),
        }

        with self._roe_condition:
            self._roe_notifications.append(notification)
            self._roe_condition.notify_all()

        return notification

    def receive_roe_notification(self, timeout=0):
        if timeout < 0:
            raise ValueError(
                "Timeout-ul nu poate fi negativ."
            )

        deadline = time.monotonic() + timeout

        with self._roe_condition:
            while not self._roe_notifications:
                if timeout == 0:
                    return None

                remaining = deadline - time.monotonic()

                if remaining <= 0:
                    return None

                self._roe_condition.wait(remaining)

            return self._roe_notifications.popleft()

    def get_pending_roe_notifications(self):
        with self._roe_condition:
            return list(self._roe_notifications)

    def get_roe_notification_count(self):
        with self._roe_condition:
            return len(self._roe_notifications)

    def clear_roe_notifications(self):
        with self._roe_condition:
            self._roe_notifications.clear()

    # ---------------------------------------------------------
    # UDS - unsolicited response queue
    # ---------------------------------------------------------

    def queue_unsolicited_uds_response(self, payload, metadata=None):
        """
        Adaugă un răspuns UDS care nu corespunde tranzacției active.

        Aceste mesaje sunt păstrate separat de notificările ROE.
        """

        payload = bytes(payload)

        if not payload:
            raise ValueError(
                "Răspunsul UDS nesolicitat nu poate fi gol."
            )

        response = {
            "payload": payload,
            "metadata": metadata,
            "timestamp": time.time(),
        }

        with self._uds_unsolicited_condition:
            self._uds_unsolicited_responses.append(response)
            self._uds_unsolicited_condition.notify_all()

        return response

    def receive_unsolicited_uds_response(self, timeout=0):
        """Preia următorul răspuns UDS nesolicitat."""

        if timeout < 0:
            raise ValueError(
                "Timeout-ul nu poate fi negativ."
            )

        deadline = time.monotonic() + timeout

        with self._uds_unsolicited_condition:
            while not self._uds_unsolicited_responses:
                if timeout == 0:
                    return None

                remaining = deadline - time.monotonic()

                if remaining <= 0:
                    return None

                self._uds_unsolicited_condition.wait(remaining)

            return self._uds_unsolicited_responses.popleft()

    def get_pending_unsolicited_uds_responses(self):
        """Returnează o copie a răspunsurilor UDS nesolicitate."""

        with self._uds_unsolicited_condition:
            return list(self._uds_unsolicited_responses)

    def get_unsolicited_uds_response_count(self):
        with self._uds_unsolicited_condition:
            return len(self._uds_unsolicited_responses)

    def clear_unsolicited_uds_responses(self):
        with self._uds_unsolicited_condition:
            self._uds_unsolicited_responses.clear()

    # ---------------------------------------------------------
    # CAN frame validation
    # ---------------------------------------------------------

    def validate_frame(self, message):
        if not isinstance(message, can.Message):
            return False

        if message.is_extended_id:
            if not 0 <= message.arbitration_id <= 0x1FFFFFFF:
                return False
        else:
            if not 0 <= message.arbitration_id <= 0x7FF:
                return False

        if message.dlc < 0 or message.dlc > 8:
            return False

        if len(message.data) != message.dlc:
            return False

        return True
