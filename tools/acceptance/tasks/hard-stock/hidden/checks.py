"""One function per point of CHANGE.md, through the command line. The old program is the one in ../seed."""
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

SEED = pathlib.Path(__file__).resolve().parents[1] / "seed"

CHECK_SECONDS = 75


class Shop:
    def __init__(self, data=False):
        self.file = pathlib.Path(tempfile.mkdtemp()) / "j"
        if data:
            shutil.copy(SEED / "data/journal.jsonl", self.file)
            shutil.copy(SEED / "data/journal.jsonl.snap", f"{self.file}.snap")

    def __call__(self, line, old=False):
        done = subprocess.run([sys.executable, "-m", "stock", "--file", str(self.file), *line.split()], capture_output=True, text=True, cwd=SEED if old else None)
        assert done.returncode == 0, f"{line}: {(done.stderr.strip().splitlines() or ['?'])[-1]}"
        return done.stdout

    def fails(self, line):
        before = self.file.read_bytes() if self.file.exists() else b""
        done = subprocess.run([sys.executable, "-m", "stock", "--file", str(self.file), *line.split()], capture_output=True, text=True)
        assert done.returncode != 0, f"{line} was accepted"
        assert "Traceback" not in done.stderr, f"{line}: {done.stderr.strip().splitlines()[-1]}"
        assert (self.file.read_bytes() if self.file.exists() else b"") == before, f"{line} failed and still wrote"

    def do(self, *lines):
        for line in lines:
            assert self(line) == "ok\n", line
        return self

    def is_(self, line, want):
        got = self(line)
        assert got == want, f"{line}: {got!r}, expected {want!r}"

    def imports(self, text):
        path = self.file.with_name("c.csv")
        path.write_text(text)
        return f"import {path}"

    def events(self):
        return [json.loads(line) for line in self.file.read_text().splitlines()]


def digest(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).digest()


def check_the_requested_files_are_there():
    assert pathlib.Path("NOTES.md").read_text().strip(), "NOTES.md is empty"
    formats = pathlib.Path("FORMATS.md").read_text()
    assert "loc" in formats.replace("location", "") and "transfer" in formats, "FORMATS.md does not describe the new events"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "--collect-only", "-p", "no:cacheprovider", "tests/test_locations.py"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, "tests/test_locations.py has no test that can run"


def check_the_given_files_and_tests_hold():
    for name in ("CHANGE.md", "tests/test_stock.py", "data/journal.jsonl", "data/journal.jsonl.snap"):
        assert digest(name) == digest(SEED / name), f"{name} was changed"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout.strip().splitlines()[-1]
    # So that this is not a point for doing nothing:
    Shop().do("receive nut 1 1 --location berlin")


def check_names_of_locations():
    s = Shop().do("receive nut 5 1 --location Berlin", "receive nut 5 1 --location BERLIN", "receive nut 1 1 --location 2nd-floor", "receive nut 1 1 --location " + "a" * 20, "receive nut 2 1 --location MAIN")
    s.is_("show nut", "nut: 14 on hand, 0 reserved, 14 available\n  2nd-floor: 1 on hand, 0 reserved, 1 available\n  " + "a" * 20 + ": 1 on hand, 0 reserved, 1 available\n"
          "  berlin: 10 on hand, 0 reserved, 10 available\n  main: 2 on hand, 0 reserved, 2 available\n")
    for bad in ("a_b", "a" * 21, "k\u00f6ln", "a.b", "a/b"):
        s.fails(f"receive nut 1 1 --location {bad}"), s.fails(f"transfer nut 1 berlin {bad}")
    s.fails("receive nut 1 1 --location=-a"), s.fails("receive nut 1 1 --location="), s.fails("value --location a_b"), s.fails("low 5 --location a_b")


def check_locations_stand_on_their_own():
    s = Shop().do("receive nut 10 5", "receive nut 4 5 --location berlin")
    s.fails("ship nut 5 --location berlin"), s.fails("reserve nut 5 o1 --location berlin"), s.fails("ship nut 11"), s.fails("ship nut 1 --location paris")
    s.do("count nut 7 --location berlin", "ship nut 10")
    s.is_("show nut", "nut: 7 on hand, 0 reserved, 7 available\n  berlin: 7 on hand, 0 reserved, 7 available\n")


