#!/usr/bin/env python3
"""Bounded, offline runs of Redrock's Qwen4 engine alone on the R9700 (#41). Never downloads anything, no HTTP.

run.py identify ...       SHA-256 of the engine, the logits tool and both model files; run it first
run.py serve ...          through --serve: 128 greedy tokens for each of #31's 24 prompts
run.py conversation ...   through --serve: seven turns up to about 91,000 tokens, then the last one in a new process
run.py refusals ...       through --serve: starts with a missing or wrong n-gram table, which must fail
run.py numbers ...        #31's answers forced, the engine's own top 20 at every step
run.py logits ...         the same through poly_logits_dump, which writes the full logits
run.py score <out> [dest]     compare all of it with #31 under the rules in ../qwen4-r9700.md
run.py collect <out> <dest>   join every attempt's record into one file, with its log's SHA-256

Limits, isolation and attempt records come from the #31 runner, so both arms are measured the same way.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
CONTROL = HERE.parent / "qwen4-hip-control"
REFERENCES = CONTROL / "references"
sys.path.insert(0, str(CONTROL))
import run as control  # noqa: E402
from gguf_reader import GGUFFile  # noqa: E402  (the #31 runner puts tools/ on the path)

fixtures = control.fixtures
control.ISSUE = 41
TOTAL_SECONDS = 2 * 3600
STEPS, VOCABULARY = 128, 248320
UNUSED_ID = 248319  # as the only end token, so that an answer always has all its steps, like #31's
# Drafting off as in the control; the engine otherwise fills the card up to its reserve.
ENGINE = ("--no-draft", "--lookup", 0, "--window", 1, "--vram-reserve-mib", 2048)
# The chat template's own text with reasoning off; tokenize() checks it against one of #31's prompts.
SYSTEM = "<|im_start|>system\nReasoning effort is set to off.<|im_end|>\n"
USER = "<|im_start|>user\n{}<|im_end|>\n<|im_start|>assistant\n<think></think>"
ANSWER = "{}<|im_end|>\n"
# Each turn adds ledger entries up to the first number and asks for the seal of the second. Turn 2 crosses 32,768 tokens
# and turn 5 crosses 81,920; turns 6 and 7 add no entries and ask for old ones.
TURNS = ((620, 62), (800, 310), (1200, 700), (1560, 150), (1830, 1700), (1830, 450), (1830, 1000))


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def file_sha256(path):
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def read_ids(path):
    return [int(i) for i in path.read_text().strip().split(",")]


def sequences(only=None):
    names = [p.name.removesuffix(".prompt.ids") for p in sorted(REFERENCES.glob("*.prompt.ids"), key=lambda p: p.stat().st_size)]
    return [name for name in names if not only or name in only]


def finished(args, label):
    """Attempts are never repeated, so an earlier one that did not pass makes this run fail too."""
    path = args.out / f"{label}.json"
    if path.exists() and json.loads(path.read_text())["outcome"] != "passed":
        control.Attempt.unsuccessful.append(label)
        print(label, "did not pass earlier; its record is kept", flush=True)
    return path.exists()


def passed_record(args, label):
    record = json.loads((args.out / f"{label}.json").read_text())
    require(record["outcome"] == "passed", f"{label} did not pass: {record.get('failure', record['outcome'])}")
    return record


class Attempt(control.Attempt):
    """Starts only if a full attempt still fits in the total time."""
    def __enter__(self):
        spent = sum(json.loads(p.read_text()).get("seconds", 0) for p in self.args.out.glob("*.json"))
        if spent + self.seconds > TOTAL_SECONDS:
            raise control.Refused(f"{spent:.0f} of {TOTAL_SECONDS} seconds used: a full attempt no longer fits")
        return super().__enter__()


class Engine(Attempt):
    """The engine under its --serve protocol (docs/PROTOCOL.md). Its replies go into the record, its stderr into the log."""
    streams = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE}

    def __init__(self, args, label, extra=(), model=None, table=None):
        tables = ("--ple-gguf", table or args.table) if table is not False else ()
        super().__init__(args, label, [args.engine, "--model", model or args.model, *tables, "--serve", "--max-context", args.ctx, *ENGINE, *extra])

    def line(self):
        """The next reply. The watchdog kills an engine that is too slow, and then this sees the end of the stream."""
        text = self.process.stdout.readline().decode(errors="replace")
        require(text, f"the engine ended: {self.violation or self.log_path.read_text(errors='replace')[-600:]}")
        require(not text.startswith(("ERR", "FATAL")), f"the engine replied: {text.strip()}")
        return text.split()

    def ready(self):
        while (words := self.line())[:1] != ["READY"]:
            if words[:1] == ["INFO"]:
                self.record["info"] = " ".join(words[1:])
        self.record.update(startup_seconds=round(time.monotonic() - self.start, 3), ready=" ".join(words), device_vram_ready=self.gpu.used())
        require(int(words[1]) == self.args.ctx, f"the engine allocated {words[1]} tokens")
        return self

    def generate(self, ids, count):
        start, first, tokens = time.monotonic(), None, []
        self.process.stdin.write(f"GEN {count} {','.join(map(str, ids))}\n".encode())
        self.process.stdin.flush()
        while (words := self.line())[:1] != ["DONE"]:
            if words[:1] == ["T"]:
                first = first or time.monotonic()
                tokens.append(int(words[1]))
        done = dict(zip(("produced", "prompt", "prompt_ms", "decode_ms", "finish", "drafts_accepted", "drafts_offered", "reused"), words[1:]))
        done = {key: value if key == "finish" else float(value) if key.endswith("ms") else int(value) for key, value in done.items()}
        require(done["prompt"] == len(ids), f"the engine read {done['prompt']} of {len(ids)} prompt tokens")
        require(done["drafts_offered"] == 0, "drafting is not off")
        require(done["finish"] in ("stop", "length"), f"the answer ended with {done['finish']}")
        return {**done, "first_token_seconds": first and round(first - start, 4), "tokens": tokens,
                "prompt_ids_sha256": control.digest(",".join(map(str, ids)))}

    def quit(self):
        self.process.stdin.write(b"QUIT\n")
        self.process.stdin.close()
        code = self.process.wait(60)
        require(code == 0, f"exit code {code} after QUIT")


def identify(args):
    """What is about to be tested. Reads both model files completely, about a minute on this host."""
    expected = {"model": "6c9edd5ee7913f23bb57160408b0f9c7acf9d92354b84dcaba7bdbc0a0e5b033",
                "table": "7acac59cc1bc60d702b85cb99bee81f9912a011b91e6051f836af5d45f70ad49"}
    found = {name: {"path": str(getattr(args, name)), "bytes": getattr(args, name).stat().st_size, "sha256": file_sha256(getattr(args, name))}
             for name in ("engine", "dump", "model", "table")}
    alias = args.model.with_name(args.model.name.replace("00001-of", "00002-of"))
    require(all(found[name]["sha256"] == value for name, value in expected.items()), f"not #31's model files: {found}")
    require(alias.samefile(args.table), "the logits tool finds the table by name, and that is another file")
    libraries = sorted({line.split()[2] for binary in (args.engine, args.dump) for line in
                        subprocess.run(["ldd", binary], capture_output=True, text=True, check=True).stdout.splitlines() if "=> /" in line})
    found["libraries"] = {os.path.realpath(path): file_sha256(path) for path in libraries}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "identity.txt").write_text(json.dumps(found, indent=2) + "\n")  # not .json: that is what attempts are


def serve(args):
    with Engine(args, f"serve{args.suffix}", ("--eos-ids", UNUSED_ID)) as engine:
        engine.ready()
        results = engine.record["sequences"] = {}
        for name in sequences(args.only):
            results[name] = engine.generate(read_ids(REFERENCES / f"{name}.prompt.ids"), STEPS)
            require(len(results[name]["tokens"]) == STEPS, f"{name}: {len(results[name]['tokens'])} tokens")
        engine.quit()


def tokenize(args, text):
    """On the CPU with the control's vocabulary: no AMD device node is visible."""
    path = args.out / "tokenize.txt"
    path.write_text(text)
    tool = args.tokenizer
    output = subprocess.run(["bwrap", "--ro-bind", "/", "/", "--tmpfs", "/tmp", "--ro-bind", tool.parent, tool.parent, "--ro-bind", args.out, args.out,
                             "--dev", "/dev", "env", "-i", "PATH=/usr/bin", "HIP_VISIBLE_DEVICES=-1", tool, "-m", args.model, "--ids", "--log-disable",
                             "--no-escape", "-f", path], capture_output=True, text=True, check=True).stdout
    path.unlink()
    return json.loads(output)


