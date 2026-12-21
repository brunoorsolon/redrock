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
        args = argparse.Namespace(source=self.source, out=out, jobs=1, cc="cc", cxx="c++", gpu_compiler="clang++",
                                  device="GPU-a")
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

    def verify_fixture(self):
        out = self.base / "out"
        binary = out / "build" / "bin"
        binary.mkdir(parents=True)
        (binary / "libggml-cpu.so.1.0").write_text("built\n")
        (binary / "libggml-cpu.so.1").symlink_to("libggml-cpu.so.1.0")
        comgr = self.base / "libamd_comgr.so.3"
        comgr.write_text("host\n")
        # Stands in for a host with the R9700 (GPU-a) and another GPU (GPU-b).
        server = binary / "llama-server"
        server.write_text(f"""#!/bin/sh
echo "calling init: {comgr}" >&2
seen="$ROCR_VISIBLE_DEVICES/$HIP_VISIBLE_DEVICES"
case "$seen" in GPU-a/0|/) echo "  ROCm0: AMD Radeon AI PRO R9700 (1 MiB, 1 MiB free)";; esac
case "$seen" in GPU-b/0|/) echo "  ROCm0: Integrated GPU (1 MiB, 1 MiB free)";; esac
""")
        server.chmod(0o755)
        inputs = {"source": "/s", "out": "/o", "jobs": 1,
                  "tools": {name: f"/usr/bin/{name}" for name in ("cc", "cxx", "gpu", "cmake", "ninja")}}
        self.record = {
            "source": self.lock, "architecture": "gfx1201", "inputs": inputs,
            "commands": llama_reference.recipe(self.lock, **inputs),
            "build_environment": {"HOME": "/home/a", "PATH": "/usr/bin"},
            "tool_versions": dict.fromkeys(inputs["tools"], "1"), "build_packages": ["gcc-1"],
            "sha256": llama_reference.digests(binary), "host_libraries": {"libamd_comgr.so.3": {"sha256": "old"}},
            "hardware_qualification": "unqualified"}
        self.replace("RECORD", self.base / "committed.json")
        self.replace("check_contents", lambda *args: None)
        self.replace("run", lambda *args, **kwargs: "")  # ldd
        self.replace("packages", lambda *args: [])
        return binary

    def verify(self, local={}, committed={}, device="GPU-a"):
        (self.base / "out" / "build.json").write_text(json.dumps(self.record | local))
        llama_reference.RECORD.write_text(json.dumps(self.record | committed))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            llama_reference.verify(argparse.Namespace(out=self.base / "out", device=device))
        return json.loads(output.getvalue())

    def test_verify_refuses_changed_files_and_links(self):
        binary = self.verify_fixture()
        self.assertIn("libamd_comgr.so.3", self.verify()["host_library_drift"])
        (binary / "libextra.so").write_text("injected\n")
        with self.assertRaisesRegex(RuntimeError, "libextra.so"):
            self.verify()
        (binary / "libextra.so").unlink()
        with self.assertRaisesRegex(RuntimeError, "committed.json: libggml-cpu.so.1.0"):
            self.verify(committed={"sha256": self.record["sha256"] | {"libggml-cpu.so.1.0": "other"}})
        # Without its link, the loader would take the library from the host.
        (binary / "libggml-cpu.so.1").unlink()
        with self.assertRaisesRegex(RuntimeError, "libggml-cpu.so.1$"):
            self.verify()

    def test_verify_probes_only_the_selected_r9700(self):
        self.verify_fixture()
        with patch.dict(os.environ, {"ROCR_VISIBLE_DEVICES": "1", "HIP_VISIBLE_DEVICES": "1"}):
            self.verify()
        for device, message in (("GPU-b", "R9700 alone"), ("GPU-unknown", "R9700 alone"),
                                ("0", "UUID"), ("", "UUID"), ("GPU-a,GPU-b", "UUID")):
            with self.subTest(device=device), self.assertRaisesRegex(RuntimeError, message):
                self.verify(device=device)

    def test_verify_requires_metadata_that_can_repeat_the_build(self):
        self.verify_fixture()
        inputs, versions = self.record["inputs"], self.record["tool_versions"]
        for field, value in (("architecture", "gfx1101"), ("hardware_qualification", "qualified"), ("commands", []),
                             ("commands", [["cmake"]]), ("tool_versions", {}), ("tool_versions", versions | {"gpu": ""}),
                             ("build_packages", None), ("inputs", {}), ("inputs", inputs | {"tools": {}})):
            for side in ("local", "committed"):
                with self.subTest(field=field, value=value, side=side), self.assertRaises(RuntimeError):
                    self.verify(**{side: {field: value}})
        self.assertEqual(self.verify(local={"build_environment": {"HOME": "/home/b", "PATH": "/usr/bin"}})["build_differences"], {})
        self.assertEqual(list(self.verify(local={"tool_versions": versions | {"gpu": "2"}})["build_differences"]), ["tool_versions"])


if __name__ == "__main__":
    unittest.main()
