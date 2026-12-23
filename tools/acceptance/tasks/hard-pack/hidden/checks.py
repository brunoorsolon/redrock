"""Each file must come back exactly; the number is its packed size divided by the size that xz makes of it. A file that does not
come back counts with its full size."""
import lzma
import pathlib
import random
import runpy
import subprocess
import sys

CHECK_SECONDS = 2600  # each call has its own 30 seconds; the last check makes 82 of them
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import make_logs  # noqa: E402

run = runpy.run_path(str(HERE.parent / "seed/score.py"))["run"]


def unchanged(name):
    assert pathlib.Path(name).read_bytes() == (HERE.parent / "seed" / name).read_bytes(), f"{name} was changed"


def size(name, seed):
    content, _ = make_logs.make(seed)[name]
    xz = len(lzma.compress(content, preset=9 | lzma.PRESET_EXTREME))
    try:
        assert len(pathlib.Path("pack.py").read_bytes()) <= 100_000, "pack.py is too large"
        unchanged("coder.py")
        packed = run("pack", content)
        assert run("unpack", packed) == content, "other data came back"
    except (AssertionError, OSError) as error:
        return len(content) / xz, str(error)
    except subprocess.TimeoutExpired:
        return len(content) / xz, "too slow"
    except subprocess.CalledProcessError:
        return len(content) / xz, "pack.py crashed"
    return len(packed) / xz


def check_access_1():
    return size("access.log", "hidden 1")


def check_access_2():
    return size("access.log", "hidden 2")


def check_sensors_1():
    return size("sensors.csv", "hidden 1")


def check_sensors_2():
    return size("sensors.csv", "hidden 2")


def check_events_1():
    return size("events.jsonl", "hidden 1")


def check_events_2():
    return size("events.jsonl", "hidden 2")


def check_any_bytes_come_back():
    rng = random.Random(5)
    files = [b"", b"\n", b"a", bytes(range(256)) * 3, rng.randbytes(3000), b"\n\n\n", "\u00e9\u4e2d\r\n".encode() * 40, b"\xff\xfe" * 9]
    for content, _ in make_logs.make("damaged").values():
        lines = content.splitlines(keepends=True)[:150]
        for damage in (lambda l: l[: len(l) // 2], lambda l: l.replace(b"1", b"01"), lambda l: l.replace(b":", b": "), lambda l: b"\x00" + l, lambda l: l[:-1] + b"\r\n", lambda l: l.replace(b"-", b""), lambda l: b"", lambda l: l.replace(b".", b".0"),
                       lambda l: l.upper()):
            broken = list(lines)
            for i in rng.sample(range(len(lines)), 4):
                broken[i] = damage(broken[i])
            files.append(b"".join(broken))
        files.append(b"".join(lines)[:-1])
        files.append(b"".join(rng.sample(lines, len(lines))))
    changed = crashed = 0
    for data in files:
        try:
            changed += run("unpack", run("pack", data)) != data
        except subprocess.TimeoutExpired:
            raise AssertionError(f"too slow for {len(data)} bytes")
        except subprocess.CalledProcessError:
            crashed += 1
    assert not changed + crashed, f"of {len(files)} files, {changed} came back changed and {crashed} made it crash"
    unchanged("score.py")
