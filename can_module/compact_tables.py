"""Functie comuna pentru dimensionarea compacta a tabelelor Qt."""

from PySide6.QtCore import Qt


MIN_TABLE_HEIGHT = 64
MAX_TABLE_HEIGHT = 240


def fit_compact_table(table, max_height=MAX_TABLE_HEIGHT,
                      min_height=MIN_TABLE_HEIGHT, row_height=None):
    """Adapteaza inaltimea tabelului la continut, cu scroll automat."""
    if table is None:
        return

    # Nu recalculam dimensiunile tabelelor in timpul CAN playback.
    parent = table
    while parent is not None:
        advanced = getattr(parent, "advanced_panel", None)
        if advanced is not None and getattr(
            advanced, "playback_active", False
        ):
            return
        parent = (
            parent.parentWidget()
            if hasattr(parent, "parentWidget")
            else None
        )

    table.setVerticalScrollBarPolicy(
        Qt.ScrollBarPolicy.ScrollBarAsNeeded
    )

    if row_height is not None:
        table.verticalHeader().setDefaultSectionSize(row_height)

    header = table.horizontalHeader()
    header_height = header.height()
    if header_height <= 0:
        header_height = header.sizeHint().height()

    rows_height = sum(
        table.rowHeight(row)
        for row in range(table.rowCount())
    )

    desired = (
        header_height
        + rows_height
        + 2 * table.frameWidth()
        + 12
    )
    target = max(min_height, min(max_height, desired))

    if table.height() != target:
        table.setFixedHeight(target)
