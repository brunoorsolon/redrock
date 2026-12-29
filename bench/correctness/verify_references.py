"""Replay the frozen top-20 numerical controls offline, without a model or GPU."""
import hashlib
import json
from pathlib import Path
import unittest

import numpy as np

from score import kl_bucketed


ROOT = Path(__file__).resolve().parents[2] / "docs/qualification"


class NumericalReferences(unittest.TestCase):
    def distributions(self, path, steps):
        rows = path.read_text().splitlines()[1:]
        self.assertEqual(len(rows), steps, path)
        result = []
        for index, row in enumerate(rows):
            step, _, _, rest, pairs = row.split("\t")
            self.assertEqual(int(step), index)
            ids, logs = zip(*(pair.split(":") for pair in pairs.split()))
            ids = list(map(int, ids))
            self.assertEqual(len(ids), 20)
            self.assertEqual(len(set(ids)), 20)
            probabilities = np.exp(list(map(float, logs)))
            rest = np.exp(float(rest))
            self.assertTrue(0 < rest < 1)
            self.assertLess(abs(probabilities.sum() + rest - 1), 1e-9)
            result.append((ids, probabilities))
        return result

    def test_recorded_controls(self):
        # The original summaries pin prompts but not forced answers. Hash the latter in sequence-name order.
        for control, backend, pairs, digest in (
            ("qwen4-cuda", "cuda", 23, "52838f19361c36a65a1e64a15312b35908ae98be37b1f18ad46eef9aa5553f16"),
            ("qwen4-hip", "hip", 24, "0755a5db756de0dc3bc3a9b171cbe9c5553065de1e5868a818ab943691f9fc02"),
            ("hy4-hip", "hip", 21, "1038b689af63f79794c754e082e6a01c1513515c81624f17cdd934104fce630a"),
        ):
            folder = ROOT / (control + "-control") / "references"
            sequences = json.loads((folder / "summary.json").read_text())["sequences"]
            self.assertEqual(len(sequences), 24)
            key = backend + "_versus_cpu"
            self.assertEqual(sum(key in row for row in sequences.values()), pairs)
            answers = hashlib.sha256()
            for name, row in sorted(sequences.items()):
                with self.subTest(control=control, sequence=name):
                    prompt = (folder / f"{name}.prompt.ids").read_text().strip()
                    self.assertEqual(hashlib.sha256(prompt.encode()).hexdigest(), row["prompt_ids_sha256"])
                    self.assertEqual(len(prompt.split(",")), row["prompt_tokens"])
                    steps = row["steps"]
                    answer = (folder / f"{name}.answer.ids").read_bytes()
                    answers.update(answer)
                    self.assertEqual(len(answer.strip().split(b",")), steps)
                    gpu = self.distributions(folder / f"{name}.gpu.top20.tsv", steps)
                    if key not in row:
                        continue  # Four long sequences have no completed CPU reference.
                    self.assertEqual(row[key]["steps"], steps)
                    cpu = self.distributions(folder / f"{name}.cpu.top20.tsv", steps)
                    floor = [kl_bucketed(ids, p, dict(zip(other, q)), 1.0 - q.sum())[0]
                             for (ids, p), (other, q) in zip(gpu, cpu)]
                    expected = row[key]["kl_top20_mean"]
                    self.assertAlmostEqual(np.mean(floor), expected, delta=1e-9 * expected)
            self.assertEqual(answers.hexdigest(), digest, control)


if __name__ == "__main__":
    unittest.main()
