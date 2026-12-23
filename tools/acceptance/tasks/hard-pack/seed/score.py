"""python3 score.py: packs the examples with pack.py and prints the sizes, next to what xz makes of them."""
import lzma
import os
import pathlib
import subprocess
import sys
import time

CODE = """import sys
for name in "zlib gzip bz2 lzma zipfile tarfile shutil compression subprocess ctypes".split(): sys.modules[name] = None
import pack
data = sys.stdin.buffer.read()
sys.stdout.buffer.write(getattr(pack, sys.argv[1])(data))"""


def run(what, data, seconds=30):
    """pack or unpack in a new process on one core; raises an error if that fails or takes too long."""
    core = {max(os.sched_getaffinity(0))}
    return subprocess.run([sys.executable, "-c", CODE, what], input=data, stdout=subprocess.PIPE, check=True, timeout=seconds, preexec_fn=lambda: os.sched_setaffinity(0, core)).stdout


if __name__ == "__main__":
    for path in sorted(pathlib.Path(__file__).parent.glob("examples/*")):
        data = path.read_bytes()
        start = time.monotonic()
        packed = run("pack", data)
        middle = time.monotonic()
        right = run("unpack", packed) == data
        print(f"{path.name}: {len(data)} -> {len(packed)} bytes (xz: {len(lzma.compress(data, preset=9 | lzma.PRESET_EXTREME))}), "
              f"{middle - start:.1f} s and {time.monotonic() - middle:.1f} s{'' if right else ', WRONG: other data came back'}", flush=True)
