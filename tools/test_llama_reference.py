"""Identity refusals of the reference build; fixtures never stand in for compilation evidence."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import llama_reference


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.source = self.base / "source"
        self.source.mkdir()
        self.git("init", "-q")
        (self.source / "file").write_text("pinned\n")
        self.git("add", "file")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "-qm", "pin")
        commit, tree = self.git("rev-parse", "HEAD", "HEAD^{tree}").split()
        self.lock = {"tag": "b1", "commit": commit, "tree": tree}
        self.replace("pin", lambda: self.lock)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.source, text=True)

    def replace(self, name, value):
        patcher = patch.object(llama_reference, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def refuse_build(self, message, out=None):
        out = out or self.base / "out"
        args = argparse.Namespace(source=self.source, out=out, jobs=1, cc="cc", cxx="c++", gpu_compiler="clang++")
        with patch.dict(os.environ, {"PATH": os.environ["PATH"]}, clear=True), self.assertRaisesRegex(RuntimeError, message):
            llama_reference.build(args)
        self.assertFalse(out.exists())

    def test_build_refuses_other_or_modified_source_and_checkout_output(self):
        self.refuse_build("outside the Redrock checkout", llama_reference.ROOT / "reference-out")
        (self.source / "file").write_text("edited\n")
        self.refuse_build("not clean")
        self.git("checkout", "-q", "file")
        self.lock["commit"] = "0" * 40
        self.refuse_build("not the locked revision")

    def test_verify_refuses_changed_files_and_reports_host_drift(self):
        binary = self.base / "out" / "build" / "bin"
        binary.mkdir(parents=True)
        (binary / "llama-server").write_text("built\n")
        record = {"source": self.lock, "sha256": llama_reference.digests(binary),
                  "host_libraries": {"libc.so.6": {"sha256": "old"}}}
        committed = self.base / "committed.json"
        for path in (self.base / "out" / "build.json", committed):
            path.write_text(json.dumps(record))
        self.replace("RECORD", committed)
        self.replace("check_contents", lambda *args: None)
        self.replace("host_libraries", lambda *args: {"libc.so.6": {"sha256": "new"}})
        args = argparse.Namespace(out=self.base / "out")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            llama_reference.verify(args)
        self.assertEqual(list(json.loads(output.getvalue())["host_library_drift"]), ["libc.so.6"])
        (binary / "libextra.so").write_text("injected\n")
        with self.assertRaisesRegex(RuntimeError, "libextra.so"):
            llama_reference.verify(args)
        (binary / "libextra.so").unlink()
        committed.write_text(json.dumps(record | {"sha256": {"llama-server": "other"}}))
        with self.assertRaisesRegex(RuntimeError, "committed.json: llama-server"):
            llama_reference.verify(args)


if __name__ == "__main__":
    unittest.main()