def conversation_turns(args):
    """Prompt IDs, question and expected answer per turn. Earlier turns hold the right answers, so the IDs are fixed."""
    corpus = json.loads((control.ROOT / "bench/profile_corpus.json").read_text())[0]["p"]
    require(tokenize(args, SYSTEM + USER.format(corpus)) == read_ids(REFERENCES / "chat-code.prompt.ids"), "the prompt text does not give #31's IDs")
    fixture = fixtures.load_long_context_fixture()
    probe, text, turns, start = fixture["probes"][0], SYSTEM, [], 0
    for end, index in TURNS:
        values = {"index": index, **fixtures.record_fields(fixture, index)}
        entries = "\n".join(fixtures.render_record(fixture, i) for i in range(start, end))
        text += USER.format((entries + "\n\n" if entries else "") + probe["question_template"].format(**values))
        turns.append({"ids": tokenize(args, text), "entries": end, "asked": index, "expected": probe["answer_template"].format(**values)})
        text += ANSWER.format(turns[-1]["expected"])
        start = end
    lengths = [len(turn["ids"]) for turn in turns]
    require(lengths[0] < 32768 < lengths[1] and lengths[3] < 81920 < lengths[4], f"the turns do not cross the marks: {lengths}")
    for before, after in zip(turns, turns[1:]):
        require(after["ids"][:len(before["ids"])] == before["ids"], "a turn does not continue the one before it")
    return turns