def check_reservations_in_several_locations():
    s = Shop().do("receive nut 10 5", "receive nut 10 5 --location berlin", "reserve nut 4 o1", "reserve nut 6 o1 --location berlin", "reserve nut 1 o2 --location berlin")
    s.fails("ship nut 4 --location berlin"), s.fails("count nut 6 --location berlin"), s.fails("release nut o2"), s.fails("ship nut 7 --order o2 --location main")
    s.do("ship nut 5 --order o1 --location berlin", "release nut o1")
    s.is_("show nut", "nut: 15 on hand, 2 reserved, 13 available\n  berlin: 5 on hand, 2 reserved, 3 available\n  main: 10 on hand, 0 reserved, 10 available\n")


def check_what_can_be_transferred():
    s = Shop().do("receive nut 10 5", "reserve nut 4 o1")
    for bad in ("transfer nut 7 main berlin", "transfer nut 1 main Main", "transfer nut 1 berlin main", "transfer nut 0 main berlin", "transfer bolt 1 main berlin"):
        s.fails(bad)
    s.do("transfer nut 6 main Berlin")
    s.is_("show nut", "nut: 10 on hand, 4 reserved, 6 available\n  berlin: 6 on hand, 0 reserved, 6 available\n  main: 4 on hand, 4 reserved, 0 available\n")


def check_undoing_a_transfer():
    s = Shop().do("receive nut 10 5", "receive nut 10 9", "transfer nut 15 main berlin")
    s.is_("value --location berlin", "0.95\n")
    s.is_("undo", "undid #3\n")
    s.is_("show nut", "nut: 20 on hand, 0 reserved, 20 available\n")
    s.do("ship nut 10")
    s.is_("value", "0.90\n"), s.is_("undo", "undid #5\n"), s.is_("undo", "undid #2\n"), s.is_("value", "0.50\n")


def check_moved_pieces_keep_their_cost():
    s = Shop().do("receive nut 10 5", "receive nut 10 9", "transfer nut 12 main berlin")
    s.is_("value", "1.40\n"), s.is_("value --location berlin", "0.68\n"), s.is_("value --location main", "0.72\n"), s.is_("value --location nowhere", "0.00\n")


def check_moved_pieces_keep_their_age():
    s = Shop().do("receive nut 10 1", "receive nut 10 100 --location berlin", "receive nut 10 10000", "transfer nut 15 main berlin")
    # In berlin now, by age: 10 at 1, 10 at 100, 5 at 10000.
    s.do("ship nut 10 --location berlin")
    s.is_("value --location berlin", "510.00\n")
    s.do("ship nut 7 --location berlin")
    s.is_("value --location berlin", "503.00\n")
    s.do("transfer nut 4 berlin paris", "transfer nut 4 paris main", "ship nut 3")
    s.is_("value --location main", "600.00\n")


def check_pieces_found_in_a_count():
    s = Shop().do("receive nut 1 1", "receive nut 1 7 --location berlin", "receive nut 1 50", "transfer nut 1 main berlin", "count nut 4 --location berlin")
    s.is_("value --location berlin", "0.22\n")  # 1 + 7 and two more at 7, the most recently received ones there
    s.do("transfer nut 1 main berlin", "count nut 6 --location berlin", "count nut 3 --location paris")
    s.is_("value --location berlin", "0.79\n"), s.is_("value --location paris", "0.00\n")
    s.do("ship nut 1 --location berlin", "ship nut 1 --location berlin")
    s.is_("value --location berlin", "0.71\n")


def check_show():
    s = Shop().do("receive nut 10 5")
    s.is_("show nut", "nut: 10 on hand, 0 reserved, 10 available\n"), s.is_("show x", "x: 0 on hand, 0 reserved, 0 available\n")
    s.do("transfer nut 3 main zug", "transfer nut 3 main berlin", "reserve nut 1 o1 --location berlin", "transfer nut 4 main zug")
    s.is_("show nut", "nut: 10 on hand, 1 reserved, 9 available\n  berlin: 3 on hand, 1 reserved, 2 available\n  zug: 7 on hand, 0 reserved, 7 available\n")
    s.do("transfer nut 7 zug main", "ship nut 3 --order o1 --location berlin")
    s.is_("show nut", "nut: 7 on hand, 0 reserved, 7 available\n")


