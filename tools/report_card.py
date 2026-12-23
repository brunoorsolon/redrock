#!/usr/bin/env python3
"""report_card.py CARD.json ATTEMPTS.json -> the report card of protocol version 2, as Markdown on stdout.

ATTEMPTS.json is the list of every attempt record. Each test an attempt ran is an entry in its "scored" list. The first
result of a test, context size and seed counts; a repeat or another seed is listed and never counted. An attempt that failed for a reason
outside the model and the engine may carry "void": "<reason>", which is listed as well.
CARD.json holds what the records cannot know: {"title", "identity": {...}, "engine_correctness", "notes": [...]}.
"""
import json
from pathlib import Path
from statistics import median
import sys

import comparison_fixtures as fixtures

GIB = 1024 ** 3
AREAS = {"Coding": ("bugfix", "md-toc", "kvstore", "investigate", "trap", "long-session"),
         "Long context": ("retrieval-10", "retrieval-50", "retrieval-90", "retrieval-use"),
         "Tools and recovery": ("tool", "recovery")}
NAMES = {"bugfix": "Fix three bugs", "md-toc": "Write a command-line tool", "kvstore": "Write an HTTP store that survives a restart",
         "investigate": "Find a cause that only the data shows", "trap": "Avoid the obvious fix that breaks another caller",
         "long-session": "Fix bugs late in a long session, following an early rule",
         "retrieval-10": "Find a record near the start", "retrieval-50": "Find a record in the middle",
         "retrieval-90": "Find a record near the end", "retrieval-use": "Find three records and add three numbers",
         "tool": "Call a tool and use its result", "recovery": "Answer correctly after a cancelled request",
         "hard-queue": "Find every place where a job queue breaks its README", "hard-stock": "Change a data model in a whole program while old files keep working",
         "hard-speed": "Make slow functions fast without changing what they do",
         "hard-pack": "Write a compressor for log files", "hard-route": "Write a planner for delivery tours"}


def collect(attempts, rules):
    """-> {(test, context, seed): entry} of the results that count, the ones that do not, and the voided attempts."""
    counted, extra, voided = {}, [], []
    for attempt in sorted(attempts, key=lambda a: a["started"]):
        if "void" in attempt:
            if not attempt["void"]:
                raise SystemExit(f"{attempt['label']}: a void attempt needs a reason")
            voided.append(attempt)
            continue
        for entry in attempt.get("scored", []):
            key = entry["test"], entry["context"], entry["seed"]
            if key in counted or entry["seed"] not in (rules["seeds"][:1] if entry["test"] in rules["open_tasks"] else rules["seeds"]):
                extra.append((attempt["label"], entry))
            else:
                counted[key] = entry
    return counted, extra, voided


def grade(counted, rules):
    """-> {test: (passes, runs)} at the scored context size, the points, and the letter or None while runs are missing."""
    results = {}
    for test in rules["points"]:
        runs = [counted[key]["passed"] for seed in rules["seeds"] if (key := (test, rules["context"], seed)) in counted]
        results[test] = sum(runs), len(runs)
    points = {test: rules["points"][test] * passes / len(rules["seeds"]) for test, (passes, _) in results.items()}
    if any(runs < len(rules["seeds"]) for _, runs in results.values()):
        return results, points, None
    # Rounding first keeps three thirds of 6 points from adding up to just less than a limit.
    return results, points, next(letter for letter, least in rules["grades"] if round(sum(points.values()), 6) >= least)


def effort(entries, attempts):
    """Mean time and tokens of the coding runs behind these entries."""
    used = [a["harness"] for a in attempts if "harness" in a and any(entry is e for e in a.get("scored", []) for entry in entries)]
    return f"{sum(h['wall_s'] for h in used) / len(used) / 60:.0f} min | {sum(h['output_tokens'] for h in used) / len(used):,.0f}" if used else "– | –"


