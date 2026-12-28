#!/usr/bin/env python3
"""B1: replay public Hy4 IDs, or capture fictional chats from a CPU adapter + fake engine."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import urllib.request

REFERENCES = Path(__file__).resolve().parent.parent / "hy4-hip-control/references"


def digest(value):
    return hashlib.sha256(value).hexdigest()


def json_bytes(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()


def compare(resident, incoming):
    prefix = next((i for i, (a, b) in enumerate(zip(resident, incoming)) if a != b),
                  min(len(resident), len(incoming)))
    r, n = len(resident), len(incoming)
    different = prefix < min(r, n)
    reused = r if 0 < r < n and prefix == r else 0
    ceiling = min(prefix, n - 1)  # Keep a final input position to compute logits.
    return dict(resident=r, prompt=n, lcp=prefix,
                first_difference=[prefix, resident[prefix], incoming[prefix]] if different else None,
                match_ends=None if different else "both" if r == n else "resident" if r < n else "incoming",
                predicted_stock_reuse=reused, predicted_stock_read=n - reused,
                extra_avoidable_upper_bound=ceiling - reused,
                observed_hy4_reuse=None, safe_new_restore=None)


def row(name, resident, incoming, **provenance):
    return dict(case=name, **compare(resident, incoming),
                resident_sha256=digest(json_bytes(resident)), prompt_sha256=digest(json_bytes(incoming)),
                **provenance)


def public_ids():
    def load(stem):
        ids = list(map(int, (REFERENCES / (stem + ".ids")).read_text().strip().split(",")))
        assert ids and all(0 <= token < 120832 for token in ids), stem
        return ids

    code = load("chat-code.prompt")
    answer = load("chat-code.answer")[:8]
    tool = load("chat-tool.prompt")
    text = load("text-16k.prompt")[:8192]
    # Under a non-drafting length stop the last emitted ID is not forwarded.
    yield "code-exact-extension", code + answer[:-1], code + answer
    yield "code-to-tool-prompt", code + answer[:-1], tool
    yield "equal-length", text, text
    yield "shorter", text, text[:-16]
    for i in [511, 512, 4095, 4096, 4097, 7679, 7680, 8191]:
        # Substitute an ordinary text ID from the same Hy4 reference.
        replacement = next(token for token in text if token != text[i])
        yield f"boundary-edit-{i}", text, text[:i] + [replacement] + text[i + 1:]


def message(role, content, **fields):
    return dict(role=role, content=content, **fields)


def requests():
    system = message("system", "You are a coding agent. Inspect the repository, keep public APIs stable, and run tests before summarizing.")
    tools = [dict(type="function", function=dict(name="shell", description="Run a command in the fictional worktree",
                  parameters=dict(type="object", properties=dict(command=dict(type="string")), required=["command"])))]

    def call(i, command):
        return message("assistant", "", tool_calls=[dict(id=str(i), type="function", function=dict(
            name="shell", arguments=json.dumps(dict(command=command))))])

    def result(i, text):
        return message("tool", text, tool_call_id=str(i))

    # The long input is a generated repo snapshot, not an actual repository or agent log.
    listing = "\n".join(
        f"# calendar/adapters/provider_{i:03}.py\n"
        f"def normalize_{i:03}(event):\n"
        f"    title = event.get('summary', 'Provider {i:03} event').strip()\n"
        f"    zone = event.get('timezone') or '{zone}'\n"
        f"    return Event(title=title, zone=zone, uid=event['uid'], source='provider-{i:03}')\n"
        for i, zone in enumerate(["UTC", "Europe/Lisbon", "Asia/Tokyo", "America/Denver"] * 80)
    )
    inspect = [system, message("user", "CairnCalendar imports events from several providers. Fix all-day date normalization without changing event IDs."),
               call(1, "inspect-repo calendar tests"), result(1, "Shared parse path: calendar/dates.py. Provider adapters:\n" + listing)]
    history = inspect + [system, call(2, "pytest -q tests/test_dates.py"),
                         result(2, "FAILED test_dates.py::test_all_day: expected 2028-02-29, got 2028-02-28"),
                         message("user", "Patch the shared date parser. Keep offsets for timed events.")]
    yield "calendar-inspection", None, inspect, tools
    yield "calendar-test-result", "calendar-inspection", history, tools
    yield "calendar-tail-edit", "calendar-test-result", history[:-1] + [
        message("user", "Patch the shared date parser. Accept explicit UTC offsets for timed events.")], tools
    yield "calendar-corrected-tool-result", "calendar-test-result", history[:-2] + [
        result(2, "FAILED test_dates.py::test_all_day: expected 2028-02-29, got 2028-03-01"), history[-1]], tools
    yield "calendar-drop-recent-history", "calendar-test-result", inspect, tools
    changed_tools = [dict(type="function", function=dict(tools[0]["function"], description="Run a read-only command"))]
    yield "calendar-tool-schema-edit", "calendar-test-result", history, changed_tools
    yield "calendar-repeated-system-edit", "calendar-test-result", inspect + [
        message("system", "You are a coding agent. Only propose changes; do not write files."), *history[len(inspect) + 1:]], tools

    history = [system, message("user", "In LanternQueue, stop treating retries=0 as the default. Keep missing retries at three."),
               call(1, "read lantern/queue.py"), result(1, "def retry_limit(config):\n    return config.get('retries') or 3\n"),
               call(2, "apply-patch lantern/queue.py --explicit-zero"), result(2, "updated retry_limit; tests not run"),
               system, message("user", "Run the queue tests, and check that missing keys still use the default.")]
    yield "queue-patch-result", None, history, tools
    yield "queue-early-edit", "queue-patch-result", [history[0], message("user", "In LanternQueue, default to five retries when the key is missing. Preserve explicit zero."), *history[2:]], tools


def capture(url, gen_log, out, lane):
    if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]+", url):
        raise ValueError("use a dedicated loopback adapter with FAKE_GEN_FILE set")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def post(path, body):
        request = urllib.request.Request(url + path, json_bytes(body), {"Content-Type": "application/json"})
        with opener.open(request, timeout=30) as reply:
            return json.load(reply)

    with opener.open(url + "/v1/models", timeout=5) as reply:
        model, = json.load(reply)["data"]
    is_hy4 = (model["meta"]["engine"], model["meta"]["n_vocab"]) == ("strata-hy4", 120832)
    assert model["id"] == "b1" and is_hy4 == (lane == "hy4-metadata"), model
    prompts = {}
    with gen_log.open() as wire:
        assert not wire.read(), "start a dedicated fake engine with an empty capture log"
        for name, previous, messages, tools in requests():
            body = dict(model="b1", messages=messages, tools=tools, max_tokens=1, temperature=0)
            rendered = post("/apply-template", body)["prompt"]
            ids = post("/tokenize", dict(content=rendered, parse_special=True, add_special=False))["tokens"]
            reply = post("/v1/chat/completions", body)
            parts = wire.readline().split()
            assert parts[:2] == ["GEN", "1"] and not wire.readline(), name
            assert ids == list(map(int, parts[-1].split(","))), name
            assert len(ids) == reply["usage"]["prompt_tokens"], name
            assert reply["usage"]["completion_tokens"] == 1, name
            assert reply["choices"][0]["finish_reason"] == "length", name
            fake_reuse = reply["usage"].get("prompt_tokens_details", {}).get("cached_tokens", 0)
            assert fake_reuse == 0, name
            prompts[name] = ids
            # Model a one-token capped reply after the prior prompt. That single
            # output is emitted but not forwarded; these are pairwise counterfactuals.
            resident = [] if previous is None else prompts[previous]
            print(json.dumps(row(name, resident, ids, lane=lane, previous=previous,
                                 rendered_sha256=digest(rendered.encode()), fake_cached_tokens=fake_reuse)))
            if out is not None:
                (out / f"{name}.json").write_bytes(json_bytes(dict(request=body, rendered=rendered, ids=ids)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    for mode in ["public-ids", "chat"]:
        p = sub.add_parser(mode)
        p.add_argument("--out", type=Path, help="write exact replay inputs into a new directory")
    p.add_argument("url", help="dedicated loopback adapter URL")
    p.add_argument("gen_log", type=Path)
    p.add_argument("--lane", choices=["fixture-vocab", "hy4-metadata"], required=True)
    args = parser.parse_args()
    if args.out is not None:
        args.out.mkdir()
    if args.mode == "chat":
        capture(args.url, args.gen_log, args.out, args.lane)
    else:
        for name, resident, incoming in public_ids():
            result = row(name, resident, incoming, lane="public-hy4-ids")
            if name.startswith("boundary-edit-"):
                assert result["first_difference"][0] == int(name.rsplit("-", 1)[1]), name
            assert result["predicted_stock_reuse"] == (len(resident) if name == "code-exact-extension" else 0), name
            print(json.dumps(result))
            if args.out is not None:
                (args.out / f"{name}.json").write_bytes(json_bytes(dict(resident=resident, ids=incoming)))


if __name__ == "__main__":
    main()