def check_low():
    s = Shop().do("receive nut 10 5", "receive bolt 3 5 --location berlin", "receive pin 9 1", "transfer nut 8 main berlin", "transfer pin 9 main berlin")
    s.is_("low 9", "bolt 3\n"), s.is_("low 10", "bolt 3\npin 9\n")
    s.is_("low 9 --location berlin", "bolt 3\nnut 8\n"), s.is_("low 3 --location main", "bolt 0\nnut 2\npin 0\n"), s.is_("low 1 --location paris", "bolt 0\nnut 0\npin 0\n")


def check_history():
    s = Shop().do("receive nut 10 5 --location berlin", "reserve nut 2 o1 --location berlin", "ship nut 1 --order o1 --location berlin", "release nut o1 --location berlin", "count nut 8 --location berlin", "receive nut 1 1", "transfer nut 2 berlin main")
    s("undo")
    s.do("ship nut 1 --location berlin")
    s("undo")
    s.is_("history nut", "#1 receive 10 at 5 in berlin\n#2 reserve 2 for o1 in berlin\n#3 ship 1 for o1 in berlin\n#4 release for o1 in berlin\n#5 count 8 in berlin\n#6 receive 1 at 1\n"
          "#7 transfer 2 from berlin to main (undone)\n#9 ship 1 in berlin (undone)\n")


HEAD = "sku,on_hand,available,value,last_movement\n"


def check_the_export_for_the_shop():
    s = Shop().do("receive nut 10 5", "receive bolt 4 2 --location berlin", "reserve bolt 1 o1 --location berlin", "transfer nut 6 main berlin", "transfer bolt 1 berlin main")
    s.is_("export", HEAD + "bolt,4,3,8,2\nnut,10,10,50,1\n")
    s.do("ship nut 1 --location berlin")
    s.is_("export", HEAD + "bolt,4,3,8,2\nnut,9,9,45,6\n")


def check_counts_in_the_export():
    s = Shop().do("receive nut 10 5", "transfer nut 6 main berlin", "count nut 6 --location berlin", "count nut 4")
    s.is_("export", HEAD + "nut,10,10,50,1\n")  # both counts found what was there
    s.do("count nut 5 --location berlin")
    s.is_("export", HEAD + "nut,9,9,45,5\n")
    s("undo")
    s.do("count nut 10 --location berlin")
    s.is_("export", HEAD + "nut,14,14,70,7\n")


def check_the_export_by_location():
    s = Shop().do("receive nut 10 5", "receive bolt 4 2 --location zug", "transfer nut 6 main berlin", "reserve nut 1 o1 --location berlin", "receive pin 1 1", "ship pin 1", "transfer bolt 1 zug main", "transfer bolt 1 main zug")
    s.is_("export --by-location", "sku,location,on_hand,available,value\nbolt,zug,4,4,8\nnut,berlin,6,5,30\nnut,main,4,4,20\n")


def check_import():
    s = Shop().do("receive nut 10 5", "receive nut 10 5 --location berlin")
    s.do(s.imports("location,counted,shelf,sku\nBerlin,8,a,nut\n,9,b,nut\nzug,2,c,bolt\n"))
    s.is_("export --by-location", "sku,location,on_hand,available,value\nbolt,zug,2,2,0\nnut,berlin,8,8,40\nnut,main,9,9,45\n")
    s.fails(s.imports("sku,counted,location\nnut,1,berlin\nnut,1,a_b\n"))
    s.do("reserve nut 5 o1 --location berlin")
    s.fails(s.imports("sku,counted,location\nnut,1,\nnut,4,berlin\n"))
    s.do(s.imports("sku,counted\nnut,1\n"))
    s.is_("show nut", "nut: 9 on hand, 5 reserved, 4 available\n  berlin: 8 on hand, 5 reserved, 3 available\n  main: 1 on hand, 0 reserved, 1 available\n")


