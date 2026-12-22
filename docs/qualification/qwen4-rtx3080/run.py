#!/usr/bin/env python3
"""Bounded, offline runs of Redrock's Qwen4 engine on the RTX 3080 (#64). Never downloads anything.

run.py functional|long|speed ...   through the real HTTP adapter
run.py numbers ...                 the engine alone, on #67's reference token IDs
run.py score <out> [dest]          compare the numbers runs with #67 under the tolerance in ../qwen4-rtx3080.md;
                                  with --suffix, score a repeat and compare it with the first run too
run.py collect <out> <dest>        join every attempt's record into one file, with its log's SHA-256

Limits, attempt records and request timing come from the #67 runner, so both arms are measured the same way.
"""
import argparse
import http.client
import json
import os
from pathlib import Path
import re
import signal
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
CONTROL = HERE.parent / "qwen4-cuda-control"
sys.path.insert(0, str(CONTROL))
import run as control  # noqa: E402

fixtures = control.fixtures
# The limits approved for #64: #67's memory limits, 30 minutes per attempt and 4 hours in total.
control.ATTEMPT_SECONDS = 1800
TOTAL_SECONDS = 4 * 3600
STOP_SECONDS = 90  # the most an attempt can take to stop after its limit
# Drafting off as in the control. The reserve keeps the engine, which otherwise fills the card, under the 19 GiB limit;
# with 1536 it reached 19.22 GiB at 262,144 tokens of context.
ENGINE = ("--no-draft", "--lookup", 0, "--window", 1, "--vram-reserve-mib", 2048)
READY = {"messages": [{"role": "user", "content": "Reply with exactly: ready"}], "reasoning_effort": "none",
         "temperature": 0, "max_tokens": 32, "cache_prompt": False}
COUNT = {**READY, "messages": [{"role": "user", "content": "Count from 1 to 1000, printing every integer in order."}]}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


class Tree(control.Attempt):
    """Adds the whole process tree's memory and disk reads: the engine is the adapter's child."""
    def __enter__(self):
        # An attempt starts only if a full one, with the time to stop it, still fits in the total.
        spent = sum(json.loads(p.read_text()).get("seconds", 0) for p in self.args.out.glob("*.json"))
        if spent + control.ATTEMPT_SECONDS + STOP_SECONDS > TOTAL_SECONDS:
            error = control.Refused(f"{spent:.0f} of {TOTAL_SECONDS} seconds used: a full attempt no longer fits")
            self.not_started("admission", error)
            raise error
        super().__enter__()
        self.tree = {"rss": 0, "rss_anon": 0, "disk_read": 0}
        self.tree_thread = threading.Thread(target=self.sample_tree, daemon=True)
        self.tree_thread.start()
        return self

    def sample_tree(self):
        while not self.stopped.wait(.1):
            total = dict.fromkeys(self.tree, 0)
            try:
                group = Path(f"/proc/{self.process.pid}/cgroup").read_text().strip().split("::")[-1]
                if self.unit not in group:
                    continue
                for pid in Path(f"/sys/fs/cgroup{group}/cgroup.procs").read_text().split():
                    status = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines())
                    io = dict(line.split(": ") for line in Path(f"/proc/{pid}/io").read_text().splitlines())
                    for key, value in (("rss", status.get("VmRSS", "0 kB")), ("rss_anon", status.get("RssAnon", "0 kB"))):
                        total[key] += int(value.split()[0]) * 1024
                    total["disk_read"] += int(io["read_bytes"])
            except (OSError, ValueError):
                continue
            self.tree = {key: max(self.tree[key], total[key]) for key in total}

    def __exit__(self, *error):
        self.record["process_tree_peak_bytes"] = self.tree
        return super().__exit__(*error)