def conversation(args):
    args.out.mkdir(parents=True, exist_ok=True)
    turns = conversation_turns(args)
    vocabulary = GGUFFile(args.model).metadata["tokenizer.ggml.tokens"]
    for label, chosen in ((f"conversation{args.suffix}", turns), (f"conversation-fresh{args.suffix}", turns[-1:])):
        with Engine(args, label) as engine:
            engine.ready()
            results, wrong = engine.record.setdefault("turns", []), []
            for number, turn in enumerate(chosen):
                result = engine.generate(turn["ids"], 64)
                # The seals are plain ASCII, whose vocabulary entries are the text itself.
                answer = "".join(vocabulary[token] for token in result["tokens"]).removesuffix("<|im_end|>")
                correct = result["finish"] == "stop" and answer == turn["expected"]
                results.append({**result, **{key: turn[key] for key in ("entries", "asked", "expected")}, "answer": answer, "correct": correct})
                if not correct:
                    wrong.append(f"turn with {len(turn['ids'])} tokens: {answer!r}")
                require(number == 0 or result["reused"] > 0, "a later turn reused nothing, so the continued state was not tested")
            engine.quit()
            require(not wrong, "wrong answers: " + "; ".join(wrong))


def table_file(path, width, rows):
    """A GGUF v3 file that declares a BF16 n-gram table and holds only 64 KiB of zeros."""
    name = b"per_layer_token_embd.weight"
    header = struct.pack("<IIQQ", 0x46554747, 3, 1, 0) + struct.pack("<Q", len(name)) + name + struct.pack("<IQQIQ", 2, width, rows, 30, 0)
    path.write_bytes(header + bytes(-len(header) % 32) + bytes(65536))


def refusals(args):
    where = args.out / "tables"
    (where / "alone").mkdir(parents=True, exist_ok=True)
    alone = where / "alone" / args.model.name  # without the second shard beside it
    alone.unlink(missing_ok=True)
    alone.symlink_to(args.model)
    for name, width, rows in (("narrow", 64, 512), ("short", 128, 256), ("truncated", 128, 160003584)):
        table_file(where / f"{name}.gguf", width, rows)
    cases = {"no-table": {"model": alone, "table": False}, "missing-file": {"table": where / "absent.gguf"}, "other-model-file": {"table": args.model},
             "narrow": {"table": where / "narrow.gguf"}, "short": {"table": where / "short.gguf"}, "truncated": {"table": where / "truncated.gguf"}}
    for name, options in cases.items():
        with Engine(args, f"refusal-{name}{args.suffix}", **options) as engine:
            replies = []
            while line := engine.process.stdout.readline().decode(errors="replace"):
                replies.append(line.strip())
                if line.startswith("READY"):
                    break
            engine.record["replies"] = replies
            require(not any(line.startswith("READY") for line in replies), "the engine started")
            require(engine.violation is None, engine.violation)
            engine.record["exit_code"] = code = engine.process.wait(60)
            errors = [line for line in replies if line.startswith("ERR ")]
            require(code == 1 and len(errors) == 1, f"no clean refusal: exit code {code}, {replies}")
            require(any(word in errors[0] for word in ("per_layer_token_embd", "ple", "PLE", str(where), "tensor")), f"the reason is not the table: {errors[0]}")


