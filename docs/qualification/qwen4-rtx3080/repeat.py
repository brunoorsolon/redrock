#!/usr/bin/env python3
"""Does the Qwen4 engine give the same output twice? (#81) Runs on the RTX 3080 inside #64's limits. Never downloads anything.

repeat.py run <arm> --names chat-zh ... --times 10 [--env KEY=VALUE ...] [--engine-args=...]
                       one engine process per repeat, as `run.py numbers` does: #67's prompt, its answer forced
repeat.py llama <arm> --names chat-zh ... --times 10   the same through #67's llama.cpp build (--engine .../llama-dump)
repeat.py show <out>   per arm and sequence: how many different outputs, and where they part
repeat.py collect <out> <dest>   every attempt, its log's SHA-256 and what `show` found, in one file

The engine's outputs are compared on every printed digit of the 20 most likely tokens at each step, llama.cpp's on every
bit of all logits.
"""
import argparse
from collections import Counter
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import subprocess

# Loaded by path: #67's runner, which it imports, is called run too.
spec = importlib.util.spec_from_file_location("rtx3080_run", Path(__file__).with_name("run.py"))
rtx3080 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rtx3080)
CONTROL, ENGINE, Tree, control, require = rtx3080.CONTROL, rtx3080.ENGINE, rtx3080.Tree, rtx3080.control, rtx3080.require

STEPS = 128


def others(gpu):
    """Processes of other people's work on the card: never run beside them."""
    out = subprocess.run(["nvidia-smi", "-i", gpu, "--query-compute-apps=pid,name", "--format=csv,noheader"],
                         check=True, capture_output=True, text=True).stdout
    return out.strip()


def repeat(args):
    env = dict(pair.split("=", 1) for pair in args.env)
    # --gpu alone chooses the card: the check for other work and the memory limit watch that one.
    require("CUDA_VISIBLE_DEVICES" not in env, "--env cannot set CUDA_VISIBLE_DEVICES; use --gpu")
    extra = shlex.split(args.engine_args)
    for i in range(args.times):  # the sequences take turns, so that a passing condition does not hit only one of them
        for name in args.names:
            label = f"{args.arm}.{name}.{i:02}"
            if (args.out / f"{label}.json").exists():
                continue
            require(not others(args.gpu), f"the GPU is in use: {others(args.gpu)}")
            path = CONTROL / f"references/{name}.prompt.ids"
            command = [args.engine, "--model", args.model, "--max-context", args.ctx, *ENGINE, "--eos-ids", 248319, "--tokens", f"@{path}",
                       "--follow", f"@{path.with_name(name + '.answer.ids')}", "--max-new", args.steps, "--top-probs", 20, *extra]
            with Tree(args, label, command, env) as attempt:
                attempt.run_to_end()
                text = attempt.log_path.read_text(errors="replace")
                require(len(tops(text)) == args.steps, "steps are missing")
                attempt.record["engine_summary"] = next(l for l in text.splitlines() if l.startswith("prompt "))