class Server(Tree, control.Server):
    """The HTTP adapter with the Qwen4 engine as its child, on loopback."""
    def __init__(self, args, label, ctx, extra=()):
        super().__init__(args, label, ctx)
        at = self.command.index(str(args.bin / "llama-server"))
        port = self.url.rsplit(":", 1)[1]
        command = [args.adapter, "--engine", args.engine, "-m", args.model, "--host", "127.0.0.1", "--port", port, "--jinja",
                   "--parallel", 1, "--alias", "qwen4", "--", "--max-context", ctx, *ENGINE, *extra]
        self.command[at:] = map(str, command)
        self.record["command"] = [str(c) for c in command]

    def ready(self):
        super().ready()
        with urlopen(self.url + "/props", timeout=10) as response:
            props = json.load(response)
        self.record["served_context"] = props["default_generation_settings"]["n_ctx"]
        self.record["chat_template_sha256"] = control.digest(props["chat_template"])
        require(self.record["served_context"] == self.record["context"],
                f"the engine allocated {self.record['served_context']} tokens, not {self.record['context']}")
        return self

    def text(self):
        return self.log_path.read_text(errors="replace")

    def finish(self):
        drafts = re.findall(r"DONE produced=\d+ .* drafts=(\d+)/(\d+) ", self.text())
        self.record["requests_finished"] = len(drafts)
        require(drafts and set(drafts) == {("0", "0")}, f"drafting is not provably off: {set(drafts)}")

    def fresh(self, body):
        """A request that reads its whole prompt. The adapter ignores cache_prompt false and the engine always reuses what
        matches, so an unrelated request goes first; only the chat template's opening may then be reused."""
        self.chat({**READY, "max_tokens": 1})
        result = self.chat(body)
        require(result["engine_timings"], "the request ended without a result")
        require(result["engine_timings"]["cache_n"] < 16, f"{result['engine_timings']['cache_n']} prompt tokens were reused")
        return result

    def deltas(self, body):
        """Every streamed delta that carries text, in order, as (field, text)."""
        with urlopen(Request(self.url + "/v1/chat/completions", json.dumps({**body, "stream": True}).encode(),
                             {"Content-Type": "application/json"}), timeout=control.ATTEMPT_SECONDS) as response:
            for line in response:
                if line.startswith(b"data: {"):
                    event = json.loads(line[6:])
                    require("error" not in event, f"stream error: {event.get('error')}")
                    for choice in event.get("choices", []):
                        for field in ("reasoning_content", "content"):
                            if choice.get("delta", {}).get(field):
                                yield field, choice["delta"][field]

    def cancelled(self):
        return self.text().count("finish=cancel")

    def wait_cancel(self, before, seconds):
        start = time.monotonic()
        while self.cancelled() <= before:
            require(time.monotonic() - start < seconds, f"the engine did not report the cancellation within {seconds} seconds")
            require(self.process.poll() is None, "the server ended after a cancellation")
            time.sleep(.05)
        return round(time.monotonic() - start, 3)


def answer(result):
    return (result["message"]["content"] or "").strip()


