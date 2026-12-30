#!/usr/bin/env python3
"""Exercise the real CPU child's serial protocol with a synthetic model."""
import argparse
import pathlib
import queue
import subprocess
import sys
import tempfile
import threading

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "nemochonk"))
import make_tiny_gguf


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("engine")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nc-protocol-") as temp:
        model = pathlib.Path(temp) / "tiny.gguf"
        make_tiny_gguf.write_tiny_gguf(model, seed=0, mtp=False)
        proc = subprocess.Popen([args.engine, "--model", str(model), "--serve", "--backend", "cpu",
                                 "--kv", "f32", "--max-context", "64", "--drafting", "off"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        lines = queue.Queue()
        def read():
            for line in proc.stdout:
                lines.put(line.strip())
            lines.put(None)
        threading.Thread(target=read, daemon=True).start()
        def until(prefix):
            seen = []
            while True:
                line = lines.get(timeout=20)
                assert line is not None, (proc.poll(), seen)
                seen.append(line)
                if line.startswith(prefix):
                    return seen
        def send(command):
            proc.stdin.write(command + "\n")
            proc.stdin.flush()
        try:
            ready = until("READY ")[-1].split()
            assert "stop" in ready and "pause" in ready, ready
            send("GEN 3 temperature=0 1,2,3,4,5")
            result = until("DONE ")
            assert any(line.startswith("T ") for line in result), result
            send("GEN 0 1,2")
            until("ERR ")
            for _ in range(2):
                send("GEN 2 temperature=0 1,2,3,4,5")
                result = until("DONE ")
                assert any(line.startswith("T ") for line in result), result
                assert not any(line.startswith("ERR ") for line in result), result
            send("GEN 40 temperature=0 1,2,3,4,5\nSTOP")
            result = until("DONE ")
            assert result[-1].split()[5] in ("cancel", "length", "stop"), result
            send("GEN 2 temperature=0 1,2,3,4,5")
            result = until("DONE ")
            assert any(line.startswith("T ") for line in result), result
            send("QUIT")
            assert proc.wait(timeout=10) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdin.close()
            proc.stdout.close()
    print("CPU protocol and shutdown: PASS")


if __name__ == "__main__":
    main()
