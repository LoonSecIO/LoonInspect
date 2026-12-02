import csv
from io import StringIO

import pytest

from app.core.device_csv import encode_rows


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_spreadsheet_formula_prefix_is_neutralised_after_csv_decoding(prefix):
    value = prefix + 'inventory,"value"\r\nnext line'
    encoded = encode_rows([[value, 'Mac, "North"', None]])
    assert list(csv.reader(StringIO(encoded, newline=""))) == [["'" + value, 'Mac, "North"', ""]]
