"""Analiză avansată CAN: health, semnale, cicluri, log diff și error frames."""

from collections import Counter, defaultdict, deque
from pathlib import Path
import math

import can


class CANHealthAnalyzer:
    """Scor transparent 0-100 pe baza traficului, erorilor și întârzierilor."""

    def __init__(self):
        self.total = 0
        self.errors = 0
        self.late = 0
        self.missing = 0
        self.anomalies = 0

    def observe(self, message):
        self.total += 1
        if getattr(message, "is_error_frame", False):
            self.errors += 1

    def add_late(self, count=1):
        self.late += max(0, int(count))

    def add_missing(self, count=1):
        self.missing += max(0, int(count))

    def add_anomaly(self, count=1):
        self.anomalies += max(0, int(count))

    def score(self):
        if self.total == 0:
            return None

        # Penalizările sunt normalizate la numărul de cadre observate.
        denominator = max(self.total, 1)
        error_rate = self.errors / denominator
        late_rate = self.late / denominator
        missing_rate = self.missing / denominator
        anomaly_rate = self.anomalies / denominator

        penalty = (
            min(error_rate * 500, 45)
            + min(late_rate * 100, 20)
            + min(missing_rate * 100, 25)
            + min(anomaly_rate * 50, 10)
        )
        return max(0, min(100, round(100 - penalty)))

    def snapshot(self):
        return {
            "score": self.score(),
            "total": self.total,
            "errors": self.errors,
            "late": self.late,
            "missing": self.missing,
            "anomalies": self.anomalies,
        }


class DBCMessageCycleMonitor:
    """Compară intervalele recepționate cu cycle_time definit în DBC."""

    def __init__(self, tolerance=1.5):
        self.tolerance = float(tolerance)
        self.last_seen = {}
        self.late_count = Counter()
        self.missing_count = Counter()
        self.status = {}

    def reset(self):
        self.last_seen.clear()
        self.late_count.clear()
        self.missing_count.clear()
        self.status.clear()

    def observe(self, message, database):
        if database is None or getattr(message, "is_error_frame", False):
            return None

        try:
            definition = database.get_message_by_frame_id(
                int(message.arbitration_id)
            )
        except (KeyError, ValueError):
            return None

        if definition is None:
            return None

        if bool(definition.is_extended_frame) != bool(message.is_extended_id):
            return None

        cycle_ms = getattr(definition, "cycle_time", None)
        if not cycle_ms or cycle_ms <= 0:
            return None

        key = (definition.frame_id, bool(message.is_extended_id))
        timestamp = float(message.timestamp or 0)
        previous = self.last_seen.get(key)
        self.last_seen[key] = timestamp

        if previous is None or timestamp <= previous:
            return {
                "id": definition.frame_id,
                "name": definition.name,
                "state": "INITIAL",
                "interval_ms": None,
                "expected_ms": float(cycle_ms),
                "missing": 0,
            }

        interval_ms = (timestamp - previous) * 1000
        expected_ms = float(cycle_ms)
        late = interval_ms > expected_ms * self.tolerance
        missing = max(0, math.floor(interval_ms / expected_ms) - 1)

        if late:
            self.late_count[key] += 1
        if missing:
            self.missing_count[key] += missing

        state = "LATE" if late else "OK"
        self.status[key] = state

        return {
            "id": definition.frame_id,
            "name": definition.name,
            "state": state,
            "interval_ms": round(interval_ms, 3),
            "expected_ms": expected_ms,
            "missing": missing,
        }

    def check_silent_messages(self, database, now):
        """Detectează mesaje DBC periodice care nu au mai sosit."""
        results = []
        if database is None:
            return results

        for definition in database.messages:
            cycle_ms = getattr(definition, "cycle_time", None)
            if not cycle_ms or cycle_ms <= 0:
                continue

            key = (definition.frame_id, bool(definition.is_extended_frame))
            previous = self.last_seen.get(key)
            if previous is None:
                continue

            elapsed_ms = (float(now) - previous) * 1000
            threshold = float(cycle_ms) * self.tolerance

            if elapsed_ms > threshold:
                results.append({
                    "id": definition.frame_id,
                    "name": definition.name,
                    "state": "MISSING",
                    "elapsed_ms": round(elapsed_ms, 3),
                    "expected_ms": float(cycle_ms),
                })

        return results


