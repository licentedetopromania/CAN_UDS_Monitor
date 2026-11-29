import threading
import time
from collections import deque


class DataLogger:
    """Thread-safe CAN traffic logger."""

    def __init__(self, max_entries=100000):
        if not isinstance(max_entries, int) or max_entries <= 0:
            raise ValueError("max_entries must be a positive integer")

        self._entries = deque(maxlen=max_entries)
        self._lock = threading.RLock()

    def log_message(self, message, direction):
        direction = str(direction).upper()

        if direction not in ("TX", "RX"):
            raise ValueError("Direction must be TX or RX")

        entry = {
            "timestamp": float(
                getattr(message, "timestamp", 0.0) or time.time()
            ),
            "direction": direction,
            "arbitration_id": int(message.arbitration_id),
            "is_extended_id": bool(message.is_extended_id),
            "is_error_frame": bool(
                getattr(message, "is_error_frame", False)
            ),
            "is_remote_frame": bool(
                getattr(message, "is_remote_frame", False)
            ),
            "is_fd": bool(getattr(message, "is_fd", False)),
            "dlc": int(message.dlc),
            "data": bytes(message.data).hex(" ").upper(),
        }

        with self._lock:
            self._entries.append(entry)

        return entry.copy()

    def log_tx(self, message):
        return self.log_message(message, "TX")

    def log_rx(self, message):
        return self.log_message(message, "RX")

    def get_messages(self):
        with self._lock:
            return [entry.copy() for entry in self._entries]

    def get_count(self):
        with self._lock:
            return len(self._entries)

    def clear(self):
        with self._lock:
            self._entries.clear()
