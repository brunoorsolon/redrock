#!/usr/bin/env python3
"""Teacher-forced references for #41 and #43: the same token IDs through the HIP and the CPU backend.

references.py inputs --out <out> ...   render and tokenize the frozen prompts with the control's own server
references.py run gpu|cpu --out <out> ...   dump every scored step's full logits (large; keep outside the checkout)
references.py compact <out> <dest>   write token IDs and top-20 distributions of both backends, and the noise floor
references.py verify <dest>   check the top-20 files against the noise floor computed from the full logits (no logits needed)

A top-20 file has one row per step: step, argmax, top2_gap, rest_logp, then 20 id:logp pairs in descending order.
Every logp is the float64 log-probability over the whole vocabulary, written so that it reads back exactly; rest_logp is
the log of the probability outside the 20, computed from the full logits. Read them with read_top20().
Adapted from the CUDA control (#67), so that both controls score the same prompts.
"""
import argparse
import json
import os
from pathlib import Path
import sys

for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ.setdefault(name, "1")
import run  # noqa: E402

sys.path.insert(0, str(run.ROOT / "bench/correctness"))
CORPUS = run.ROOT / "bench/profile_corpus.json"
# Real text for the long sequences: committed documents in this order, cut at the token counts below.
DOCUMENTS = ("docs/DETAILS.md", "docs/INTEL.md", "UPSTREAM.md", "docs/MULTI_GPU.md")
STEPS = 128
DUMP_ENV = {}  # hy4-hip-control/control.py adds its expert placement
LONG = {"text-4k": 4096, "text-16k": 16384, "text-36k": 36864, "text-84k": 86016}


def inputs(args):
    out = args.out / "inputs"
    out.mkdir(parents=True)
    corpus = json.loads(CORPUS.read_text())
    first = {}
    for index, entry in enumerate(corpus):
        first.setdefault(entry["d"], index)
    with run.Server(args, "reference-inputs", 4096) as server:
        server.ready()
        for domain, index in first.items():
            text, ids = server.render({"messages": [{"role": "user", "content": corpus[index]["p"]}], "reasoning_effort": "none"})
            write(out, f"chat-{domain}", ids, None, {"source": f"bench/profile_corpus.json[{index}]", "prompt_sha256": run.digest(text)})
        text = "\n\n".join((run.ROOT / name).read_text() for name in DOCUMENTS)
        ids = server.post("/tokenize", {"content": text, "add_special": False, "parse_special": False})["tokens"]
        for name, count in LONG.items():
            assert len(ids) >= count, (name, len(ids))
            write(out, name, ids[:count - STEPS], ids[count - STEPS:count], {"source": list(DOCUMENTS), "text_sha256": run.digest(text)})


def write(out, name, prompt, answer, meta):
    (out / f"{name}.prompt.ids").write_text(",".join(map(str, prompt)) + "\n")
    if answer:
        (out / f"{name}.answer.ids").write_text(",".join(map(str, answer)) + "\n")
    (out / f"{name}.json").write_text(json.dumps({**meta, "prompt_tokens": len(prompt), "steps": STEPS}, indent=2) + "\n")


