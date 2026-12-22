#!/usr/bin/env python3
"""Bounded, offline runs of the pinned llama.cpp/HIP control with Hy4-Flash on the R9700 (#32). Never downloads anything.

The commands, attempt records and grading are those of the Qwen4 control (#31), whose runner this configures:
  control.py start|generate|tool|long|coding|bench ...        see ../qwen4-hip-control/run.py
  control.py references inputs|run|compact|verify ...         see ../qwen4-hip-control/references.py
What differs is the expert placement, the time limit and how the chat template spells "no reasoning".
"""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "qwen4-hip-control"))
import run  # noqa: E402

run.ISSUE, run.ALIAS = 32, "hy4"
run.ATTEMPT_SECONDS = 3600  # approved for #32; the memory limits are those of #31
VOCABULARY = "120832"


def spell(body):
    """The template knows only high (its default) and no_think. The server drops "none", which would leave reasoning on."""
    return {**body, "reasoning_effort": "no_think"} if body.get("reasoning_effort") == "none" else body


class Server(run.Server):
    """Routed experts in pinned system memory with a cache of them on the GPU; everything else as in #31."""
    def __init__(self, args, label, ctx, extra=(), **options):
        super().__init__(args, label, ctx, ("--cpu-moe", "--moe-cache-mib", args.moe_cache_mib, "--load-mode", "none",
                                            "--batch-size", max(2048, args.ubatch), *extra), **options)
        self.record["reasoning_effort_none_sent_as"] = "no_think"

    def post(self, path, body):
        return super().post(path, spell(body))

    def chat(self, body, cancel_after=None):
        return super().chat(spell(body), cancel_after)


def add_common(command, base=run.add_common):
    base(command)
    command.add_argument("--moe-cache-mib", type=int, default=12288, help="device memory for cached experts")


def bench(args, base=run.bench):
    """Engine-only speed. llama-bench has no expert cache, so its single-token decode computes the experts on the CPU."""
    base(args, ("-ncmoe", 99, "-lm", "none", "-b", max(2048, args.ubatch)))


run.Server, run.add_common, run.bench = Server, add_common, bench

if __name__ == "__main__":
    if sys.argv[1:2] == ["references"]:
        os.environ["US2_VOCAB"] = VOCABULARY
        import references
        del sys.argv[1]
        cache = next((sys.argv[i + 1] for i, a in enumerate(sys.argv[:-1]) if a == "--moe-cache-mib"), "12288")
        references.DUMP_ENV["STRATA_DUMP_MOE_CACHE_MIB"] = cache
        references.main()
    else:
        run.main()