def numbers(args):
    for name in sequences(args.only):
        label = f"numbers-{name}{args.suffix}"
        if finished(args, label):
            continue
        prompt, answer = (REFERENCES / f"{name}.{part}.ids" for part in ("prompt", "answer"))
        with Attempt(args, label, [args.engine, "--model", args.model, "--ple-gguf", args.table, "--max-context", args.ctx, *ENGINE, "--eos-ids", UNUSED_ID,
                                   "--tokens", f"@{prompt}", "--follow", f"@{answer}", "--max-new", STEPS, "--top-probs", 20]) as attempt:
            attempt.run_to_end()
            require(answer.read_text().strip() in attempt.log_path.read_text(errors="replace").splitlines(), "the engine did not follow the answer")


def logits(args):
    """The logits tool has no table option: it finds the same table file by the model's shard name."""
    for name in sequences(args.only):
        label = f"logits-{name}{args.suffix}"
        if finished(args, label):
            continue
        where = args.out / label
        where.mkdir(parents=True)
        forced = where / "force.ids"  # step 0 scores the prompt's last position, so the answer's last token is not fed
        forced.write_text(",".join(map(str, read_ids(REFERENCES / f"{name}.answer.ids")[:-1])) + "\n")
        with Attempt(args, label, [args.dump, args.model, "--tokens", f"@{REFERENCES / f'{name}.prompt.ids'}", "--decode", f"@{forced}", "--format", "raw",
                                   "--vocab", VOCABULARY, "--out", where, "--max-context", args.ctx, "--vram-reserve-mib", 2048]) as attempt:
            attempt.run_to_end()
            attempt.record["full_logits_sha256"] = {p.name: file_sha256(p) for p in sorted(where.glob("*.f32"))}