def hard(counted, attempts, rules):
    """The section of the hard tasks: a score of its own, from the share of hidden checks that hold in each run."""
    seeds, tasks = rules["seeds"], rules["hard_tasks"]
    runs = {test: {seed: entry for seed in seeds if (entry := counted.get((test, rules["context"], seed)))} for test in tasks}
    if not any(runs.values()):
        return ["Not run."]
    share = lambda entry: entry["holds"][0] / entry["holds"][1] if "holds" in entry else 0
    missing = sum(len(seeds) - len(own) for own in runs.values())
    means = [sum(map(share, own.values())) / len(seeds) for own in runs.values()]
    lines = [f"**{sum(means) / len(means):.1%} of the hidden checks hold,** as the mean of all runs." if not missing else
             f"**No score yet: {missing} of {len(seeds) * len(tasks)} runs are missing.**", "",
             "This score is separate from the grade above. Each task has many hidden checks, and a run earns the share of them that hold.", "",
             "| Task | " + " | ".join(f"Seed {seed}" for seed in seeds) + " | Mean time | Mean tokens |", "| --- |" + " ---: |" * (len(seeds) + 2)]
    for test, own in runs.items():
        cells = " | ".join(f"{share(own[seed]):.0%}" if seed in own else "missing" for seed in seeds)
        lines.append(f"| {NAMES[test]} (`{test}`) | {cells} | {effort(own.values(), attempts)} |")
    lines += ["", "Checks that did not hold, with the number of runs:", ""]
    for test, own in runs.items():
        failed = {}
        for attempt in attempts:
            if any(entry is e for e in attempt.get("scored", []) for entry in own.values()):
                judge = attempt.get("harness", {}).get("judge", {})
                for name in judge["failed"] if any("holds" in e for e in attempt["scored"]) else ["the whole run: " + (attempt.get("failure") or "no result")[:200]]:
                    failed[name] = failed.get(name, 0) + 1
        ranked = sorted(failed.items(), key=lambda item: (-item[1], item[0]))
        lines.append(f"- `{test}`: " + (", ".join(f"{name.removeprefix('check_').replace('_', ' ')} ({n})" for name, n in ranked) or "none"))
    return lines


# What the mean of the measured numbers says about an open-ended job.
OPEN = {"hard-pack": lambda mean: f"files {mean:.0%} of the size that `xz` makes of them",
        "hard-route": lambda mean: f"tours cost {mean:.2f} times the best known plans"}


def open_ended(counted, attempts, rules):
    """The section of the open-ended jobs: one run each, no score."""
    lines = ["No best answer exists for these, so they have no score. One run each. A file that does not come back counts with its full size, and a wrong or late plan with the cost of a simple one.", "", "| Job | Result | Time | Tokens |", "| --- | --- | ---: | ---: |"]
    for test in rules["open_tasks"]:
        entry = counted.get((test, rules["context"], rules["seeds"][0]))
        judge = next((a.get("harness", {}).get("judge", {}) for a in attempts if any(e is entry for e in a.get("scored", []))), {})
        measured = judge.get("measured", {}).values()
        result = "not run" if entry is None else "did not finish" if "holds" not in entry else "; ".join(
            ([OPEN[test](sum(measured) / len(measured))] if measured else []) + ["{} of {} checks hold".format(*entry["holds"])])
        lines.append(f"| {NAMES[test]} (`{test}`) | {result} | {effort([entry], attempts)} |")
    return lines


def number(value, digits=1):
    return "–" if value is None else f"{value:,.{digits}f}"


def contexts(counted, attempts):
    """One row per context size: answers, speed and memory."""
    rows = []
    for size in sorted({context for _, context, _ in counted}, reverse=True):
        answers = {test: [e for (t, c, _), e in counted.items() if t == test and c == size] for test in AREAS["Long context"]}
        if not any(answers.values()):
            continue
        asked = [e for group in answers.values() for e in group if e.get("engine_timings")]
        # Even a new document shares the first few template tokens with the request before it.
        fresh = [e for e in asked if e["engine_timings"]["prompt_n"] > e["engine_timings"].get("cache_n", 0)]
        used = [a for a in attempts if "void" not in a and any(e["context"] == size for e in a.get("scored", []))]
        rows.append((size, {t: (sum(e["passed"] for e in group), len(group)) for t, group in answers.items()},
                     median(e["engine_timings"]["prompt_per_second"] for e in fresh) if fresh else None,
                     median(e["http_timings"]["first_token_seconds"] for e in fresh) if fresh else None,
                     median(e["engine_timings"]["predicted_per_second"] for e in asked) if asked else None,
                     max((a["peak_bytes"]["device_vram"] / GIB for a in used if "peak_bytes" in a), default=None),
                     min((a["peak_bytes"]["available_lowest"] / GIB for a in used if "peak_bytes" in a), default=None)))
    return rows


