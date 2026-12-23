"""Frozen contract checks for issues #22 and #76; no model, GPU or runtime qualification claim."""
from __future__ import annotations

import json
import math
import subprocess
import sys
import unittest
from pathlib import Path

import comparison_fixtures as cf

ROOT = Path(__file__).resolve().parent.parent


def manifest_hash_entries(value):
    if isinstance(value, dict):
        if isinstance(value.get("path"), str) and isinstance(value.get("sha256"), str):
            yield value["path"], value["sha256"]
        for key, child in value.items():
            if key in ("path", "sha256"):
                continue
            if (isinstance(child, str) and len(child) == 64 and "/" in key
                    and all(c in "0123456789abcdef" for c in child)):
                yield key, child
            else:
                yield from manifest_hash_entries(child)
    elif isinstance(value, list):
        for child in value:
            yield from manifest_hash_entries(child)


class ComparisonProtocolTests(unittest.TestCase):
    def test_context_ladder_and_outcomes_are_frozen(self):
        manifest = cf.load_manifest()
        context = manifest["context"]
        self.assertEqual(context["coding_qualification_floor_tokens"], 98304)
        self.assertEqual(context["standard_rungs_descending"], [262144, 196608, 131072, 98304])
        self.assertEqual(context["standard_rungs_descending"], sorted(set(context["standard_rungs_descending"]), reverse=True))
        self.assertEqual(context["standard_rungs_descending"][-1], context["coding_qualification_floor_tokens"])
        self.assertEqual(context["occupancy_fraction_min"], 0.9)
        self.assertGreater(context["output_reserve_tokens"], 0)
        self.assertEqual(manifest["report_card"]["context"], context["coding_qualification_floor_tokens"])
        self.assertTrue(context["sub_floor_diagnostics_require_explicit_human_authorization"])
        self.assertIn("pure_strata_execution", manifest["exclusions"])
        self.assertIn("excluded", manifest["exclusions"]["pure_strata_execution"])
        self.assertTrue(manifest["controls"]["retained_failed_attempts"])
        self.assertTrue(manifest["numerical"]["separate_from_coding_accuracy"])

    def test_numerical_tiers_and_controls_are_frozen(self):
        manifest = cf.load_manifest()
        tiers = manifest["numerical"]["tiers"]
        self.assertEqual(set(tiers), {"T0", "T1", "T2"})
        self.assertEqual(tiers["T1"]["top2_gap_nats_min"], 0.5)
        self.assertEqual(tiers["T2"]["mean_kl_noise_floor_multiplier_max"], 1.5)
        self.assertEqual(tiers["T2"]["direction"], "KL(P=reference distribution || Q=candidate distribution)")
        self.assertIn("top-20 plus rest", tiers["T2"]["reference_noise_floor"])
        self.assertIn("reporting-only", tiers["T2"]["reporting_only"])
        self.assertIn("CPU backend noise floor", manifest["numerical"]["reference"])
        controls = manifest["controls"]
        for key in ("matched_inputs", "sampling", "drafting", "cache_and_placement",
                    "timing_boundaries", "resources", "memory"):
            self.assertIn(key, controls)
        self.assertEqual(manifest["report_card"]["sampling"]["reasoning_effort"], "high")
        self.assertEqual(controls["sampling"]["engine_comparison"]["temperature"], 0)
        self.assertIn("both arms", controls["comparison_rung_policy"])
        self.assertIn("HTTP", controls["timing_boundaries"]["http"])
        self.assertIn("excludes", controls["timing_boundaries"]["engine_only"])

    def test_every_manifest_fixture_hash_matches(self):
        manifest = cf.load_manifest()
        del manifest["earlier_revisions"]  # files as they were at the commit named there
        entries = list(manifest_hash_entries(manifest))
        self.assertGreater(len(entries), 10)
        for relative, expected in entries:
            path = ROOT / relative
            with self.subTest(path=relative):
                self.assertTrue(path.is_file(), f"missing frozen fixture {relative}")
                self.assertEqual(cf.sha256_file(path), expected)

    def test_coding_workload_reuses_complete_frozen_fixtures(self):
        manifest = cf.load_manifest()
        tasks = manifest["workload"]["coding_tasks"]
        self.assertEqual(set(tasks), {"bugfix", "md-toc", "kvstore", "investigate", "trap", "long-session"})
        self.assertTrue(any(key.endswith("seed/tests/test_pkg.py") for key in tasks["bugfix"]["files"]))
        self.assertNotIn("minesweeper", tasks)
        excluded = manifest["workload"]["excluded_existing_task"]["minesweeper"]["prompt"]
        self.assertEqual(cf.sha256_file(ROOT / excluded["path"]), excluded["sha256"])
        for name, task in tasks.items():
            self.assertIn(name, task["grader"]["command"])
            self.assertIn("tools/acceptance/judge.sh", task["grader"]["command"])
        self.assertIn("tools/acceptance/judge.sh", manifest["workload"]["runner_files"])
        environment = manifest["workload"]["grading_environment"]
        self.assertTrue(environment["require_same_immutable_image_identity_across_arms"])
        self.assertIn("immutable OCI image digest", environment["image_identity_rule"])

    def test_tool_continuation_fixture_is_fixed_and_graded(self):
        fixture = cf.load_tool_fixture()
        request = fixture["request"]
        self.assertTrue(request["stream"])
        self.assertEqual(request["temperature"], 0)
        self.assertEqual(request["reasoning_effort"], "none")
        self.assertEqual(len(request["tools"]), 1)
        tool = request["tools"][0]["function"]
        self.assertEqual(tool["name"], "lookup")
        self.assertEqual(tool["parameters"]["required"], ["key"])
        expected = fixture["expected_tool_call"]
        self.assertEqual(expected["arguments"], {"key": "redrock-check"})
        code = fixture["tool_result_content"].rsplit(" ", 1)[-1]
        self.assertEqual(code, "739281")
        self.assertEqual(fixture["followup"]["messages"][-1]["role"], "user")
        self.assertEqual(fixture["followup"]["expected_content_substring"], code)
        self.assertFalse(fixture["followup"]["stream"])
        self.assertEqual(fixture["followup"]["temperature"], 0)
        self.assertFalse(request["cache_prompt"])
        self.assertFalse(fixture["followup"]["cache_prompt"])

    def test_long_context_document_probes_and_use_are_deterministic(self):
        fixture = cf.load_long_context_fixture()
        builder = fixture["input_builder"]
        count = builder["example_count"]
        document = cf.document_text(fixture, count)
        self.assertEqual(cf.sha256_bytes(document.encode("utf-8")), builder["example_document_sha256"])
        self.assertEqual(document, cf.document_text(fixture, count))
        queries = cf.probe_queries(fixture, count)
        answers = {query["name"]: query["answer"] for query in queries}
        self.assertEqual(answers, builder["example_expected_answers"])
        self.assertEqual([query["name"] for query in queries],
                         ["retrieval-10", "retrieval-50", "retrieval-90", "retrieval-use"])
        self.assertEqual([query["index"] for query in queries[:3]], [99, 499, 899])
        self.assertEqual(queries[3]["index"], [99, 499, 899])
        fields = [cf.record_fields(fixture, index) for index in queries[3]["index"]]
        expected_use = "-".join(field["seal"] for field in fields) + ":" + str(sum(field["crates"] for field in fields))
        self.assertEqual(queries[3]["answer"], expected_use)
        self.assertIn("ledger entries above", queries[3]["question"])
        self.assertIn("99, 499 and 899", queries[3]["question"])
        self.assertTrue(fixture["request"]["stream"])
        self.assertFalse(fixture["request"]["cache_prompt"])
        self.assertTrue(fixture["cache_reuse_arm"]["cache_prompt"])

    def test_prefix_selection_fits_rung_and_meets_occupancy(self):
        fixture = cf.load_long_context_fixture()
        builder = fixture["input_builder"]

        def prompt_tokens(record_count):
            return max(len(prompt) // 4 for prompt in cf.rendered_prompts(fixture, record_count).values())

        for rung in (98304, 262144):
            with self.subTest(rung=rung):
                count, tokens = cf.fit_record_count(fixture, rung, prompt_tokens)
                self.assertGreater(count, builder["min_records"])
                self.assertLess(count, builder["max_records"])
                self.assertGreaterEqual(tokens, math.ceil(rung * builder["occupancy_fraction_min"]))
                self.assertLessEqual(tokens + builder["output_reserve_tokens"], rung)
                self.assertEqual(count, cf.fit_record_count(fixture, rung, prompt_tokens)[0])
        with self.assertRaisesRegex(ValueError, "occupancy"):
            cf.fit_record_count(fixture, 98304, lambda _: 1000)
        reserve = cf.load_manifest()["report_card"]["long_context_output_reserve_tokens"]
        self.assertLessEqual(cf.fit_record_count(fixture, 98304, prompt_tokens, reserve)[1] + reserve, 98304)

    def test_the_long_session_is_built_from_the_frozen_sources(self):
        script = ROOT / "tools/acceptance/tasks/long-session/session.py"
        lines = subprocess.run([sys.executable, "-B", script, ROOT], capture_output=True, text=True, check=True).stdout.splitlines()
        messages = [json.loads(line).get("message", {}) for line in lines]
        self.assertIn("RR-4417", messages[1]["content"][0]["text"])
        self.assertNotIn("RR-4417", json.dumps(messages[2:]) + (script.parent / "prompt.md").read_text())


if __name__ == "__main__":
    unittest.main()
