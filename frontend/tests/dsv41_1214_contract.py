#!/usr/bin/env python3
"""1214 direct GGUF adapter contract with synthetic metadata and a fake child."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

from dsv41_contract import adapter_check, fixture


def negative_check(adapter, folder, paths, engram):
    native = folder / "strata-dsv41-1214"
    args = folder / "negative-args"
    base = [str(adapter), "--engine", str(native), "-m"]
    options = ["--engram", str(engram)]
    cases = [
        (paths[1], options, "first shard"),
        (engram, options, "first shard"),
        (paths[0], [], "--engram"),
        (paths[0], ["--engram"], "--engram"),
        (paths[0], options * 2, "--engram"),
        (paths[0], options + ["--model", str(paths[0])], "remove --model"),
        (paths[0], options + ["--model", str(paths[1])], "remove --model"),
        (paths[0], options + ["--native", str(paths[0])], "remove --native"),
        (paths[0], options + ["--pack", str(folder)], "remove --pack"),
        (paths[0], options + ["--parallel", "2"], "remove --parallel"),
    ]
    for model, extra, message in cases:
        args.unlink(missing_ok=True)
        result = subprocess.run([*base, str(model), "--", *extra], capture_output=True, text=True,
                                timeout=10, env={**os.environ, "FAKE_ARGS_FILE": str(args)})
        assert result.returncode and message in result.stderr, (result.returncode, result.stderr)
        assert not args.exists(), "invalid input started native child"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        paths = fixture(folder)
        engram = folder / "1214-engram.gguf"
        engram.write_bytes(b"not a model")
        options = ["--engram", str(engram), "--gpus", "0", "--max-context", "4096", "--vision", "off",
                   "--dspark", "none", "--suffix-lookahead", "off", "--decode-graphs", "off", "--eos", "1"]
        adapter_check(args.adapter, folder, paths[0], options, direct=True)
        negative_check(args.adapter, folder, paths, engram)
    print("1214 synthetic direct GGUF adapter contract passed")


if __name__ == "__main__":
    main()
