from decimal import Decimal

import pytest

from shop import load_us


def test_us_export(tmp_path):
    path = tmp_path / "us.csv"
    path.write_text("Order,Weight (kg),Amount (USD)\nUS-1,2.500,49.90\n")
    assert load_us(path) == [{"order": "US-1", "weight": Decimal("2.5"), "amount": Decimal("49.90")}]


def test_text_is_refused(tmp_path):
    path = tmp_path / "us.csv"
    path.write_text("Order,Weight (kg),Amount (USD)\nUS-1,heavy,49.90\n")
    with pytest.raises(ValueError):
        load_us(path)
