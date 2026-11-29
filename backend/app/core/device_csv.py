"""Encode a bounded batch of device inventory rows for spreadsheet consumers."""

import csv
from collections.abc import Iterable
from io import StringIO


def encode_rows(rows: Iterable[Iterable[object]]) -> str:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    for row in rows:
        writer.writerow(
            "'" + cell if isinstance(cell, str) and cell.startswith(("=", "+", "-", "@", "\t", "\r")) else cell for cell in row
        )
    return buffer.getvalue()
