"""The points and wording of the report card; no model or GPU."""
import unittest

import comparison_fixtures as fixtures
import report_card

RULES = fixtures.load_manifest()["report_card"]
CARD = {"title": "Test", "identity": {"Model": "none"}, "engine_correctness": "Not run."}


def attempt(test, seed, passed, context=98304, **more):
    return {"label": f"{test}-{context}-{seed}", "started": f"2026-01-01T00:00:{seed:02d}Z", "outcome": "passed",
            "scored": [{"test": test, "context": context, "seed": seed, "passed": passed}], **more}


def full(failing=()):
    return [attempt(test, seed, (test, seed) not in failing) for test in RULES["points"] for seed in RULES["seeds"]]


class ReportCardTests(unittest.TestCase):
    def grade(self, attempts):
        results, points, letter = report_card.grade(report_card.collect(attempts, RULES)[0], RULES)
        return results, round(sum(points.values()), 6), letter

    def test_the_points_cover_every_test_and_add_up(self):
        self.assertEqual(sum(RULES["points"].values()), 100)
        self.assertEqual(set(RULES["points"]), {test for tests in report_card.AREAS.values() for test in tests})
        self.assertEqual({*RULES["points"], *RULES["hard_tasks"], *RULES["open_tasks"]}, set(report_card.NAMES))
        self.assertEqual({*RULES["hard_tasks"], *RULES["open_tasks"]}, set(fixtures.load_manifest()["workload"]["hard_tasks"]))
        self.assertEqual({t for t in RULES["points"] if RULES["points"][t] == 10}, set(fixtures.load_manifest()["workload"]["coding_tasks"]))

    def test_grades(self):
        self.assertEqual(self.grade(full())[1:], (100, "A"))
        self.assertEqual(self.grade(full({("retrieval-use", 7), ("trap", 7), ("trap", 8)}))[1:], (89.333333, "B"))
        three_quarters = {(t, s) for t in ("trap", "retrieval-use", "tool") for s in RULES["seeds"]} - {("retrieval-use", 7), ("retrieval-use", 8)}
        self.assertEqual(self.grade(full(three_quarters))[1:], (81, "B"))
        self.assertEqual(self.grade(full({(t, s) for t in RULES["points"] for s in RULES["seeds"]}))[1:], (0, "F"))

    def test_a_missing_run_earns_nothing_and_withholds_the_grade(self):
        results, points, letter = self.grade(full()[:-1])
        self.assertEqual((results["recovery"], letter), ((2, 2), None))
        self.assertAlmostEqual(points, 100 - 5 / 3, places=5)
        self.assertIn("1 of 36 scored runs are missing", report_card.render(CARD, full()[:-1], RULES))
        self.assertIn("2 of 2, 1 missing", report_card.render(CARD, full()[:-1], RULES))

    def test_missing_long_context_runs_are_missing_everywhere(self):
        text = report_card.render(CARD, [attempt(t, 7, True) for t in report_card.AREAS["Long context"]], RULES)
        self.assertIn("| 98,304 | 1 of 1, 2 missing |", text)
        self.assertIn("right:** none of the tested sizes", text)
        self.assertIn("minimum:** not shown", text)

    def test_other_seeds_never_count(self):
        text = report_card.render(CARD, [attempt(t, s, True, 131072) for t in report_card.AREAS["Long context"] for s in (1, 2, 3)], RULES)
        self.assertIn("minimum:** not shown", text)
        self.assertIn("right:** none of the tested sizes", text)
        self.assertIn("at 131,072, seed 1: passed, not counted", text)

    def test_an_attempt_that_failed_after_its_answers_is_listed(self):
        runs = full()
        runs[0] |= {"outcome": "failed", "failure": "device memory above the 28 GiB limit"}
        self.assertIn("failed as a whole: device memory above the 28 GiB limit", report_card.render(CARD, runs, RULES))

    def test_only_the_first_result_counts(self):
        later = attempt("trap", 7, True, started="2026-01-02T00:00:00Z", label="again")
        runs = full({("trap", 7)}) + [later]
        self.assertEqual(self.grade(runs)[0]["trap"], (2, 3))
        self.assertIn("`again` ran `trap` again", report_card.render(CARD, runs, RULES))

    def test_a_void_attempt_is_listed_and_can_be_replaced(self):
        void = attempt("trap", 7, False, void="the host lost power", started="2025-12-31T00:00:00Z", label="power")
        self.assertEqual(self.grade([void, *full()])[1:], (100, "A"))
        self.assertIn("`power` does not count: the host lost power; `trap` seed 7 failed", report_card.render(CARD, [void, *full()], RULES))
        peaks = [attempt("retrieval-10", 7, True, peak_bytes={"device_vram": gib * report_card.GIB, "available_lowest": 0}) for gib in (30, 16)]
        peaks[0]["void"] = "the host lost power"
        self.assertEqual(report_card.contexts(report_card.collect(peaks, RULES)[0], peaks)[0][5], 16)
        with self.assertRaises(SystemExit):
            report_card.collect([{**void, "void": ""}], RULES)

    def test_coding_runs_that_earn_nothing_say_so(self):
        harness = {"wall_s": 1, "assistant_turns": 1, "tool_calls": 1, "output_tokens": 1, "peak_context_tokens": 1}
        text = report_card.render(CARD, full()[3:] + [attempt("bugfix", 7, True, harness=harness), attempt("trap", 7, True, 131072, harness=harness)], RULES)
        self.assertIn("| `bugfix` | 98,304 | 7 | passed |", text)
        self.assertIn("| `trap` | 131,072 | 7 | passed, not counted |", text)

    def test_other_context_sizes_earn_nothing_but_can_meet_the_minimum(self):
        wrong = {("retrieval-use", 7), ("retrieval-use", 8)}
        self.assertIn("minimum:** no", report_card.render(CARD, full(wrong), RULES))
        larger = [attempt(t, s, True, 131072) for t in report_card.AREAS["Long context"] for s in RULES["seeds"]]
        text = report_card.render(CARD, full(wrong) + larger, RULES)
        self.assertIn("minimum:** yes", text)
        self.assertIn("right:** 131,072 tokens", text)
        self.assertEqual(self.grade(full(wrong) + larger)[1], 92)

    def test_prompt_speed_comes_from_new_prompts_only(self):
        def answer(seed, new, cached, speed):
            timings = {"prompt_n": new, "cache_n": cached, "prompt_per_second": speed, "predicted_per_second": 20.0}
            entry = {"test": "retrieval-10", "context": 98304, "seed": seed, "passed": True, "engine_timings": timings, "http_timings": {"first_token_seconds": new / speed}}
            return {"label": str(seed), "started": f"2026-01-01T00:00:{seed:02d}Z", "outcome": "passed", "scored": [entry]}
        attempts = [answer(7, 89000, 13, 2000.0), answer(8, 500, 88500, 900.0)]
        (_, answers, prompt, first, decode, *_), = report_card.contexts(report_card.collect(attempts, RULES)[0], attempts)
        self.assertEqual((answers["retrieval-10"], prompt, first, decode), ((2, 2), 2000.0, 44.5, 20.0))

    def test_startup_and_short_prompt_speed_are_published(self):
        cold = {"label": "cold", "started": "2026-01-01T01:00:00Z", "outcome": "passed", "context": 98304, "startup_seconds": 17.2,
                "storage": "cold: both model files evicted from the page cache", "peak_bytes": {"disk_read": 61.4e9}}
        short = {"label": "generate", "started": "2026-01-01T01:01:00Z", "outcome": "passed", "context": 98304, "startup_seconds": 12.0,
                 "runs": [{"engine_timings": {"predicted_per_second": 21.61}}]}
        text = report_card.render(CARD, full() + [cold, short], RULES)
        for words in ("17.2 s with the model evicted", "61.4 GB read", "12.0 to 12.0 s in 1 attempts", "each time: 21.6 tokens/s"):
            self.assertIn(words, text)

    def test_the_hard_score_is_the_share_of_checks_and_leaves_the_grade_alone(self):
        rules = {**RULES, "hard_tasks": ["hard-speed", "hard-queue"]}
        def run(test, seed, score, failed=()):
            judge = {"pass": score == 1, "score": score, "failed": dict.fromkeys(failed, "why")}
            made = attempt(test, seed, score == 1, harness={"wall_s": 120, "assistant_turns": 1, "tool_calls": 1, "output_tokens": 1000, "peak_context_tokens": 1, "judge": judge},
                           outcome="passed" if score == 1 else "failed", failure=f"RuntimeError: task not passed: {judge}")
            made["scored"][0]["holds"] = [int(score * 4), 4]
            return made
        self.assertIn("## Hard tasks\n\nNot run.", report_card.render(CARD, full(), rules))
        hard = [run(test, seed, 1) for test in rules["hard_tasks"] for seed in RULES["seeds"]]
        hard[0], hard[1] = run("hard-speed", 7, 0.5, ["check_loops", "check_copy"]), run("hard-speed", 8, 0.75, ["check_loops"])
        text = report_card.render(CARD, full() + hard, rules)
        self.assertIn("**Grade A: 100.0 of 100 points.**", text)
        self.assertIn("**87.5% of the hidden checks hold,**", text)
        self.assertIn("(`hard-speed`) | 50% | 75% | 100% | 2 min | 1,000 |", text)
        self.assertIn("- `hard-speed`: loops (2), copy (1)", text)
        self.assertIn("## Everything that did not pass\n\nNothing.", text)
        self.assertIn("No score yet: 1 of 6 runs are missing", report_card.render(CARD, full() + hard[1:], rules))
        dead = attempt("hard-speed", 7, False, outcome="failed", failure="attempt exceeded 5400 seconds")  # no judge, no score
        text = report_card.render(CARD, full() + [dead] + hard[1:], rules)
        self.assertIn("(`hard-speed`) | 0% | 75% |", text)
        self.assertIn("the whole run: attempt exceeded 5400 seconds (1)", text)

    def test_open_ended_jobs_show_what_was_measured(self):
        def run(test, judge, seed=7, **holds):
            made = attempt(test, seed, False, harness={"wall_s": 60, "assistant_turns": 1, "tool_calls": 1, "output_tokens": 5, "peak_context_tokens": 1, "judge": judge}, outcome="failed", failure="RuntimeError: task not passed")
            made["scored"][0].update(holds)
            return made
        judge = {"checks": 3, "failed": {"check_a": "why"}, "measured": {"check_b": 0.4, "check_c": 0.5}}
        text = report_card.render(CARD, full() + [run("hard-pack", judge, holds=[2, 3])], RULES)
        self.assertIn("(`hard-pack`) | files 45% of the size that `xz` makes of them; 2 of 3 checks hold | 1 min | 5 |", text)
        self.assertIn("| `hard-pack` | 98,304 | 7 | 2 of 3 checks hold |", text)
        self.assertIn("(`hard-route`) | not run |", text)
        self.assertIn("(`hard-pack`) | did not finish |", report_card.render(CARD, full() + [run("hard-pack", judge)], RULES))
        text = report_card.render(CARD, full() + [run("hard-pack", judge, 8, holds=[2, 3])], RULES)
        self.assertIn("(`hard-pack`) | not run |", text)
        self.assertIn("| `hard-pack` | 98,304 | 8 | 2 of 3 checks hold, not counted |", text)

    def test_a_hard_run_that_did_not_finish_earns_nothing(self):
        rules = {**RULES, "hard_tasks": ["hard-speed"]}
        harness = {"wall_s": 60, "assistant_turns": 1, "tool_calls": 1, "output_tokens": 5, "peak_context_tokens": 1, "judge": {"pass": True, "score": 1.0, "checks": 4, "failed": {}}}
        late = attempt("hard-speed", 7, False, harness=harness, outcome="failed", failure="RuntimeError: the agent did not finish: exit 124")
        text = report_card.render(CARD, full() + [late], rules)
        self.assertIn("(`hard-speed`) | 0% | missing | missing |", text)
        self.assertIn("the whole run: RuntimeError: the agent did not finish: exit 124 (1)", text)


if __name__ == "__main__":
    unittest.main()