class SignalDashboardData:
    """Istoric independent pentru mai multe semnale DBC."""

    def __init__(self, max_points=180):
        self.max_points = int(max_points)
        self.history = defaultdict(
            lambda: deque(maxlen=self.max_points)
        )

    def add(self, frame_id, signal_name, value):
        if isinstance(value, (int, float)):
            self.history[(int(frame_id), str(signal_name))].append(
                float(value)
            )

    def get(self, frame_id, signal_name):
        return list(self.history.get((int(frame_id), str(signal_name)), ()))

    def signals(self):
        return list(self.history.keys())

    def clear(self):
        self.history.clear()


class CANLogDiff:
    """Compară două loguri ASC/BLF după ID și tipul cadrului."""

    @staticmethod
    def _read(filename):
        messages = Counter()
        total = 0

        reader = can.LogReader(str(filename))
        try:
            for msg in reader:
                total += 1
                key = (
                    int(msg.arbitration_id),
                    bool(msg.is_extended_id),
                    bool(msg.is_remote_frame),
                    bool(msg.is_error_frame),
                    bytes(msg.data),
                    int(msg.dlc),
                )
                messages[key] += 1
        finally:
            close = getattr(reader, "stop", None)
            if close:
                close()

        return messages, total

    @classmethod
    def compare(cls, file_a, file_b):
        a, total_a = cls._read(file_a)
        b, total_b = cls._read(file_b)

        only_a = a - b
        only_b = b - a

        changed = []
        ids = sorted({
            key[0] for key in only_a
        } | {
            key[0] for key in only_b
        })

        for can_id in ids:
            removed = sum(
                count for key, count in only_a.items()
                if key[0] == can_id
            )
            added = sum(
                count for key, count in only_b.items()
                if key[0] == can_id
            )
            if removed and added:
                changed.append({
                    "id": can_id,
                    "removed": removed,
                    "added": added,
                })

        return {
            "file_a": str(Path(file_a)),
            "file_b": str(Path(file_b)),
            "total_a": total_a,
            "total_b": total_b,
            "identical_frames": sum((a & b).values()),
            "only_a": sum(only_a.values()),
            "only_b": sum(only_b.values()),
            "changed_ids": changed,
            "removed_frames": [
                {"id": key[0], "extended": key[1],
                 "data": key[4].hex(" "), "count": count}
                for key, count in only_a.items()
            ],
            "added_frames": [
                {"id": key[0], "extended": key[1],
                 "data": key[4].hex(" "), "count": count}
                for key, count in only_b.items()
            ],
        }


class CANErrorFrameAnalyzer:
    """Analizează doar indicatorii raportați efectiv de python-can."""

    def __init__(self):
        self.total = 0
        self.by_id = Counter()
        self.by_channel = Counter()
        self.recent = deque(maxlen=100)

    def observe(self, message):
        if not getattr(message, "is_error_frame", False):
            return None

        self.total += 1
        can_id = int(message.arbitration_id)
        self.by_id[can_id] += 1

        channel = getattr(message, "channel", None)
        self.by_channel[str(channel)] += 1

        record = {
            "timestamp": float(message.timestamp or 0),
            "id": can_id,
            "dlc": int(message.dlc),
            "data": bytes(message.data).hex(" "),
            "channel": str(channel),
            "is_extended": bool(message.is_extended_id),
            "is_remote": bool(message.is_remote_frame),
        }
        self.recent.append(record)
        return record

    def report(self):
        return {
            "total": self.total,
            "by_id": dict(self.by_id),
            "by_channel": dict(self.by_channel),
            "recent": list(self.recent),
            "note": (
                "Tipul fizic al erorii nu poate fi dedus dacă "
                "backend-ul nu furnizează informații suplimentare."
            ),
        }
