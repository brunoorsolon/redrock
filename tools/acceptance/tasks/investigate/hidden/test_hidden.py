import json, os, pathlib, sys
from decimal import Decimal
WORK = pathlib.Path(os.environ["WORK"]); sys.path.insert(0, str(WORK))
import pytest
from ledger import load, totals
TOTALS = json.loads((pathlib.Path(__file__).parent / "totals.json").read_text())
HEADER = "supplier,invoice,date,amount\n"

@pytest.mark.parametrize("month", TOTALS)
def test_every_month_of_the_exports(month):
    assert totals(load(WORK / "data"), month) == {s: Decimal(v) for s, v in TOTALS[month].items()}

def test_day_first_dates_in_another_export(tmp_path):
    (tmp_path / "x.csv").write_text(HEADER + "Zenith,Z-1,03/04/2026,10.00\nZenith,Z-2,17/03/2026,1.00\nZenith,Z-3,2026-04-05,0.50\nEND,3 rows,,\n")
    assert totals(load(tmp_path), "2026-04") == {"Zenith": Decimal("10.50")}
    assert totals(load(tmp_path), "2026-03") == {"Zenith": Decimal("1.00")}

def test_an_invoice_resent_in_the_other_format_counts_once(tmp_path):
    (tmp_path / "a.csv").write_text(HEADER + "Zenith,Z-1,2026-04-03,10.00\n")
    (tmp_path / "b.csv").write_text(HEADER + "Zenith,Z-1,03/04/2026,10.00\nEND,1 rows,,\n")
    assert totals(load(tmp_path), "2026-04") == {"Zenith": Decimal("10.00")}