def dump(args):
    """Step 0 scores the prompt's last position; the answer's last token is never fed, so N ids give N steps."""
    where = args.out / "inputs"
    for path in sorted(where.glob("*.prompt.ids"), key=lambda p: p.stat().st_size):
        name = path.name.removesuffix(".prompt.ids")
        answer = where / f"{name}.answer.ids"
        if args.only and name not in args.only:
            continue
        label = f"reference-{name}-{args.backend}{args.suffix}"
        done = args.out / f"{label}.json"
        if done.exists():
            if json.loads(done.read_text())["outcome"] != "passed":
                run.Attempt.unsuccessful.append(label)
            continue
        prompt = path.read_text().strip().split(",")
        full = args.out / f"{name}.{args.backend}{args.suffix}.full"
        command = [args.dump, "--model", args.model, "--tokens", f"@{path}", "--ngl", 99 if args.backend == "gpu" else 0,
                   "--dump-full-logits", full]
        if answer.exists():
            forced = where / f"{name}.force.ids"
            forced.write_text(",".join(answer.read_text().strip().split(",")[:-1]) + "\n")
            command += ["--force", f"@{forced}"]
        else:
            assert args.backend == "gpu", "the HIP run writes the answer the CPU run is forced to follow"
            command += ["--n", STEPS]
        env = {"STRATA_DUMP_CTX": (len(prompt) + STEPS + 263) // 256 * 256, "STRATA_DUMP_UBATCH": args.ubatch, "STRATA_DUMP_THREADS": args.threads, **DUMP_ENV}
        with run.Attempt(args, label, command, env, gpu=args.backend == "gpu") as attempt:
            attempt.run_to_end()
            attempt.record["full_logits_sha256"] = run.fixtures.sha256_file(full)
        if attempt.record["outcome"] == "passed" and not answer.exists():
            line = next(l for l in (args.out / f"{label}.log").read_text(errors="replace").splitlines() if l.startswith("gen:"))
            answer.write_text(",".join(line.split()[1:]) + "\n")


def compare(out, dest, name):
    """One sequence: its token IDs, both backends' top 20 per step, and how far the backends are apart."""
    import numpy as np
    import score
    rows, tops = {}, {}
    for backend in ("gpu", "cpu"):
        attempt = out / f"reference-{name}-{backend}.json"
        if not attempt.exists() or json.loads(attempt.read_text())["outcome"] != "passed":
            continue
        rows[backend] = np.stack([score.logsoftmax(row) for row in score.load_full(out / f"{name}.{backend}.full")])
        lines, tops[backend] = ["step\targmax\ttop2_gap\trest_logp\ttop20(id:logp)"], []
        for step, logp in enumerate(rows[backend]):
            top, _ = score.topk_dist(logp)
            tops[backend].append((int(top[0]), float(logp[top[0]] - logp[top[1]])))
            others = np.delete(logp, top)
            rest = float(others.max() + np.log(np.exp(others - others.max()).sum()))
            # repr() round-trips a float64; rounded values can add up to more than 1 and leave no valid rest mass.
            lines.append(f"{step}\t{top[0]}\t{tops[backend][-1][1]:.4f}\t{rest!r}\t" + " ".join(f"{i}:{float(logp[i])!r}" for i in top))
        (dest / f"{name}.{backend}.top20.tsv").write_text("\n".join(lines) + "\n")
    for part in ("prompt", "answer"):
        (dest / f"{name}.{part}.ids").write_text((out / "inputs" / f"{name}.{part}.ids").read_text())
    summary = {**json.loads((out / "inputs" / f"{name}.json").read_text()),
               "prompt_ids_sha256": run.digest((dest / f"{name}.prompt.ids").read_text().strip())}
    if len(rows) == 2:
        confident = [step for step, (_, gap) in enumerate(tops["gpu"]) if gap >= .5]
        summary["hip_versus_cpu"] = {
            **score.floor(rows["gpu"], rows["cpu"]), "positions_with_gap_0.5": len(confident),
            "argmax_differs_at_gap_0.5": [{"step": step, "hip_gap": round(tops["gpu"][step][1], 4), "cpu_gap": round(tops["cpu"][step][1], 4)}
                                          for step in confident if tops["gpu"][step][0] != tops["cpu"][step][0]]}
    return name, summary


def read_top20(path):
    """-> one (ids, probabilities, rest probability) per step, as score.kl_bucketed takes them."""
    import numpy as np
    steps = []
    for line in Path(path).read_text().splitlines()[1:]:
        step, _, _, rest, pairs = line.split("\t")
        assert int(step) == len(steps), (path, step)
        pairs = [pair.split(":") for pair in pairs.split()]
        steps.append((np.array([int(i) for i, _ in pairs]), np.exp([float(lp) for _, lp in pairs]), float(np.exp(float(rest)))))
    return steps


def check(dest, name, expected):
    """Recompute one sequence's bucketed floor from its top-20 files exactly as score.floor does from the full logits."""
    import numpy as np
    import score
    gpu, cpu = (read_top20(dest / f"{name}.{backend}.top20.tsv") for backend in ("gpu", "cpu"))
    assert len(gpu) == len(cpu) == expected["steps"], name
    kls, worst = [], 0.0
    for p, q in zip(gpu, cpu):
        for _, probabilities, rest in (p, q):
            assert 0 < rest < 1, (name, rest)
            worst = max(worst, abs(probabilities.sum() + rest - 1))
        kls.append(score.kl_bucketed(p[0], p[1], dict(zip(map(int, q[0]), q[1])), 1.0 - q[1].sum())[0])
    mean = float(np.mean(kls))
    assert worst < 1e-9, (name, worst)
    assert abs(mean - expected["kl_top20_mean"]) <= 1e-9 * expected["kl_top20_mean"], (name, mean, expected["kl_top20_mean"])
    return mean, worst


def verify(args):
    """Every paired sequence in summary.json: valid rest mass, probabilities summing to 1, and the same bucketed floor."""
    os.environ.setdefault("US2_VOCAB", "248320")
    summary = json.loads((args.dest / "summary.json").read_text())
    paired = {name: entry["hip_versus_cpu"] for name, entry in summary["sequences"].items() if "hip_versus_cpu" in entry}
    assert paired
    for name, expected in sorted(paired.items()):
        mean, worst = check(args.dest, name, expected)
        print(f"{name}\tsteps {expected['steps']}\tkl_top20_mean files {mean:.12g} full logits {expected['kl_top20_mean']:.12g}"
              f"\tlargest |sum - 1| {worst:.1e}")
    for path in sorted(args.dest.glob("*.top20.tsv")):
        assert all(0 < rest < 1 for _, _, rest in read_top20(path)), path
    print(f"verified {len(paired)} paired sequences and {len(list(args.dest.glob('*.top20.tsv')))} top-20 files")


def compact(args):
    from concurrent.futures import ProcessPoolExecutor
    names = sorted(path.name.removesuffix(".prompt.ids") for path in (args.out / "inputs").glob("*.prompt.ids"))
    # Four sequences at a time take about 4 GiB.
    with ProcessPoolExecutor(4) as pool:
        sequences = dict(pool.map(compare, [args.out] * len(names), [args.dest] * len(names), names))
    (args.dest / "summary.json").write_text(json.dumps({"vocabulary": int(os.environ["US2_VOCAB"]), "sequences": sequences}, indent=2) + "\n")
    verify(args)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="mode", required=True)
    for name, action in (("inputs", inputs), ("run", dump), ("compact", compact), ("verify", verify)):
        command = commands.add_parser(name)
        command.set_defaults(action=action)
        if name == "verify":
            command.add_argument("dest", type=Path)
            continue
        if name == "compact":
            command.add_argument("out", type=lambda p: Path(p).resolve())
            command.add_argument("dest", type=Path)
            continue
        if name == "run":
            command.add_argument("backend", choices=("gpu", "cpu"))
            command.add_argument("--only", nargs="*")
            command.add_argument("--suffix", default="", help="names a repeat, for the determinism check")
            command.add_argument("--dump", type=lambda p: Path(p).resolve(), required=True, help="the logits helper, linked to the control's libllama")
            command.add_argument("--threads", type=int, default=8)
        run.add_common(command)
    args = parser.parse_args()
    args.action(args)
    sys.exit(1 if run.Attempt.unsuccessful else 0)


if __name__ == "__main__":
    main()
