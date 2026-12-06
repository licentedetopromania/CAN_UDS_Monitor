import json
import sqlite3

from uds.dtc_history import DTCHistoryStore


def record(code, status):
    return {"code": code, "status": status}


def test_first_scan_records_new_codes(tmp_path):
    store = DTCHistoryStore(tmp_path / "history.sqlite3")

    changes = store.record_scan(
        [record("P0100", 1)],
        vin="TESTVIN",
        status_mask=0xFF,
    )

    assert changes == [
        {"type": "NEW", "code": "P0100"}
    ]


def test_same_mask_compares_scans(tmp_path):
    store = DTCHistoryStore(tmp_path / "history.sqlite3")

    store.record_scan(
        [record("P0100", 1), record("P0200", 2)],
        vin="TESTVIN",
        status_mask=0xFF,
    )

    changes = store.record_scan(
        [record("P0100", 4), record("P0300", 1)],
        vin="TESTVIN",
        status_mask=0xFF,
    )

    assert changes == [
        {"type": "NEW", "code": "P0300"},
        {"type": "CLEARED_OR_ABSENT", "code": "P0200"},
        {
            "type": "STATUS_CHANGED",
            "code": "P0100",
            "old": 1,
            "new": 4,
        },
    ]


def test_different_masks_do_not_generate_changes(tmp_path):
    database = tmp_path / "history.sqlite3"
    store = DTCHistoryStore(database)

    store.record_scan(
        [record("P0100", 1)],
        vin="TESTVIN",
        status_mask=0x01,
    )

    changes = store.record_scan(
        [record("P0200", 1)],
        vin="TESTVIN",
        status_mask=0x02,
    )

    assert changes == []

    with sqlite3.connect(database) as db:
        scans = db.execute(
            "SELECT status_mask, total, changes_json "
            "FROM scans ORDER BY id"
        ).fetchall()

    assert len(scans) == 2
    assert scans[0][0] == 0x01
    assert scans[1][0] == 0x02
    assert json.loads(scans[1][2]) == []


def test_comparison_resumes_with_matching_mask(tmp_path):
    store = DTCHistoryStore(tmp_path / "history.sqlite3")

    store.record_scan(
        [record("P0100", 1)],
        vin="TESTVIN",
        status_mask=0x01,
    )

    store.record_scan(
        [record("P0200", 1)],
        vin="TESTVIN",
        status_mask=0x02,
    )

    changes = store.record_scan(
        [record("P0200", 4)],
        vin="TESTVIN",
        status_mask=0x02,
    )

    assert changes == [
        {
            "type": "STATUS_CHANGED",
            "code": "P0200",
            "old": 1,
            "new": 4,
        }
    ]