def minimum(counted, rules):
    """The sizes at or above the floor where every long-context question passed often enough."""
    sizes = {context for test, context, _ in counted if context >= rules["context"]}
    passes = lambda test, size: sum(e["passed"] for (t, c, _), e in counted.items() if t == test and c == size)
    return sorted(size for size in sizes if all(passes(test, size) >= rules["coding_minimum_passes"] for test in AREAS["Long context"]))


def render(card, attempts, rules):
    counted, extra, voided = collect(attempts, rules)
    results, points, letter = grade(counted, rules)
    runs, total, everything = len(rules["seeds"]), sum(points.values()), sum(rules["points"].values())
    rows = contexts(counted, attempts)
    # Larger sizes may have fewer runs than the scored one, so the line below says how many there were.
    whole = [(size, min(n for _, n in answers.values())) for size, answers, *_ in rows
             if all(passes == n >= (runs if size == rules["context"] else 1) for passes, n in answers.values())]
    meets = "yes" if minimum(counted, rules) else "no" if letter else "not shown, runs are missing"
    missing = sum(runs - done for _, done in results.values())
    lines = [f"# {card['title']}", "",
             f"**Grade {letter}: {total:.1f} of {everything} points.**" if letter else
             f"**No grade yet: {missing} of {runs * len(results)} scored runs are missing.** Points so far: {total:.1f} of {everything}.", "",
             f"- **Largest context with every long-context answer right:** {'{:,} tokens, runs per question: {}'.format(*max(whole)) if whole else 'none of the tested sizes'}",
             f"- **Meets the 96K coding minimum:** {meets} (every long-context question right in at least "
             f"{rules['coding_minimum_passes']} of {runs} runs at one size of {rules['context']:,} tokens or more)",
             f"- **Sample size:** {runs} runs per test. That shows large differences, not small ones: a single unlucky run moves a coding task by {rules['points']['bugfix'] / runs:.1f} points.",
             "- **What this grade belongs to:** exactly the file, engine and hardware below. Speed is published but earns no points.", "",
             "## Scores", "", f"All at {rules['context']:,} tokens of context, with reasoning on.", "",
             "| Area | Test | Passed | Points |", "| --- | --- | ---: | ---: |"]
    for area, tests in AREAS.items():
        for test in tests:
            passes, done = results[test]
            lines.append(f"| {area} | {NAMES[test]} (`{test}`) | {passes} of {done}{f', {runs - done} missing' if done < runs else ''} | "
                         f"{points[test]:.1f} of {rules['points'][test]} |")
        lines.append(f"| **{area}** | | | **{sum(points[t] for t in tests):.1f} of {sum(rules['points'][t] for t in tests)}** |")
    spent = [entry for (test, context, seed), entry in counted.items() if test in AREAS["Coding"] and context == rules["context"]]
    lines += ["", f"Mean time and tokens of a coding run: {effort(spent, attempts).replace(' | ', ', ')} tokens. They earn no points and can help to choose between equal scores. Time depends on the hardware."]
    lines += ["", "## Hard tasks", "", *hard(counted, attempts, rules), "", "## Open-ended jobs", "", *open_ended(counted, attempts, rules)]
    lines += ["", "## Context sizes", "", "Only the scored size earns points. Cells show answers right out of runs.", "",
              "| Context | Start | Middle | End | Three and add | Prompt tokens/s | First token, new prompt | Decode tokens/s | Peak GPU GiB | Least free RAM GiB |",
              "| ---: | :---: | :---: | :---: | :---: | ---: | ---: | ---: | ---: | ---: |"]
    for size, answers, prompt, first, decode, vram, free in rows:
        cells = " | ".join(f"{p} of {n}{f', {runs - n} missing' if n < runs and size == rules['context'] else ''}" if n else "not run" for p, n in answers.values())
        lines.append(f"| {size:,} | {cells} | {number(prompt, 0)} | {number(first, 0)} s | {number(decode)} | {number(vram)} | {number(free)} |")
    used = [a for a in attempts if "void" not in a]
    lines += ["", "## Startup and short prompts", ""]
    for a in used:
        if a.get("storage", "").startswith("cold") and "startup_seconds" in a:
            lines.append(f"- **Cold start** at {a['context']:,} tokens: {a['startup_seconds']:.1f} s with the model evicted from the page cache first, {a['peak_bytes']['disk_read'] / 1e9:.1f} GB read.")
    starts = [a["startup_seconds"] for a in used if "startup_seconds" in a and "storage" not in a]
    if starts:
        lines.append(f"- **Other starts:** {min(starts):.1f} to {max(starts):.1f} s in {len(starts)} attempts. The page cache was not controlled.")
    for a in used:
        if a.get("runs"):
            speeds = ", ".join(f"{r['engine_timings']['predicted_per_second']:.1f}" for r in a["runs"])
            lines.append(f"- **Short prompt** at {a['context']:,} tokens of context, 256 tokens generated each time: {speeds} tokens/s.")
    coding = [a for a in attempts if "harness" in a and "scored" in a and "void" not in a]
    larger = [*rules["hard_tasks"], *rules["open_tasks"]]
    order = [*AREAS["Coding"], *larger]
    if coding:
        lines += ["", "## Coding runs", "", "| Task | Context | Seed | Result | Time | Turns / tool calls | Generated tokens | Largest context used |",
                  "| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |"]
        for a in sorted(coding, key=lambda a: (order.index(a["scored"][0]["test"]), a["scored"][0]["seed"], a["started"])):
            h, e = a["harness"], a["scored"][0]
            result = "{} of {} checks hold".format(*e["holds"]) if "holds" in e else "passed" if e["passed"] else "failed"
            other = "" if e["context"] == rules["context"] and counted.get((e["test"], e["context"], e["seed"])) is e else ", not counted"
            lines.append(f"| `{e['test']}` | {e['context']:,} | {e['seed']} | {result}{other} | {h['wall_s']} s | {h['assistant_turns']} / {h['tool_calls']} | "
                         f"{h['output_tokens']:,} | {h['peak_context_tokens']:,} |")
    lines += ["", "## Everything that did not pass", ""]
    failed = [f"- `{test}` at {context:,}, seed {seed}: {why(entry, attempts)}" for (test, context, seed), entry in counted.items()
              if not entry["passed"] and test not in larger]
    # A judge's "no" is already listed above as the result of its test.
    failed += [f"- `{a['label']}` failed as a whole: {a.get('failure') or a['outcome']}" for a in attempts
               if a["outcome"] != "passed" and "void" not in a and not (a.get("scored") and a.get("failure", "").startswith("RuntimeError: task not passed"))]
    failed += [f"- `{a['label']}` does not count: {a['void']}" + "".join(f"; `{e['test']}` seed {e['seed']} {'passed' if e['passed'] else 'failed'}" for e in a.get("scored", [])) for a in voided]
    failed += [f"- `{label}` ran `{e['test']}` again or with another seed at {e['context']:,}, seed {e['seed']}: {'passed' if e['passed'] else 'failed'}, not counted" for label, e in extra]
    lines += failed or ["Nothing."]
    lines += ["", "## Engine correctness", "", card["engine_correctness"], "", "## What was tested", "", "| Item | Value |", "| --- | --- |"]
    lines += [f"| {key} | {value} |" for key, value in card["identity"].items()]
    if card.get("notes"):
        lines += ["", "## Notes", "", *(f"- {note}" for note in card["notes"])]
    return "\n".join(lines) + "\n"


def why(entry, attempts):
    """What went wrong, in one line."""
    if "expected" in entry:
        if "message" not in entry:
            return "no answer"
        cut = ", cut off at the token limit" if entry.get("finish_reason") == "length" else ""
        return f"answered `{entry['message']['content'].strip()[:120]}`{cut}, expected `{entry['expected']}`"
    for attempt in attempts:
        if any(e is entry for e in attempt.get("scored", [])):
            judge = attempt.get("harness", {}).get("judge")
            return f"judge: `{json.dumps(judge)[:300]}`" if judge else (attempt.get("failure") or "wrong answer")[:300]


if __name__ == "__main__":
    print(render(*(json.loads(Path(name).read_text()) for name in sys.argv[1:3]), fixtures.load_manifest()["report_card"]), end="")
