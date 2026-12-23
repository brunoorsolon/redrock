from decimal import Decimal

from ledger import load, totals

HEADER = "supplier,invoice,date,amount\n"


def test_totals_per_month(tmp_path):
    (tmp_path / "a.csv").write_text(HEADER + "Acme,A-1,2026-01-31,10.00\nAcme,A-2,2026-02-01,5.50\nBolt,B-1,2026-01-02,1.25\n")
    assert totals(load(tmp_path), "2026-01") == {"Acme": Decimal("10.00"), "Bolt": Decimal("1.25")}


def test_resent_invoices_and_trailers_do_not_count(tmp_path):
    (tmp_path / "a.csv").write_text(HEADER + "Acme,A-1,2026-01-31,10.00\nEND,1 rows,,\n")
    (tmp_path / "b.csv").write_text(HEADER + "Acme,A-1,2026-01-31,10.00\nAcme,A-2,2026-01-31,2.00\nEND,2 rows,,\n")
    assert totals(load(tmp_path), "2026-01") == {"Acme": Decimal("12.00")}
