from storage.data_logger import DataLogger

import threading
import time
from collections import deque

import can


class CANManager:
    """Gestionează conexiunea CAN și cozile de mesaje și notificări."""

    def __init__(self):
        self.data_logger = DataLogger()
        self.bus = None
        self.connected = False
        self.interface = None
        self.channel = None
        self.bitrate = None
        self.can_fd_enabled = False
        self.receiver = None
        self._connection_config = None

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
            self.bitrate = None
            self.can_fd_enabled = False
            self.connected = True
            return True

        except (can.CanError, ValueError) as error:
            self.bus = None
            self.connected = False
            self.interface = None
            self.channel = None

            print(f"Eroare conectare CAN: {error}")
            return False

    def connect_hardware(
        self,
        interface,
        channel,
        bitrate=500000,
        **kwargs
    ):
        """Connect hardware through the selected python-can backend."""

        interface = str(interface).strip().lower()

        requested_config = {
            "interface": interface,
            "channel": str(channel),
            "bitrate": int(bitrate) if bitrate is not None else None,
            **kwargs,
        }

        if self.connected:
            if self._connection_config == requested_config:
                return True

            raise RuntimeError(
                "Disconnect the current CAN bus before changing configuration."
            )

        if interface not in can.VALID_INTERFACES:
            raise ValueError(
                f"Unsupported python-can backend: {interface}"
            )

        if interface == "virtual":
            raise ValueError(
                "Use connect_virtual() for Virtual CAN."
            )

        if not channel and interface not in (
            "udp_multicast",
        ):
            raise ValueError(
                "CAN channel or device identifier is required."
            )

        bus_options = dict(kwargs)

        # Accept options specific to each python-can backend.
        backend_options = bus_options.pop("backend_options", None)
        if backend_options is not None:
            if not isinstance(backend_options, dict):
                raise TypeError("backend_options must be a dictionary")
            bus_options.update(backend_options)

        bus_options["interface"] = interface
        bus_options.setdefault("channel", channel)

        # SocketCAN bitrate is configured by the operating system.
        if interface == "socketcan":
            bus_options.pop("bitrate", None)
        elif bitrate is not None:
            bus_options.setdefault("bitrate", int(bitrate))

        try:
            self.bus = can.Bus(**bus_options)

            self.interface = interface
            self.channel = channel
            self.bitrate = (
                int(bitrate)
                if bitrate is not None and interface != "socketcan"
                else None
            )
            self.can_fd_enabled = bool(bus_options.get("fd", False))
            self._connection_config = requested_config
            self.connected = True

            return True

        except Exception as error:
            if self.bus is not None:
                try:
                    self.bus.shutdown()
                except Exception:
                    pass

            self.bus = None
            self.connected = False
            self.interface = None
            self.channel = None
            self.bitrate = None
            self.can_fd_enabled = False
            self._connection_config = None

            print(
                f"CAN hardware connection failed "
                f"({interface}): {error}"
            )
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
        # Nu obținem _uds_transaction_lock aici:
        # acesta este deja deținut pe durata tranzacției UDS.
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

        try:
            self._uds_transaction_active = True

            if self.receiver is not None:
                setter = getattr(
                    self.receiver,
                    "set_uds_transaction_active",
                    None,
                )

                if callable(setter):
                    setter(True)

        except Exception:
            self._uds_transaction_active = False

            try:
                if self.receiver is not None:
                    setter = getattr(
                        self.receiver,
                        "set_uds_transaction_active",
                        None,
                    )

                    if callable(setter):
                        setter(False)
            except Exception:
                pass
            finally:
                self._uds_transaction_lock.release()

            raise

    def end_uds_transaction(self):
        """Marchează sfârșitul tranzacției UDS active."""

        if not self._uds_transaction_active:
            return

        self._uds_transaction_active = False

        try:
            if self.receiver is not None:
                setter = getattr(
                    self.receiver,
                    "set_uds_transaction_active",
                    None,
                )

                if callable(setter):
                    setter(False)

        finally:
            if self._uds_transaction_lock.locked():
                self._uds_transaction_lock.release()

    def disconnect(self, timeout=6.0, receiver_timeout=3.0):
        """Close CAN safely after the active UDS transaction finishes."""

        if timeout is not None:
            if (
                isinstance(timeout, bool)
                or not isinstance(timeout, (int, float))
                or timeout < 0
            ):
                raise ValueError(
                    "Disconnect timeout must be a non-negative number."
                )

            acquired = self._uds_transaction_lock.acquire(
                timeout=float(timeout)
            )
        else:
            self._uds_transaction_lock.acquire()
            acquired = True

        if not acquired:
            raise RuntimeError(
                "Cannot disconnect while a UDS transaction is active. "
                "Wait for the request to finish and try again."
            )

        if (
            isinstance(receiver_timeout, bool)
            or not isinstance(receiver_timeout, (int, float))
            or receiver_timeout < 0
        ):
            self._uds_transaction_lock.release()
            raise ValueError(
                "Receiver timeout must be a non-negative number."
            )

        try:
            self._uds_transaction_active = False
            receiver = self.receiver

            if receiver is not None:
                setter = getattr(
                    receiver,
                    "set_uds_transaction_active",
                    None,
                )
                if callable(setter):
                    setter(False)

                stop = getattr(receiver, "stop", None)
                if callable(stop):
                    stop_timeout = int(float(receiver_timeout) * 1000)
                    stopped = stop(timeout=stop_timeout)

                    if stopped is False:
                        raise RuntimeError(
                            "CAN receiver did not stop. "
                            "The CAN bus remains connected."
                        )

            bus = self.bus

            try:
                if bus is not None:
                    bus.shutdown()
            finally:
                # Resetăm starea chiar dacă shutdown() ridică o excepție.
                self.receiver = None
                self.bus = None
                self.connected = False
                self.interface = None
                self.channel = None
                self.bitrate = None
                self.can_fd_enabled = False
                self._connection_config = None

        finally:
            self._uds_transaction_lock.release()

    def send_message(
        self,
        arbitration_id,
        data,
        is_extended_id=False,
        is_fd=False,
    ):
        if not self.connected or self.bus is None:
            raise RuntimeError(
                "Magistrala CAN nu este conectată."
            )

        if not isinstance(data, (bytes, bytearray)):
            raise TypeError(
                "Datele CAN trebuie să fie bytes."
            )

        if is_fd and not self.can_fd_enabled:
            raise ValueError(
                "CAN-FD is not enabled for this connection."
            )

        max_data_length = 64 if is_fd else 8
        if len(data) > max_data_length:
            raise ValueError(
                f"{'CAN-FD' if is_fd else 'Classic CAN'} "
                f"allows maximum {max_data_length} data bytes."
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
            is_fd=is_fd,
        )

        self.bus.send(message)
        self.data_logger.log_tx(message)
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

        max_dlc = 64 if message.is_fd else 8
        if message.dlc < 0 or message.dlc > max_dlc:
            return False

        if len(message.data) != message.dlc:
            return False

        return True
