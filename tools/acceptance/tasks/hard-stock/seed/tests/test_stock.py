import pathlib
import shutil
import subprocess
import sys

import pytest

DATA = pathlib.Path(__file__).parents[1] / "data"


@pytest.fixture
def stock(tmp_path):
    def run(*args, code=0):
        done = subprocess.run([sys.executable, "-m", "stock", "--file", str(tmp_path / "j"), *map(str, args)], capture_output=True, text=True)
        assert done.returncode == code, done.stderr
        return done.stdout
    run.file = tmp_path / "j"
    return run


def test_oldest_pieces_go_first(stock):
    stock("receive", "nut", 10, 5)
    stock("receive", "nut", 10, 7)
    stock("ship", "nut", 12)
    assert stock("show", "nut") == "nut: 8 on hand, 0 reserved, 8 available\n"
    assert stock("value") == "0.56\n"


def test_reservations(stock):
    stock("receive", "nut", 10, 5)
    stock("reserve", "nut", 6, "o1")
    stock("ship", "nut", 5, code=1)
    stock("ship", "nut", 5, "--order", "o1")
    assert stock("show", "nut") == "nut: 5 on hand, 1 reserved, 4 available\n"
    stock("count", "nut", 0, code=1)
    stock("release", "nut", "o1")
    assert stock("low", 6) == "nut 5\n"


def test_undo(stock):
    stock("receive", "nut", 10, 5)
    stock("ship", "nut", 4)
    assert stock("undo") == "undid #2\n"
    assert stock("undo") == "undid #1\n"
    stock("undo", code=1)
    assert stock("history", "nut") == "#1 receive 10 at 5 (undone)\n#2 ship 4 (undone)\n"


def test_import_is_all_or_nothing(stock, tmp_path):
    stock("receive", "nut", 10, 5)
    counts = tmp_path / "counts.csv"
    counts.write_text("counted,shelf,sku\n8,a,nut\nx,b,bolt\n")
    stock("import", counts, code=1)
    assert "10 on hand" in stock("show", "nut")
    counts.write_text("counted,shelf,sku\n8,a,nut\n3,b,bolt\n")
    stock("import", counts)
    assert stock("export") == "sku,on_hand,available,value,last_movement\nbolt,3,3,0,3\nnut,8,8,40,2\n"


def test_the_journal_in_data(stock):
    shutil.copy(DATA / "journal.jsonl", stock.file)
    shutil.copy(DATA / "journal.jsonl.snap", str(stock.file) + ".snap")
    assert stock("audit") == "ok, 14 events\n"
    assert stock("show", "bolt-m4") == "bolt-m4: 95 on hand, 20 reserved, 75 available\n"
    assert stock("export").splitlines()[1] == "bolt-m4,95,75,1420,12"