def functional(args):
    """Every HTTP behaviour the ticket names, then a stop, a check that the card is free again, and a second start."""
    with Server(args, args.label, args.ctx) as server:
        server.ready()
        checks = server.record["checks"] = {}

        streamed = list(server.deltas({**READY, "messages": [{"role": "user", "content": "Write one sentence about rivers."}], "max_tokens": 64}))
        checks["streamed_text"] = {"deltas": len(streamed), "text": "".join(t for _, t in streamed)}
        require(len(streamed) > 3 and {f for f, _ in streamed} == {"content"}, "text did not arrive as several content deltas")

        checks["reasoning"] = {}
        question = {**READY, "messages": [{"role": "user", "content": "What is 17 * 23? Reply with the number only."}], "max_tokens": 2048}
        for effort in ("none", "low", "high"):
            result = checks["reasoning"][effort] = server.chat({**question, "reasoning_effort": effort})
            thought = result["message"].get("reasoning_content") or ""
            require(bool(thought.strip()) == (effort != "none"), f"reasoning with effort {effort}: {thought[:80]!r}")
            require("think>" not in thought + answer(result) and answer(result) == "391", f"answer with effort {effort}: {answer(result)!r}")

        fixture = fixtures.load_tool_fixture()
        first = checks["tool_call"] = server.chat(fixture["request"])
        calls, expected = first["message"].get("tool_calls", []), fixture["expected_tool_call"]
        require(len(calls) == 1 and calls[0]["function"]["name"] == expected["name"] and
                json.loads(calls[0]["function"]["arguments"]) == expected["arguments"], f"wrong tool call: {calls}")
        followup = {k: v for k, v in fixture["followup"].items() if k not in ("messages", "expected_content_substring")}
        second = checks["tool_continuation"] = server.post("/v1/chat/completions", {**followup, "tools": fixture["request"]["tools"], "messages": [
            *fixture["request"]["messages"], first["message"],
            {"role": "tool", "tool_call_id": calls[0]["id"], "content": fixture["tool_result_content"]}, *fixture["followup"]["messages"]]})
        require(fixture["followup"]["expected_content_substring"] in (second["choices"][0]["message"].get("content") or ""),
                "the continuation lost the tool result")

        limited = checks["output_limit"] = server.chat({**COUNT, "max_tokens": 8})
        require(limited["usage"]["completion_tokens"] == 8 and limited["finish_reason"] == "length", "the output limit was not kept")

        def ledger(tokens):
            """A counting request whose prompt has just under this many tokens."""
            document = fixtures.document_text(fixtures.load_long_context_fixture(), tokens // 40)
            ids = server.post("/tokenize", {"content": document, "add_special": False, "parse_special": False})["tokens"]
            text = server.post("/detokenize", {"tokens": ids[:tokens - 100]})["content"]
            return {**COUNT, "messages": [{"role": "user", "content": text + "\n\nIgnore the ledger. Count from 1 to 1000, printing every integer in order."}]}

        full = checks["context_limit"] = server.chat({**ledger(args.ctx - 128), "max_tokens": 4096})
        used = full["usage"]["prompt_tokens"] + full["usage"]["completion_tokens"]
        require(full["finish_reason"] == "length" and args.ctx - 16 <= used <= args.ctx, f"generation at the context limit used {used} tokens")
        try:
            server.post("/v1/chat/completions", ledger(args.ctx + 512))
        except HTTPError as error:
            checks["context_refusal"] = {"status": error.code, "body": json.loads(error.read())}
            require(error.code == 400 and checks["context_refusal"]["body"]["error"]["type"] == "exceed_context_size_error",
                    f"wrong refusal: {checks['context_refusal']}")
        else:
            raise RuntimeError("a prompt longer than the context was not refused")

        checks["cancellation"] = {}
        before, stream = server.cancelled(), server.deltas({**COUNT, "max_tokens": 4096})
        for _ in range(20):
            next(stream)
        stream.close()
        checks["cancellation"]["while_writing_seconds"] = server.wait_cancel(before, 20)
        checks["cancellation"]["next_request"] = server.chat(READY)
        require(answer(checks["cancellation"]["next_request"]) == "ready", "the request after a cancelled answer failed")
        before = server.cancelled()
        # Cancelled two seconds into reading a long prompt.
        connection = http.client.HTTPConnection("127.0.0.1", int(server.url.rsplit(":", 1)[1]))
        connection.request("POST", "/v1/chat/completions", json.dumps({**ledger(min(args.ctx, 65536) - 4096), "stream": True}),
                           {"Content-Type": "application/json"})
        time.sleep(2)
        connection.sock.close() if connection.sock else None
        connection.close()
        checks["cancellation"]["while_reading_seconds"] = server.wait_cancel(before, 60)
        checks["cancellation"]["next_request_after_reading"] = server.chat(READY)
        require(answer(checks["cancellation"]["next_request_after_reading"]) == "ready", "the request after a cancelled prompt failed")
        server.finish()

        pids = Path("/sys/fs/cgroup" + Path(f"/proc/{server.process.pid}/cgroup").read_text().strip().split("::")[-1]) / "cgroup.procs"
        require(len(pids.read_text().split()) == 2, "expected the adapter and one engine")
        os.kill(server.process.pid, signal.SIGTERM)  # the adapter alone, as a service manager's main process
        stop = time.monotonic()
        code = server.process.wait(30)
        left = pids.read_text().split() if pids.exists() else []
        checks["stop"] = {"exit_code": code, "seconds": round(time.monotonic() - stop, 3), "processes_left": len(left),
                          "device_vram_after": server.gpu.used(), "device_vram_before_start": server.baseline_vram}
        require(code == 0 and not left and checks["stop"]["device_vram_after"] <= server.baseline_vram + 64 * 2**20, f"stop: {checks['stop']}")
    if server.record["outcome"] != "passed":
        return
    with Server(args, args.label + "-restart", args.ctx) as server:
        server.ready()
        server.record["answer"] = server.chat(READY)
        require(answer(server.record["answer"]) == "ready", "the restarted server gave a wrong answer")
        server.finish()


def long_context(args):
    """#67's long-context requests at one size: the same prompts, graded without prompt cache, then repeated with it."""
    fixture = fixtures.load_long_context_fixture()
    request = {k: v for k, v in fixture["request"].items() if k not in ("method", "stream", "cache_prompt")}
    reference = next((a for a in json.loads((CONTROL / "attempts.json").read_text())
                      if a["label"] == f"long-{args.ctx}" and "without_prompt_cache" in a), None)
    with Server(args, args.label, args.ctx) as server:
        server.ready()

        def body(text):
            return {**request, "messages": [{"role": "user", "content": text}]}

        def tokens(count):
            if count * 40 > args.ctx:
                return count * 40
            return max(len(server.render(body(text))[1]) for text in fixtures.rendered_prompts(fixture, count).values())

        count, longest = fixtures.fit_record_count(fixture, args.ctx, tokens)
        texts = fixtures.rendered_prompts(fixture, count)
        server.record.update(prefix_record_count=count, longest_prompt_tokens=longest, occupancy=longest / args.ctx)
        wrong = []
        for cached in (False, True):
            results = server.record["with_prompt_cache" if cached else "without_prompt_cache"] = []
            for index, query in enumerate(fixtures.probe_queries(fixture, count)):
                prompt, ids = server.render(body(texts[query["name"]]))
                result = (server.chat if cached else server.fresh)({**body(texts[query["name"]]), "cache_prompt": cached})
                same = reference and reference["without_prompt_cache"][index]["prompt_ids_sha256"] == control.ids_digest(ids)
                result.update(name=query["name"], expected=query["answer"], prompt_sha256=control.digest(prompt), prompt_tokens=len(ids),
                              prompt_ids_sha256=control.ids_digest(ids), same_token_ids_as_control=same, correct=answer(result) == query["answer"])
                results.append(result)
                if not result["correct"]:
                    wrong.append(f"{query['name']} ({'cached' if cached else 'uncached'}): {result['message']['content']!r}")
                require(result["usage"]["prompt_tokens"] == len(ids), "the engine read another number of prompt tokens")
        text = fixtures.document_text(fixture, count) + "\n\nIgnore the ledger. Count from 1 to 1000, printing every integer in order."
        server.record["decode_at_full_context"] = server.chat({**body(text), "max_tokens": 256, "cache_prompt": True})
        server.record["retrieval_correct"] = all(r["correct"] for key in ("without_prompt_cache", "with_prompt_cache")
                                                 for r in server.record[key] if r["name"] != "retrieval-use")
        server.finish()
        if wrong:
            raise RuntimeError("wrong answers: " + "; ".join(wrong))


def speed(args):
    """Startup, then the control's short generation request three times; with --cold, from storage."""
    if args.cold:
        control.evict(control.shards(args.model))
    with Server(args, args.label, args.ctx) as server:
        server.record["storage"] = "cold: both model files evicted from the page cache" if args.cold else "warm page cache, not controlled"
        server.ready()
        server.record["runs"] = [server.fresh({**COUNT, "max_tokens": 256}) for _ in range(3)]
        server.finish()


def numbers(args):
    """Each reference sequence through the engine: #67's prompt IDs, its answer IDs forced, the top 20 printed at every step."""
    for path in sorted(CONTROL.glob("references/*.prompt.ids"), key=lambda p: p.stat().st_size):
        name = path.name.removesuffix(".prompt.ids")
        label = f"numbers-{name}{args.suffix}"
        if (args.only and name not in args.only) or (args.out / f"{label}.json").exists():
            continue
        # An end token in the forced answer must not stop it early, so an unused ID stands in as the only end token.
        with Tree(args, label, [args.engine, "--model", args.model, "--max-context", args.ctx, *ENGINE, "--eos-ids", 248319,
                                "--tokens", f"@{path}", "--follow", f"@{path.with_name(name + '.answer.ids')}", "--max-new", 128,
                                "--top-probs", 20]) as attempt:
            attempt.run_to_end()
            text = attempt.log_path.read_text(errors="replace")
            require(path.with_name(f"{name}.answer.ids").read_text().strip() in text.splitlines(), "the engine did not follow the answer")
            attempt.record["engine_summary"] = next(l for l in text.splitlines() if l.startswith("prompt "))


def score(args):
    """The predeclared comparison: P is #67's CUDA run, Q is Redrock, and the noise floor is #67's CUDA against its CPU run."""
    import numpy as np
    sys.path.insert(0, str(control.ROOT / "bench/correctness"))
    import references
    import score as scorer
    summary = json.loads((CONTROL / "references/summary.json").read_text())["sequences"]
    sequences, paired = {}, []
    for name in summary:
        engine = scorer.read_engine("poly", args.out / f"numbers-{name}{args.suffix}.log")
        reference = references.read_top20(CONTROL / f"references/{name}.gpu.top20.tsv")
        require(len(engine) == len(reference) == 128, f"{name}: {len(engine)} engine steps")
        rows = []
        for (ids, probabilities, _), (top, q) in zip(reference, engine):
            kl, missing = scorer.kl_bucketed(ids, probabilities, q, 1.0 - sum(q.values()))
            rows.append({"kl": kl, "missing": missing, "same": top == int(ids[0]), "lead": float(np.log(probabilities[0] / probabilities[1]))})
        floor = summary[name].get("cuda_versus_cpu")
        sequences[name] = {"prompt_tokens": summary[name]["prompt_tokens"], "kl_top20_mean": float(np.mean([r["kl"] for r in rows])),
                           "largest_steps": [{"step": i, "kl": float(rows[i]["kl"])} for i in sorted(range(128), key=lambda i: -rows[i]["kl"])[:2]],
                           "floor_kl_top20_mean": floor and floor["kl_top20_mean"], "top1_agree": sum(r["same"] for r in rows) / 128,
                           "missing_ids": sum(r["missing"] for r in rows), "positions_with_lead_0.5": sum(r["lead"] >= .5 for r in rows),
                           "differs_at_lead_0.5": [{"step": i, "lead": round(r["lead"], 4)} for i, r in enumerate(rows) if r["lead"] >= .5 and not r["same"]]}
        if args.suffix:  # how far this run is from the engine's own first run
            first = scorer.read_engine("poly", args.out / f"numbers-{name}.log")
            kls = [scorer.kl_bucketed(list(p), np.array(list(p.values())), q, 1.0 - sum(q.values()))[0] for (_, p), (_, q) in zip(first, engine)]
            sequences[name]["against_first_run"] = {"identical": first == engine, "kl_top20_mean": float(np.mean(kls)), "kl_top20_max": max(kls),
                                                    "same_top_token": sum(a[0] == b[0] for a, b in zip(first, engine))}
        if floor:
            paired.append((sequences[name], floor))
    floor = float(np.mean([f["kl_top20_mean"] for _, f in paired]))
    kl = float(np.mean([s["kl_top20_mean"] for s, _ in paired]))
    leads = [d["lead"] for s, _ in paired for d in s["differs_at_lead_0.5"]]
    floor_leads = [d["cuda_gap"] for _, f in paired for d in f["argmax_differs_at_gap_0.5"]]
    result = {"paired_sequences": len(paired), "steps": 128 * len(paired), "kl_top20_mean": kl, "floor_kl_top20_mean": floor,
              "kl_limit": 1.5 * floor, "top1_agree": float(np.mean([s["top1_agree"] for s, _ in paired])),
              "positions_with_lead_0.5": sum(s["positions_with_lead_0.5"] for s, _ in paired), "differs_at_lead_0.5": len(leads),
              "differs_limit": int(1.5 * len(floor_leads)), "largest_differing_lead": max(leads, default=0),
              "lead_limit": 1.5 * max(floor_leads)}
    result["kl_gate"] = kl <= result["kl_limit"]
    result["top_token_gate"] = len(leads) <= result["differs_limit"] and result["largest_differing_lead"] <= result["lead_limit"]
    result["frozen_T1"] = not leads
    if args.suffix:
        own = [s["against_first_run"] for s in sequences.values()]
        result["against_first_run"] = {"sequences": len(own), "identical": sum(o["identical"] for o in own),
                                       "kl_top20_mean": float(np.mean([o["kl_top20_mean"] for o in own])),
                                       "kl_top20_max": max(o["kl_top20_max"] for o in own),
                                       "same_top_token": sum(o["same_top_token"] for o in own), "steps": 128 * len(own)}
    text = json.dumps({"result": result, "sequences": sequences}, indent=2) + "\n"
    (args.dest or args.out / f"numbers-score{args.suffix}.txt").write_text(text)
    print(json.dumps(result, indent=2))


def collect(args):
    records = [{**json.loads(p.read_text()), "log_sha256": control.digest(p.with_suffix(".log").read_bytes())} for p in args.out.glob("*.json")]
    records.sort(key=lambda r: r["started"])
    args.dest.write_text(json.dumps(records, indent=1).replace(str(Path.home()), "~") + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="mode", required=True)
    for name, action in (("functional", functional), ("long", long_context), ("speed", speed), ("numbers", numbers)):
        command = commands.add_parser(name)
        command.set_defaults(action=action, bin=Path("/"))
        command.add_argument("--gpu", required=True, help="GPU UUID (GPU-...) from nvidia-smi -L")
        for option in ("engine", "adapter", "out"):
            command.add_argument(f"--{option}", type=lambda p: Path(p).resolve(), required=option != "adapter" or name != "numbers")
        command.add_argument("--model", type=lambda p: Path(p).absolute(), required=True)
        command.add_argument("--ctx", type=int, required=True)
        if name == "numbers":
            command.add_argument("--only", nargs="*")
            command.add_argument("--suffix", default="", help="names a repeat")
        else:
            command.add_argument("--label", required=True)
        if name == "speed":
            command.add_argument("--cold", action="store_true")
    command = commands.add_parser("score")
    command.set_defaults(action=score)
    command.add_argument("out", type=Path)
    command.add_argument("dest", type=Path, nargs="?")
    command.add_argument("--suffix", default="")
    command = commands.add_parser("collect")
    command.set_defaults(action=collect)
    command.add_argument("out", type=Path)
    command.add_argument("dest", type=Path)
    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
