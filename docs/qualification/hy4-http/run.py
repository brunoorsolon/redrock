#!/usr/bin/env python3
"""Run Hy4 through Redrock's real HTTP adapter, reusing the #43 proof workflow."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

QUAL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("qwen4_http", QUAL / "qwen4-http/run.py")
http = importlib.util.module_from_spec(spec)
spec.loader.exec_module(http)
run = http.run
require = http.require
run.ISSUE, run.ALIAS, run.ATTEMPT_SECONDS = 42, "hy4", 3540
# Bound candidate VRAM conservatively by limiting the whole device to the lower cap.
run.VRAM_CAP = 25 * run.GIB
run.IDLE_VRAM = 128 * 1024**2
run.CODING_SECONDS = 5340
CHUNK = 4096
PLACEMENT = {
    "OMP_NUM_THREADS": "8", "HY4_CPU_THREADS": "8", "HY4_CPU_EXPERTS": "1",
    "HY4_EXPERT_VRAM_GB": "12", "HY4_RAM_BUDGET_GB": "52", "HY4_KV_HOST": "0",
    "HY4_KV_NO_GROW": "1", "HY4_ENGRAM_ODIRECT": "1",
}
RETRIEVAL = tuple(test for test in run.SCORED if test.startswith("retrieval-"))


class Server(http.Server):
    def __init__(self, args, label, ctx, extra=(), **options):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.fixture = args.mode == "fit"
        self.engram = args.model.with_name("Hy4-Flash-Engram-Q8.strata")
        self.gtt_baseline = None
        self.samples = None
        cache = 0 if self.fixture or args.mode == "cold" or getattr(args, "no_reuse", False) else 1
        engine = args.fit_engine if self.fixture else args.bin / "strata-hy4"
        run.Attempt.__init__(self, args, label, [
            args.bin / "unbiased-strata", "--engine", engine, "-m", args.model,
            "--host", "127.0.0.1", "--port", self.port, "--alias", run.ALIAS, "--jinja",
            "--", "--engram", self.engram, "--ctx", ctx, "--chunk", CHUNK,
            "--draft", "off", "--session-reuse", cache,
        ], env={**PLACEMENT, "HY4_EXPERT_VRAM_GB": str(args.expert_vram), "LD_LIBRARY_PATH": str(args.rocr)},
            gpu=not self.fixture, **options)
        self.peak.update(swap=0, host_model_proxy=0)
        self.record.update(context=ctx, session_reuse=bool(cache), fixture_only=self.fixture)
        self.record["limits"].update(device_authorized=28 * run.GIB, host_model_tiers=60 * run.GIB,
                                     available_start_floor=75 * run.GIB, deadline=args.deadline)

    def __enter__(self):
        try:
            if not self.fixture:
                require(int(time.time()) + self.seconds + 60 < self.args.deadline, "insufficient time before mission deadline")
                require(self.args.model.stat().st_size == 62030467072 and self.engram.stat().st_size == 67584905216,
                        "not the verified native input pair")
                require(run.available() >= 75 * run.GIB, "below 75 GiB start headroom")
                require(int((self.gpu.path / "gpu_busy_percent").read_text()) == 0, "R9700 is busy")
                self.gtt_baseline = self.gpu.used("gtt")
                if self.args.mode == "cold":
                    for path in (self.args.model, self.engram):
                        with path.open("rb") as file:
                            os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
                    self.record["storage"] = "targeted POSIX_FADV_DONTNEED on both inputs; no global page-cache drop"
                else:
                    self.record["storage"] = "uncontrolled OS cache; native Engram direct I/O"
        except (OSError, RuntimeError) as error:
            self.record.update(outcome="refused", failure_stage="admission", failure=str(error), process_started=False)
            self.log_path.write_text(f"not started: {error}\n")
            self.save()
            raise
        return super().__enter__()

    def processes(self):
        data = super().processes()
        require(int((self.cgroup / "memory.max").read_text()) == run.MEMORY_CAP, "cgroup memory cap missing")
        data["swap"] = int((self.cgroup / "memory.swap.current").read_text())
        require(int((self.cgroup / "memory.swap.max").read_text()) == 0 and not data["swap"], "cgroup swap detected or not disabled")
        if not self.fixture:
            data["host_model_proxy"] = data["process_rss"] + max(0, self.gpu.used("gtt") - self.gtt_baseline)
            require(data["host_model_proxy"] <= 60 * run.GIB, "host model-tier RSS+GTT bound exceeded")
        self.samples = data
        return data

    def ready(self):
        super().ready()
        require(self.cgroup is not None and self.samples is not None, "no live scope telemetry")
        props = json.load(run.urlopen(self.url + "/props", timeout=10))
        require(props["engine"] == "strata-hy4", "adapter did not select Hy4")
        self.record["chat_template_sha256"] = run.digest(props["chat_template"])
        self.record["build_info"] = props["build_info"]
        return self

    def save(self):
        peak = self.record.get("peak_bytes")
        if peak and peak["device_vram_after"] > self.baseline_vram + run.GIB // 4:
            self.record.update(outcome="failed", failure_stage="teardown", failure="VRAM did not return to baseline")
        super().save()


def settings():
    return {**run.fixtures.load_manifest()["report_card"]["sampling"], "min_p": 0, "repeat_penalty": 1}


def prompt_identity(server, body):
    prompt, ids = server.render(body)
    effort = body.get("reasoning_effort")
    suffix = "<think:opensource></think:opensource>" if effort == "none" else "<think:opensource>"
    require(prompt.endswith(suffix), f"template did not apply {effort}: {prompt[-160:]!r}")
    return {"prompt_sha256": run.digest(prompt), "prompt_ids_sha256": run.digest(",".join(map(str, ids))),
            "prompt_tokens": len(ids), "message_sha256": run.digest(json.dumps(body["messages"], ensure_ascii=False))}


def fit(args):
    fixture = run.fixtures.load_long_context_fixture()
    rules = run.fixtures.load_manifest()["report_card"]
    off = {"temperature": 0, "reasoning_effort": "none"}
    budget = rules["long_context_output_reserve_tokens"] if not args.no_reuse else fixture["input_builder"]["output_reserve_tokens"]
    sampling = off if args.no_reuse else settings()
    with Server(args, args.label, args.ctx, seconds=120) as server:
        server.ready()

        def identify(text):
            return prompt_identity(server, {**sampling, "messages": [{"role": "user", "content": text}]})

        def tokens(count):
            if count * 40 > args.ctx:  # Every ledger record has more than 40 tokens, as in #43.
                return count * 40
            return max(identify(text)["prompt_tokens"] for text in run.fixtures.rendered_prompts(fixture, count).values())

        count, largest = run.fixtures.fit_record_count(fixture, args.ctx, tokens, budget)
        frozen = {"context": args.ctx, "output_reserve": budget, "sampling": sampling, "prefix_record_count": count,
                  "longest_prompt_tokens": largest, "occupancy": largest / args.ctx,
                  "requests": {name: identify(text) for name, text in run.fixtures.rendered_prompts(fixture, count).items()}}
        server.record["frozen"] = frozen
        args.freeze.open("x").write(json.dumps(frozen, indent=2) + "\n")


def retrieval(args):
    """Run one frozen request. One server per attempt so a failure cannot omit later questions."""
    fixture = run.fixtures.load_long_context_fixture()
    rules = run.fixtures.load_manifest()["report_card"]
    frozen = json.loads(args.freeze.read_text())
    count = frozen["prefix_record_count"]
    expected = next(query["answer"] for query in run.fixtures.probe_queries(fixture, count) if query["name"] == args.test)
    text = run.fixtures.rendered_prompts(fixture, count)[args.test]
    body = {**frozen["sampling"], "messages": [{"role": "user", "content": text}], "seed": args.seed,
            "max_tokens": rules["max_tokens"][args.test], "cache_prompt": not args.no_reuse}
    with Server(args, args.label, args.ctx) as server:
        server.record.update(freeze_sha256=run.digest(args.freeze.read_bytes()), occupancy=frozen["occupancy"],
                             prefix_record_count=count, longest_prompt_tokens=frozen["longest_prompt_tokens"])
        server.ready()
        entry = {"test": args.test, "context": args.ctx, "seed": args.seed, "expected": expected, "passed": False}
        server.record["unscored" if args.no_reuse else "scored"] = [entry]
        identity = prompt_identity(server, body)
        require(frozen["context"] == args.ctx and identity == frozen["requests"][args.test], "rendered prompt changed after freeze")
        entry.update(identity, **server.chat(body))
        entry["passed"] = entry["message"]["content"].strip() == expected
        server.finish()
        require(entry["passed"], f"wrong answer: {entry['message']['content'][:300]!r}")


def storage(args):
    with Server(args, args.label, args.ctx) as server:
        server.ready()
        body = {"messages": [{"role": "user", "content": "Reply with exactly: ready"}],
                "reasoning_effort": "none", "temperature": 0, "max_tokens": 32, "cache_prompt": False}
        server.record["answer"] = server.chat(body)
        server.finish()


def main():
    run.Server = http.Server = Server
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("fit", "retrieval", "interface", "tool", "scored", "coding", "cold", "warm", "generate"))
    http.add_common.__defaults__[0](parser)
    parser.add_argument("--rocr", type=Path, required=True)
    parser.add_argument("--deadline", type=int, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--ctx", type=int, required=True)
    parser.add_argument("--expert-vram", type=int, choices=(9, 12), default=9)
    parser.add_argument("--freeze", type=Path)
    parser.add_argument("--fit-engine", type=Path)
    parser.add_argument("--no-reuse", action="store_true")
    parser.add_argument("--test", choices=RETRIEVAL)
    parser.add_argument("--only", nargs="+", choices=("tool", "recovery"))
    parser.add_argument("--seed", type=int)
    parser.add_argument("--seeds", nargs="+", type=int, default=[7, 8, 9])
    parser.add_argument("--task")
    parser.add_argument("--image")
    args = parser.parse_args()
    if args.mode == "scored" and not args.only:
        parser.error("use retrieval with a frozen prompt for retrieval tests")
    actions = {"fit": fit, "retrieval": retrieval, "interface": http.interface, "tool": run.tool,
               "scored": run.scored, "coding": run.coding, "cold": storage, "warm": storage, "generate": run.generate}
    actions[args.mode](args)
    return bool(run.Attempt.unsuccessful)


if __name__ == "__main__":
    sys.exit(main())
