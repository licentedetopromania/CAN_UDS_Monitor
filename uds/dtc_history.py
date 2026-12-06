"""Persistent UDS DTC scan history and HTML reporting."""

import html
import json
import sqlite3
from datetime import datetime
from pathlib import Path


class DTCHistoryStore:
    def __init__(self, database_path=None):
        self.database_path = Path(
            database_path or (
                Path(__file__).resolve().parent.parent
                / "data" / "dtc" / "dtc_history.sqlite3"
            )
        )
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self):
        return sqlite3.connect(str(self.database_path), timeout=10)

    def _initialize(self):
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS scans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scanned_at TEXT NOT NULL,
                    vin TEXT,
                    manufacturer TEXT,
                    ecu_key TEXT NOT NULL,
                    status_mask INTEGER,
                    total INTEGER NOT NULL,
                    changes_json TEXT NOT NULL DEFAULT '[]'
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS dtcs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scan_id INTEGER NOT NULL,
                    code TEXT NOT NULL,
                    status INTEGER NOT NULL,
                    condition_text TEXT,
                    details TEXT,
                    description TEXT,
                    system TEXT,
                    component TEXT,
                    severity TEXT,
                    FOREIGN KEY(scan_id) REFERENCES scans(id)
                )
            """)
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_scans_ecu "
                "ON scans(ecu_key, id)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_dtcs_scan "
                "ON dtcs(scan_id)"
            )

    def record_scan(
        self, records, vin=None, manufacturer=None, status_mask=None,
        tx_id=None, rx_id=None
    ):
        records = list(records)
        ecu_identity = (
            str(vin or "").strip()
            or str(manufacturer or "").strip()
            or "unknown"
        )
        can_identity = (
            f"tx:{int(tx_id):X}|rx:{int(rx_id):X}"
            if tx_id is not None and rx_id is not None
            else "can:unknown"
        )
        ecu_key = f"{ecu_identity}|{can_identity}"
        now = datetime.now().astimezone().isoformat(timespec="seconds")

        with self._connect() as db:
            previous = db.execute(
                "SELECT id, status_mask FROM scans WHERE ecu_key=? "
                "ORDER BY id DESC LIMIT 1",
                (ecu_key,)
            ).fetchone()

            # Compare only scans with identical Status Masks.
            # Different masks can hide DTCs and cause false changes.
            old = {}
            if previous and previous[1] == status_mask:
                rows = db.execute(
                    "SELECT code, status FROM dtcs WHERE scan_id=?",
                    (previous[0],)
                ).fetchall()
                old = {code: status for code, status in rows}

            current = {
                str(item["code"]): int(item["status"])
                for item in records
            }

            changes = []

            # The first scan establishes the baseline and reports its
            # DTCs as NEW. Later scans are compared only when their
            # Status Masks match.
            comparison_allowed = (
                previous is None or previous[1] == status_mask
            )

            if comparison_allowed:
                for code in sorted(current.keys() - old.keys()):
                    changes.append({"type": "NEW", "code": code})
                for code in sorted(old.keys() - current.keys()):
                    changes.append({"type": "CLEARED_OR_ABSENT", "code": code})
                for code in sorted(current.keys() & old.keys()):
                    if current[code] != old[code]:
                        changes.append({
                            "type": "STATUS_CHANGED",
                            "code": code,
                            "old": old[code],
                            "new": current[code],
                        })

            cursor = db.execute("""
                INSERT INTO scans
                (scanned_at, vin, manufacturer, ecu_key,
                 status_mask, total, changes_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                now, vin, manufacturer, ecu_key,
                status_mask, len(records),
                json.dumps(changes, ensure_ascii=False)
            ))
            scan_id = cursor.lastrowid

            for item in records:
                db.execute("""
                    INSERT INTO dtcs
                    (scan_id, code, status, condition_text, details,
                     description, system, component, severity)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    scan_id,
                    str(item["code"]),
                    int(item["status"]),
                    item.get("condition", ""),
                    item.get("details", ""),
                    item.get("description", ""),
                    item.get("system", ""),
                    item.get("component", ""),
                    item.get("severity", ""),
                ))

        return changes

    def history(self, limit=50):
        with self._connect() as db:
            rows = db.execute("""
                SELECT id, scanned_at, vin, manufacturer,
                       total, changes_json
                FROM scans ORDER BY id DESC LIMIT ?
            """, (int(limit),)).fetchall()

        result = []
        for row in rows:
            try:
                changes = json.loads(row[5] or "[]")
            except (TypeError, ValueError):
                changes = []
            result.append({
                "id": row[0],
                "scanned_at": row[1],
                "vin": row[2] or "",
                "manufacturer": row[3] or "",
                "total": row[4],
                "changes": changes,
            })
        return result

    def export_html(self, destination):
        with self._connect() as db:
            scans = db.execute("""
                SELECT id, scanned_at, vin, manufacturer,
                       status_mask, total, changes_json
                FROM scans ORDER BY id DESC
            """).fetchall()

            all_dtcs = {}
            for scan in scans:
                all_dtcs[scan[0]] = db.execute("""
                    SELECT code, status, condition_text, details,
                           description, system, component, severity
                    FROM dtcs WHERE scan_id=? ORDER BY code
                """, (scan[0],)).fetchall()

        esc = lambda value: html.escape(str(value or ""))
        parts = [
            "<!doctype html><html><head><meta charset='utf-8'>",
            "<title>DTC Diagnostic History</title>",
            "<style>body{font-family:Arial,sans-serif;margin:30px}"
            "table{border-collapse:collapse;width:100%;margin:12px 0 25px}"
            "th,td{border:1px solid #ccc;padding:7px;text-align:left}"
            "th{background:#eee}h2{margin-top:30px}</style>",
            "</head><body><h1>DTC Diagnostic History</h1>",
            f"<p>Generated: {esc(datetime.now().astimezone())}</p>",
        ]

        for scan in scans:
            scan_id, date, vin, maker, mask, total, changes = scan
            parts.append(
                f"<h2>Scan #{scan_id} — {esc(date)}</h2>"
                f"<p>VIN: {esc(vin)} | Manufacturer: {esc(maker)}"
                f" | Status mask: {esc(mask)} | DTC count: {total}</p>"
            )
            try:
                change_list = json.loads(changes or "[]")
            except (TypeError, ValueError):
                change_list = []
            if change_list:
                parts.append("<p><b>Changes:</b> " + esc(
                    "; ".join(
                        f"{c.get('type')} {c.get('code')}"
                        for c in change_list
                    )
                ) + "</p>")

            parts.append(
                "<table><tr><th>Code</th><th>Status</th>"
                "<th>Condition</th><th>Details</th><th>Description</th>"
                "<th>System</th><th>Component</th><th>Severity</th></tr>"
            )
            for item in all_dtcs[scan_id]:
                parts.append("<tr>" + "".join(
                    f"<td>{esc(value)}</td>" for value in item
                ) + "</tr>")
            parts.append("</table>")

        parts.append("</body></html>")
        Path(destination).write_text(
            "\n".join(parts), encoding="utf-8"
        )
        return len(scans)