def score(args):
    """P is #31's HIP run, Q is Redrock; the noise floor is #31's HIP against its CPU run."""
    os.environ["US2_VOCAB"] = str(VOCABULARY)
    sys.path.insert(0, str(control.ROOT / "bench/correctness"))
    import numpy as np
    import references
    import score as scorer
    summary = json.loads((REFERENCES / "summary.json").read_text())["sequences"]
    record = passed_record(args, f"serve{args.suffix}")
    result, details = {}, {}
    for name in summary:
        passed_record(args, f"numbers-{name}{args.suffix}")
        reference = references.read_top20(REFERENCES / f"{name}.gpu.top20.tsv")
        engine = scorer.read_engine("poly", args.out / f"numbers-{name}{args.suffix}.log")
        require(len(engine) == len(reference) == STEPS, f"{name}: {len(engine)} engine steps")
        rows = []
        for (ids, p, _), (top, q) in zip(reference, engine):
            require(len(q) == 20 and all(np.isfinite(v) for v in q.values()), f"{name}: a step without 20 finite probabilities")
            rows.append((scorer.kl_bucketed(ids, p, q, 1.0 - sum(q.values()))[0], top == int(ids[0]), float(np.log(p[0] / p[1]))))
        floor, entry = summary[name]["hip_versus_cpu"], {}
        entry.update(prompt_tokens=summary[name]["prompt_tokens"], kl_top20_mean=float(np.mean([r[0] for r in rows])), floor_kl_top20_mean=floor["kl_top20_mean"],
                     kl_top20_max=max(r[0] for r in rows), top1_agree=sum(r[1] for r in rows) / STEPS, floor_top1_agree=floor["top1_agree"],
                     positions=sum(r[2] >= .5 for r in rows), floor_differs=len(floor["argmax_differs_at_gap_0.5"]),
                     differs=[{"step": i, "lead": round(r[2], 4)} for i, r in enumerate(rows) if r[2] >= .5 and not r[1]])
        full = args.out / f"logits-{name}{args.suffix}"
        if args.full:
            passed_record(args, f"logits-{name}{args.suffix}")
            p = scorer.load_full(args.full / f"{name}.gpu.full")
            q = np.concatenate([scorer.load_full(full / part) for part in ("prompt_logits.f32", "decode_logits.f32")])
            require(p.shape == q.shape == (STEPS, VOCABULARY) and np.isfinite(q).all(), f"{name}: full logits {q.shape}")
            values = []
            for a, b in zip(p, q):
                a, b = scorer.logsoftmax(a), scorer.logsoftmax(b)
                values.append(float((np.exp(a) * (a - b)).sum()))
            entry.update(kl_full_mean=float(np.mean(values)), floor_kl_full_mean=floor["kl_full_mean"])
        if name.startswith("chat-"):  # these answers are #31's own greedy ones, so free generation can be compared
            answer, tokens = read_ids(REFERENCES / f"{name}.answer.ids"), record["sequences"][name]["tokens"]
            step = next((i for i in range(STEPS) if answer[i] != tokens[i]), None)
            entry["generated"] = {"same_tokens": STEPS if step is None else step}
            if step is not None:
                ids, p, _ = reference[step]
                ranks = [int(i) for i in ids]
                entry["generated"].update(lead=round(float(np.log(p[0] / p[1])), 4), rank=ranks.index(tokens[step]) + 1 if tokens[step] in ranks else None)
        details[name] = entry
    every = list(details.values())
    generated = [e["generated"] for e in every if "generated" in e]
    result.update(sequences=len(every), steps=STEPS * len(every), kl_top20_mean=float(np.mean([e["kl_top20_mean"] for e in every])),
                  floor_kl_top20_mean=float(np.mean([e["floor_kl_top20_mean"] for e in every])), top1_agree=float(np.mean([e["top1_agree"] for e in every])),
                  positions=sum(e["positions"] for e in every), differs=sum(len(e["differs"]) for e in every), differs_limit=sum(e["floor_differs"] for e in every),
                  largest_differing_lead=max((d["lead"] for e in every for d in e["differs"]), default=0),
                  generated_identical=sum("rank" not in g for g in generated), generated_ranks=sorted(g["rank"] or 0 for g in generated if "rank" in g),
                  generated_diverging_at_lead=sum(g.get("lead", 0) >= .5 for g in generated))
    if args.full:
        result.update({key: float(np.mean([e[key] for e in every])) for key in ("kl_full_mean", "floor_kl_full_mean")})
    result.update(T2=result["kl_top20_mean"] <= 1.5 * result["floor_kl_top20_mean"], T1=result["differs"] <= result["differs_limit"],
                  T1_version_1=not result["differs"], generated_tokens=all(0 < rank <= 5 for rank in result["generated_ranks"]))
    (args.dest or args.out / f"score{args.suffix}.txt").write_text(json.dumps({"result": result, "sequences": details}, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return result["T1"] and result["T2"] and result["generated_tokens"]


def collect(args):
    records = [{**json.loads(p.read_text()), "log_sha256": control.digest(p.with_suffix(".log").read_bytes())} for p in args.out.glob("*.json")]
    records.sort(key=lambda r: r["started"])
    args.dest.write_text(json.dumps(records, indent=1).replace(str(Path.home()), "~") + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="mode", required=True)
    resolved = lambda p: Path(p).resolve()  # noqa: E731
    for action in (identify, serve, conversation, refusals, numbers, logits):
        command = commands.add_parser(action.__name__)
        command.set_defaults(action=action)
        command.add_argument("--gpu", required=True, help="ROCr UUID (GPU-...)")
        for option in ("engine", "table", "out"):
            command.add_argument(f"--{option}", type=resolved, required=True)
        command.add_argument("--dump", type=resolved, required=action in (identify, logits), help="poly_logits_dump, from the same source and flags")
        command.add_argument("--tokenizer", type=resolved, required=action is conversation, help="the control's llama-tokenize")
        command.add_argument("--model", type=lambda p: Path(p).absolute(), required=True)
        command.add_argument("--ctx", type=int, default=131072)
        command.add_argument("--only", nargs="*")
        command.add_argument("--suffix", default="", help="names a repeat")
    command = commands.add_parser("score")
    command.set_defaults(action=score)
    command.add_argument("out", type=Path)
    command.add_argument("dest", type=Path, nargs="?")
    command.add_argument("--suffix", default="")
    command.add_argument("--full", type=Path, help="the directory with #31's full logits, to compare the logits runs too")
    command = commands.add_parser("collect")
    command.set_defaults(action=collect)
    command.add_argument("out", type=Path)
    command.add_argument("dest", type=Path)
    args = parser.parse_args()
    if hasattr(args, "engine"):
        args.bin = args.engine.parent  # what the #31 runner shows inside the sandbox
    passed = args.action(args)
    sys.exit(1 if control.Attempt.unsuccessful or passed is False else 0)


if __name__ == "__main__":
    main()
