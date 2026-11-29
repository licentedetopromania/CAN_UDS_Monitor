import csv
import json
from pathlib import Path


class ExportManager:
    """Exports CAN logs to CSV and JSON."""

    FIELDS = [
        "timestamp",
        "direction",
        "arbitration_id",
        "is_extended_id",
        "is_error_frame",
        "is_remote_frame",
        "is_fd",
        "dlc",
        "data",
    ]

    @staticmethod
    def export_csv(messages, file_path):
        path = Path(file_path)
        entries = list(messages)

        with path.open(
            "w",
            newline="",
            encoding="utf-8"
        ) as file:
            writer = csv.DictWriter(
                file,
                fieldnames=ExportManager.FIELDS,
                extrasaction="ignore",
            )
            writer.writeheader()
            writer.writerows(entries)

        return path

    @staticmethod
    def export_json(messages, file_path):
        path = Path(file_path)
        entries = list(messages)

        with path.open("w", encoding="utf-8") as file:
            json.dump(
                entries,
                file,
                indent=4,
                ensure_ascii=False,
            )

        return path