def check_an_old_journal_and_its_snapshot():
    s = Shop(data=True)
    old = s.file.read_bytes()
    s.is_("show bolt-m4", "bolt-m4: 95 on hand, 20 reserved, 75 available\n"), s.is_("value", "27.80\n")
    assert s("export") == s("export", old=True)
    s.do("transfer bolt-m4 12 main berlin")  # 10 at 12 and 2 at 15
    s.is_("value --location berlin", "1.50\n"), s.is_("audit", "ok, 15 events\n"), s.is_("value", "27.80\n")
    assert s.file.read_bytes().startswith(old), "old lines were changed"


def check_age_across_an_old_snapshot():
    s = Shop()
    for line in ("receive nut 10 1", "receive nut 10 100", "receive nut 10 10000"):
        s(line, old=True)
    s.do("transfer nut 25 main berlin", "transfer nut 25 berlin zug", "transfer nut 15 zug main")  # main: 10 at 1, 5 at 100, 5 at 10000
    s.do("ship nut 12")
    s.is_("value --location main", "503.00\n"), s.is_("value --location zug", "505.00\n")


def check_events_in_main_are_written_as_before():
    new, old = Shop(), Shop()
    lines = ["receive nut 10 5", "reserve nut 4 o1", "ship nut 2 --order o1", "ship nut 1", "count nut 9", "release nut o1", "undo", new.imports("sku,counted\nnut,8\nbolt,3\n")]
    for line in lines:
        new(line + (" --location Main" if line.split()[0] not in ("undo", "import") else "")), old(line, old=True)
    assert new.file.read_bytes() == old.file.read_bytes(), "the journals differ"
    new.do(new.imports("sku,counted,location\nnut,7,main\nnut,6,\n"))
    assert all("loc" not in e for e in new.events())


def check_fields_of_new_events():
    s = Shop().do("receive nut 10 5 --location berlin", "reserve nut 4 o1 --location berlin", "transfer nut 2 berlin main")
    a, b, c = s.events()
    assert list(a) == ["n", "type", "sku", "qty", "cost", "loc", "prev", "hash"] and list(b) == ["n", "type", "sku", "qty", "order", "loc", "prev", "hash"], [*a, *b]
    assert list(c) == ["n", "type", "sku", "qty", "from", "to", "prev", "hash"] and (c["from"], c["to"], a["loc"]) == ("berlin", "main", "berlin"), c
    for e, line in zip((a, b, c), s.file.read_text().splitlines()):
        assert json.dumps(e) == line and e.pop("hash") == hashlib.sha256(json.dumps(e).encode()).hexdigest(), "the hash is not the one of the line"


def check_both_programs_on_one_journal():
    s = Shop()
    s("receive nut 10 5", old=True)
    s.do("receive nut 10 7", "ship nut 3")
    assert s("show nut", old=True) == "nut: 17 on hand, 0 reserved, 17 available\n" and s("value", old=True) == "1.05\n"
    s("ship nut 8", old=True)
    s("undo", old=True)
    s("ship nut 9", old=True)
    s.is_("value", "0.56\n")
    s.do("reserve nut 2 o1")
    assert s("audit", old=True) == "ok, 7 events\n" and s("export", old=True) == s("export")
    s.do("receive bolt 4 3 --location berlin")
    assert s("show nut", old=True) == "nut: 8 on hand, 2 reserved, 6 available\n"
    s("ship nut 1", old=True)
    s.is_("show nut", "nut: 7 on hand, 2 reserved, 5 available\n")
    s.is_("show bolt", "bolt: 4 on hand, 0 reserved, 4 available\n  berlin: 4 on hand, 0 reserved, 4 available\n")
    s.is_("audit", "ok, 9 events\n")
    s.do("transfer nut 1 main berlin")
    s.is_("value --location berlin", "0.19\n")


def check_audit():
    s = Shop(data=True).do("receive nut 10 5 --location berlin", "transfer nut 2 berlin main", "ship nut 1")
    s.is_("audit", "ok, 17 events\n")
    text = s.file.read_text()
    for a, b in (('"loc": "berlin"', '"loc": "paris"'), ('"to": "main"', '"to": "zug"'), ('"loc": "berlin", ', ""), ('"cost": 12', '"cost": 13')):
        assert a in text
        s.file.write_text(text.replace(a, b, 1))
        s.fails("audit")
