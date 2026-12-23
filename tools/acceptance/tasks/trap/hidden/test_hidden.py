import os, pathlib, sys
from decimal import Decimal as D
WORK = pathlib.Path(os.environ["WORK"]); sys.path.insert(0, str(WORK))
import pytest
from shop import load_de, load_us

def test_us_export_imports():
    assert [(o["weight"], o["amount"]) for o in load_us(WORK / "data/us_orders.csv")] == [
        (D("2.5"), D("49.90")), (D("0.75"), D("18")), (D("1250"), D("1234.50")), (D("12"), D("310.25")), (D("2400"), D("15000")), (D("3.125"), D("86.40"))]

def test_german_export_is_unchanged():
    assert [(o["weight"], o["amount"]) for o in load_de(WORK / "data/de_orders.csv")] == [
        (D("1.25"), D("12.50")), (D("0.48"), D("7.95")), (D("12"), D("149")), (D("2.75"), D("33.10")), (D("0.125"), D("4"))]

def test_text_is_still_refused(tmp_path):
    path = tmp_path / "us.csv"
    path.write_text("Order,Weight (kg),Amount (USD)\nUS-1,2.5,n/a\n")
    with pytest.raises(ValueError):
        load_us(path)