def llama(args):
    for i in range(args.times):
        for name in args.names:
            label = f"{args.arm}.{name}.{i:02}"
            if (args.out / f"{label}.json").exists():
                continue
            require(not others(args.gpu), f"the GPU is in use: {others(args.gpu)}")
            path = CONTROL / f"references/{name}.prompt.ids"
            prompt, answer = (path.with_name(f"{name}.{kind}.ids").read_text().strip().split(",") for kind in ("prompt", "answer"))
            full = args.out / f"{label}.full"
            env = {"STRATA_DUMP_CTX": (len(prompt) + STEPS + 263) // 256 * 256, "STRATA_DUMP_UBATCH": 512, "STRATA_DUMP_THREADS": 8}
            command = [args.engine, "--model", args.model, "--tokens", f"@{path}", "--ngl", 99, "--dump-full-logits", full,
                       "--force", ",".join(answer[:-1])]
            with Tree(args, label, command, env) as attempt:
                attempt.run_to_end()
                data = full.read_bytes()
                size, rest = divmod(len(data), STEPS)
                require(size and not rest, f"{len(data)} bytes of logits")
                attempt.record["step_sha256"] = [control.digest(data[k * size:(k + 1) * size]) for k in range(STEPS)]
            full.unlink(missing_ok=True)


def tops(text):
    return [line for line in text.splitlines() if line.startswith("top ")]


def summary(out):
    arms = {}
    for path in sorted(out.glob("*.json")):
        record = json.loads(path.read_text())
        arm, name, _ = path.stem.rsplit(".", 2)
        entry = arms.setdefault(arm, {}).setdefault(name, {"runs": [], "failed": 0, "speeds": []})
        if record["outcome"] != "passed":
            entry["failed"] += 1
            continue
        entry["runs"].append(record.get("step_sha256") or tops(path.with_suffix(".log").read_text(errors="replace")))
        entry["speeds"].append([float(x) for x in re.findall(r"([\d.]+) tok/s", record.get("engine_summary", "0 tok/s 0 tok/s"))[:2]])
    result = {}
    for arm, names in arms.items():
        for name, entry in names.items():
            runs = entry["runs"]
            if not runs:
                result.setdefault(arm, {})[name] = {"runs": 0, "failed": entry["failed"]}
                continue
            common, count = Counter(map(tuple, runs)).most_common(1)[0]
            parted = sorted(next(i for i, (a, b) in enumerate(zip(common, r)) if a != b) for r in runs if tuple(r) != common)
            middle = [sorted(s[k] for s in entry["speeds"])[len(runs) // 2] for k in (0, 1)]
            result.setdefault(arm, {})[name] = {
                "runs": len(runs), "failed": entry["failed"], "different_outputs": len(set(map(tuple, runs))), "most_common": count,
                "different_first_steps": len({r[0] for r in runs}), "others_part_at_step": parted,
                "median_prompt_tokens_per_second": middle[0], "median_decode_tokens_per_second": middle[1]}
    return result


def show(args):
    for arm, names in summary(args.out).items():
        for name, r in names.items():
            print(f"{arm:22} {name:14}", json.dumps(r) if not r["runs"] else
                  f"{r['runs']:3} runs {r['different_outputs']:3} outputs, most common {r['most_common']:3}, first step {r['different_first_steps']:2} "
                  f"kinds, part at {r['others_part_at_step']} {r['median_prompt_tokens_per_second']}/{r['median_decode_tokens_per_second']} tok/s"
                  + (f" FAILED {r['failed']}" if r["failed"] else ""))


def collect(args):
    attempts = [{**json.loads(p.read_text()), "log_sha256": control.digest(p.with_suffix(".log").read_bytes())} for p in sorted(args.out.glob("*.json"))]
    home = os.environ["HOME"]
    args.dest.write_text(json.dumps({"summary": summary(args.out), "attempts": attempts}, indent=1).replace(home, "~") + "\n")
    print(len(attempts), "attempts,", round(sum(a.get("seconds", 0) for a in attempts)), "seconds of GPU time")


def launches(command, action):
    command.set_defaults(action=action)
    command.add_argument("arm")
    command.add_argument("--names", nargs="+", required=True)
    command.add_argument("--times", type=int, default=10)
    command.add_argument("--steps", type=int, default=STEPS)
    command.add_argument("--ctx", type=int, default=131072)
    command.add_argument("--env", nargs="*", default=[])
    command.add_argument("--engine-args", default="")
    command.add_argument("--gpu", required=True)
    command.add_argument("--engine", type=lambda p: Path(p).resolve(), required=True)
    command.add_argument("--model", type=lambda p: Path(p).absolute(), required=True)
    command.add_argument("--out", type=lambda p: Path(p).resolve(), required=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)
    for name, action in (("run", repeat), ("llama", llama)):
        launches(commands.add_parser(name), action)
    command = commands.add_parser("show")
    command.set_defaults(action=show)
    command.add_argument("out", type=Path)
    command = commands.add_parser("collect")
    command.set_defaults(action=collect)
    command.add_argument("out", type=Path)
    command.add_argument("dest", type=Path)
    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
