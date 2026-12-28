import struct
import tempfile
import unittest
from pathlib import Path

from score_rows import CEILINGS, VOCAB, row, score


class ScoreRowsTest(unittest.TestCase):
    def test_equal_distribution_and_same_argmax_shift(self):
        flat = (0.0,) * VOCAB
        shifted = (4.0,) * VOCAB
        peaked = (20.0,) + flat[1:]
        self.assertEqual(score(flat, shifted)["kl_nats"], 0)
        changed = score(flat, peaked)
        self.assertEqual(changed["reference"]["argmax"], changed["actual"]["argmax"])
        self.assertGreater(changed["kl_nats"], CEILINGS["cpu-to-hip"])

    def test_missing_truncated_and_nonfinite_rows(self):
        with tempfile.TemporaryDirectory() as output:
            path = Path(output) / "fixture.npy"
            header = f"{{'descr': '<f4', 'fortran_order': False, 'shape': (1, {VOCAB}), }}\n".encode()
            prefix = b"\x93NUMPY\x01\x00" + struct.pack("<H", len(header)) + header
            data = struct.pack("<f", float("nan")) + bytes((VOCAB - 1) * 4)
            path.write_bytes(prefix + data)
            with self.assertRaisesRegex(ValueError, "shape"):
                row(path, 1)
            with self.assertRaisesRegex(ValueError, "nonfinite"):
                score(row(path, 0), (0.0,) * VOCAB)
            path.write_bytes(prefix + data[:-1])
            with self.assertRaisesRegex(ValueError, "shape"):
                row(path, 0)


if __name__ == "__main__":
    unittest.main()
