"""Centralized serialization for UDS requests."""

from threading import Lock
from contextlib import contextmanager


class UDSTransactionManager:
    """
    Serializes requests issued through one UDSManager instance.

    CANManager provides the second arbitration level shared by
    all UDSManager instances using the same CAN connection.
    """

    def __init__(self):
        self._lock = Lock()

    @contextmanager
    def transaction(self):
        with self._lock:
            yield

