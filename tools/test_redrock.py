"""Build-orchestration regressions; fake toolchains never stand in for compilation evidence."""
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

import redrock


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "source"
        self.root.mkdir()
        self.root_patch = patch.object(redrock, "ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        # run's default cwd is bound at definition time; route it to the fixture.
        original_run = redrock.run
        self.run_patch = patch.object(redrock, "run", lambda args, cwd=None, env=None: original_run(args, cwd or self.root, env))
        self.run_patch.start()
        self.addCleanup(self.run_patch.stop)
        self.git(self.root, "init", "-b", "fixture")
        dep = self.root / redrock.DEPENDENCY
        dep.mkdir(parents=True)
        self.git(dep, "init", "-b", "fixture")
        (dep / "LICENSE").write_text("Dependency license\n")
        self.commit(dep)
        self.pin = self.git(dep, "rev-parse", "HEAD").strip()
        (self.root / "redrock.lock.json").write_text(json.dumps({"llama_cpp": {"commit": self.pin}}))
        (self.root / "LICENSE").write_text("Engine license\n")
        for name in redrock.GUIDES:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                path.write_text(name + "\n")
        (self.root / ".gitmodules").write_text('[submodule "third_party/llama.cpp"]\n\tpath = third_party/llama.cpp\n\turl = https://example.invalid/no-download\n')
        self.commit(self.root)
        self.bin = self.base / "toolchain"
        self.bin.mkdir()
        tool = self.bin / "cmake"
        tool.write_text('''#!/usr/bin/env python3
import json, os, pathlib, sys
args = sys.argv[1:]
if args == ['--version']:
    print('Fixture toolchain, not a compiler')
elif '-S' in args:
    build = pathlib.Path(args[args.index('-B') + 1])
    build.mkdir(parents=True)
    ggml = pathlib.Path(__file__).with_name('configured-ggml')
    (build / 'CMakeCache.txt').write_text('ggml_SOURCE_DIR:STATIC=' + ggml.read_text() + '\\n' if ggml.exists() else '')
    (build / 'flags.json').write_text(json.dumps(args))
    (build / 'configure-environment.json').write_text(json.dumps(dict(os.environ)))
    source = pathlib.Path(args[args.index('-S') + 1])
    if (source.parent / 'mutate').exists():
        (source / 'LICENSE').write_text('unexpected configure mutation')
else:
    build = pathlib.Path(args[1])
    (build / 'build-environment.json').write_text(json.dumps(dict(os.environ)))
    binary = build / 'bin'
    binary.mkdir()
    for target in args[args.index('--target') + 1:]:
        name = 'libstrata_kq.so' if target == 'strata_kq' else target
        if 'polystrata-qwen4' in json.loads((build / 'flags.json').read_text())[1]:
            name += '-qwen4'
        (binary / name).write_bytes(('fixture payload: ' + target).encode())
''')
        tool.chmod(0o755)
        self.path_patch = patch.dict(os.environ, {"PATH": str(self.bin) + os.pathsep + os.environ["PATH"]})
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)
        self.args = argparse.Namespace(backend="hip", arch="gfx1201", engine="strata", jobs=1,
                                      candidate=self.base / "candidate", cc="cmake", cxx="cmake", gpu_compiler="cmake")

    def git(self, repo, *args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True, stderr=subprocess.DEVNULL)

    def commit(self, repo):
        self.git(repo, "add", ".")
        self.git(repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@invalid",
                 "-c", "commit.gpgsign=false", "commit", "-m", "Fixture source")

    def test_candidate_contains_only_selected_engine_metadata_and_licenses(self):
        redrock.build_candidate(self.args)
        runtime = self.args.candidate / "runtime"
        self.assertEqual((runtime / "bin/strata").read_bytes(), b"fixture payload: strata")
        self.assertEqual([p.name for p in (runtime / "bin").iterdir()], ["strata"])
        metadata = runtime / "share/redrock"
        for name in ("README.md", "AMD_HIP.md", "QWEN4.md", "BUILD.md", "BATCHING.md"):
            self.assertEqual((metadata / "docs" / name).read_text(), f"docs/{name}\n")
        record = json.loads((metadata / "build.json").read_text())
        self.assertEqual(record["redrock_commit"], self.git(self.root, "rev-parse", "HEAD").strip())
        self.assertEqual(record["sources"]["llama_cpp"]["commit"], self.pin)
        self.assertEqual(record["architecture"], "gfx1201")
        self.assertEqual(record["hardware_qualification"], "unqualified")
        self.assertEqual((metadata / "licenses/third_party/llama.cpp/LICENSE").read_text(), "Dependency license\n")
        self.assertFalse((self.args.candidate / "INCOMPLETE").exists())
        redrock.identity()

    def test_cuda_packages_its_matching_kquant_library_without_changing_target(self):
        self.args.backend, self.args.arch = "cuda", "86"
        self.args.engine = "strata-poly"
        redrock.build_candidate(self.args)
        binary = self.args.candidate / "runtime/bin"
        self.assertEqual({p.name for p in binary.iterdir()}, {"strata-poly", "libstrata_kq.so"})
        flags = json.loads((self.args.candidate / "build/flags.json").read_text())
        self.assertIn("-DCMAKE_CUDA_ARCHITECTURES=86", flags)
        self.assertIn("-DSTRATA_ENABLE_HIP=OFF", flags)
        self.assertIn(f"-DSTRATA_GGML_DIR={self.root / redrock.DEPENDENCY}", flags)
        self.assertIn("-DFETCHCONTENT_FULLY_DISCONNECTED=ON", flags)
        self.assertIn("-DGGML_CPU_KLEIDIAI=OFF", flags)

    def test_dsv41_packages_only_its_runner_and_offline_preparation_files(self):
        self.check_dsv41_package("strata-dsv41", "STRATA_BUILD_DSV41", (
            "docs/DEEPSEEK41-1017.md", "tools/dsv41/pack_gguf.py", "data/dsv41/unsloth-1017-UD-Q8_K_XL.sha256",
            "data/dsv41/chat_template-unsloth-1017.jinja", "third_party/project-maya/NOTICE.md"))

    def test_dsv41_1214_packages_direct_reader_without_1017_packer(self):
        self.check_dsv41_package("strata-dsv41-1214", "STRATA_BUILD_DSV41_1214", (
            "docs/DEEPSEEK41-1214.md", "data/dsv41/ista-1214-IQ2_XXS.sha256",
            "data/dsv41/ista-1214-IQ1_S.sha256", "data/dsv41/ista-1214-IQ1_M.sha256", "data/dsv41/chat_template-ista-1214.jinja",
            "third_party/strata-dsv41-1214/PROVENANCE.md", "third_party/strata-dsv41-1214/LICENSE"))

    def check_dsv41_package(self, engine, option, documents):
        self.args.engine = engine
        for name in documents:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)
        self.commit(self.root)
        for backend, arch in (("hip", "gfx1201"), ("hip", "gfx1101"), ("cuda", "86")):
            with self.subTest(backend=backend, arch=arch):
                self.args.backend, self.args.arch = backend, arch
                self.args.candidate = self.base / arch
                redrock.build_candidate(self.args)
                runtime = self.args.candidate / "runtime"
                self.assertEqual([p.name for p in (runtime / "bin").iterdir()], [engine])
                share = runtime / "share/redrock"
                record = json.loads((share / "build.json").read_text())
                self.assertEqual(set(record["sha256"]), {engine})
                self.assertIn(f"-D{option}=ON", record["cmake_flags"])
                self.assertIn(f"-DCMAKE_{backend.upper()}_ARCHITECTURES={arch}", record["cmake_flags"])
                self.assertEqual(record["hardware_qualification"], "unqualified")
                for name in documents[:-1]:
                    self.assertEqual((share / name).read_text(), name)
                self.assertEqual((share / "licenses" / documents[-1]).read_text(), documents[-1])
                self.assertFalse((self.args.candidate / "INCOMPLETE").exists())

    def test_native_gguf_candidates_package_only_selected_child_and_its_inputs(self):
        for engine in ("strata-hy41-gguf", "maya-nemochonk"):
            self.args.engine = engine
            self.args.backend, self.args.arch = "hip", "gfx1101"
            with self.assertRaisesRegex(RuntimeError, "gfx1201"):
                redrock.build_candidate(self.args)
            docs = [f"third_party/{engine}/PROVENANCE.md"]
            if engine == "maya-nemochonk":
                docs.append("data/nemochonk/chat_template.jinja")
            for name in docs + [f"third_party/{engine}/LICENSE"]:
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name)
            self.commit(self.root)
            for backend, arch in (("hip", "gfx1201"), ("cuda", "86")):
                with self.subTest(engine=engine, backend=backend):
                    self.args.backend, self.args.arch = backend, arch
                    self.args.candidate = self.base / f"{engine}-{arch}"
                    redrock.build_candidate(self.args)
                    runtime = self.args.candidate / "runtime"
                    self.assertEqual([p.name for p in (runtime / "bin").iterdir()], [engine])
                    share = runtime / "share/redrock"
                    for name in docs:
                        self.assertEqual((share / name).read_text(), name)
                    self.assertTrue((share / f"licenses/third_party/{engine}/LICENSE").is_file())

    def test_inkling_candidate_selects_hip_engine_and_retains_maya_license(self):
        self.args.engine = "strata-ik2"
        notice = self.root / "third_party/project-maya/NOTICE.md"
        notice.parent.mkdir(parents=True)
        notice.write_text("Maya HIP slice provenance\n")
        (notice.parent / "LICENSE").write_text("Maya MIT license\n")
        guide = self.root / "docs/INKLING_MINI_HIP.md"
        guide.write_text("Unqualified Inkling candidate reconstruction\n")
        inputs = self.root / "docs/qualification/inkling-mini-hip-inputs.json"
        inputs.parent.mkdir()
        inputs.write_text('{"status": "pending"}\n')
        (guide.parent / "KERNEL_POLICY.md").write_text("Target the running platform\n")
        qualification = inputs.parent / "inkling-mini-hip-qualification.json"
        qualification.write_text('{"status": "fixture historical proof"}\n')
        raw = inputs.parent / "inkling-mini-hip/api.json"
        raw.parent.mkdir()
        raw.write_text('{"fixture": true}\n')
        self.commit(self.root)
        redrock.build_candidate(self.args)
        runtime = self.args.candidate / "runtime"
        self.assertEqual({p.name for p in (runtime / "bin").iterdir()}, {"strata-ik2"})
        flags = json.loads((self.args.candidate / "build/flags.json").read_text())
        self.assertIn("-DSTRATA_BUILD_IK2=ON", flags)
        self.assertIn("-DSTRATA_ENABLE_CUDA=OFF", flags)
        self.assertIn("-DCMAKE_HIP_ARCHITECTURES=gfx1201", flags)
        self.assertIn("-DSTRATA_FRONTEND=OFF", flags)
        metadata = runtime / "share/redrock"
        self.assertEqual((metadata / "licenses/third_party/project-maya/NOTICE.md").read_text(), notice.read_text())
        self.assertEqual((metadata / "docs/INKLING_MINI_HIP.md").read_text(), guide.read_text())
        self.assertEqual((metadata / "docs/qualification/inkling-mini-hip-inputs.json").read_text(), inputs.read_text())
        self.assertEqual((metadata / "docs/qualification/inkling-mini-hip-qualification.json").read_text(), qualification.read_text())
        self.assertEqual((metadata / "docs/qualification/inkling-mini-hip/api.json").read_text(), raw.read_text())
        record = json.loads((metadata / "build.json").read_text())
        self.assertEqual(record["engine"], "strata-ik2")
        self.assertEqual(set(record["sha256"]), {"strata-ik2"})
        self.assertEqual(record["hardware_qualification"], "unqualified")

    def test_hy4_builds_only_standalone_gfx1201_runner(self):
        self.args.engine = "strata-hy4"
        for backend, arch in [("hip", "gfx1101"), ("cuda", "86")]:
            self.args.backend, self.args.arch = backend, arch
            with self.assertRaisesRegex(RuntimeError, "require HIP and gfx1201"):
                redrock.build_candidate(self.args)
            self.assertFalse(self.args.candidate.exists())
        self.args.backend, self.args.arch = "hip", "gfx1201"
        source = self.root / "src/hy4flash"
        source.mkdir(parents=True)
        (source / "LICENSE").write_text("Hy4 engine license\n")
        docs = self.root / "docs"
        for name in ("HY4.md", "HY4_HIP_FEASIBILITY.md", "KERNEL_POLICY.md"):
            (docs / name).write_text(name + "\n")
        self.commit(self.root)
        redrock.build_candidate(self.args)
        flags = json.loads((self.args.candidate / "build/flags.json").read_text())
        self.assertEqual(flags[:2], ["-S", str(source)])
        self.assertIn("-DHY4_HIP=ON", flags)
        self.assertIn("-DCMAKE_HIP_ARCHITECTURES=gfx1201", flags)
        runtime = self.args.candidate / "runtime"
        self.assertEqual([p.name for p in (runtime / "bin").iterdir()], ["strata-hy4"])
        metadata = runtime / "share/redrock"
        self.assertEqual((metadata / "licenses/src/hy4flash/LICENSE").read_text(), "Hy4 engine license\n")
        self.assertEqual((metadata / "docs/HY4_HIP_FEASIBILITY.md").read_text(), "HY4_HIP_FEASIBILITY.md\n")

    def import_qwen4_engine(self):
        tree = self.root / "third_party/polystrata-qwen4"
        ggml = tree / "third_party/strata-ggml"
        (ggml / "ggml").mkdir(parents=True)
        (ggml / "ggml/CMakeLists.txt").write_text("fixture ggml\n")
        (ggml / "LICENSE").write_text("Bundled ggml license\n")
        (tree / "LICENSE").write_text("Imported engine license\n")
        lock = {"llama_cpp": {"commit": self.pin}, redrock.IMPORTED_ENGINE: {
            "commit": "c" * 40, "path": "third_party/polystrata-qwen4", "tree": "tree-at-import",
            "bundled_ggml": {"url": "fixture", "commit": "b" * 40, "path": "third_party/polystrata-qwen4/third_party/strata-ggml"}}}
        (self.root / "redrock.lock.json").write_text(json.dumps(lock))
        self.commit(self.root)
        self.args.engine = "strata-poly-qwen4"
        return tree, ggml

    def test_qwen4_engine_builds_the_imported_tree_with_its_own_ggml(self):
        tree, ggml = self.import_qwen4_engine()
        for backend, arch, configured in (("hip", "gfx1201", False), ("cuda", "86", True)):
            with self.subTest(backend=backend):
                self.args.backend, self.args.arch = backend, arch
                self.args.candidate = self.base / backend
                if configured:
                    (self.bin / "configured-ggml").write_text(str(ggml / "ggml"))
                redrock.build_candidate(self.args)
                runtime = self.args.candidate / "runtime"
                self.assertEqual({p.name: p.read_bytes() for p in (runtime / "bin").iterdir()},
                                 {"strata-poly-qwen4": b"fixture payload: strata-poly"})
                flags = json.loads((self.args.candidate / "build/flags.json").read_text())
                self.assertEqual(flags[flags.index("-S") + 1], str(tree))
                self.assertEqual([f for f in flags if f.startswith("-DSTRATA_GGML_DIR=")], [f"-DSTRATA_GGML_DIR={ggml}"])
                self.assertIn("-DFETCHCONTENT_FULLY_DISCONNECTED=ON", flags)
                metadata = runtime / "share/redrock"
                record = json.loads((metadata / "build.json").read_text())
                self.assertEqual(set(record["sha256"]), {"strata-poly-qwen4"})
                # The directory's own tree, not the lock's identity of the original import.
                self.assertEqual(record["engine_source"], {
                    "path": "third_party/polystrata-qwen4", "lock_entry": "polystrata_qwen4",
                    "tree": self.git(self.root, "rev-parse", "HEAD:third_party/polystrata-qwen4").strip()})
                self.assertEqual(record["bundled_ggml"], {
                    "url": "fixture", "commit": "b" * 40, "path": "third_party/polystrata-qwen4/third_party/strata-ggml",
                    "tree": self.git(self.root, "rev-parse", "HEAD:third_party/polystrata-qwen4/third_party/strata-ggml").strip(),
                    "configured": configured})
                self.assertEqual((metadata / "licenses/third_party/polystrata-qwen4/third_party/strata-ggml/LICENSE").read_text(),
                                 "Bundled ggml license\n")
                self.assertFalse((self.args.candidate / "INCOMPLETE").exists())

    def test_qwen4_engine_configured_with_another_ggml_stays_incomplete(self):
        self.import_qwen4_engine()
        (self.bin / "configured-ggml").write_text(str(self.root / redrock.DEPENDENCY / "ggml"))
        with self.assertRaisesRegex(RuntimeError, "another ggml"), contextlib.redirect_stderr(io.StringIO()):
            redrock.build_candidate(self.args)
        self.assertTrue((self.args.candidate / "INCOMPLETE").exists())
        self.assertFalse((self.args.candidate / "runtime/share/redrock/build.json").exists())

    def test_qwen4_engine_rejects_unadopted_architecture_before_creating_candidate(self):
        self.import_qwen4_engine()
        self.args.arch = "gfx1101"
        with self.assertRaisesRegex(RuntimeError, "gfx1201 or CUDA 86"):
            redrock.build_candidate(self.args)
        self.assertFalse(self.args.candidate.exists())

    def test_independent_engine_recipe_uses_shared_candidate_orchestration(self):
        guide = self.root / "docs/FIXTURE.md"
        guide.write_text("Fixture recipe guide\n")
        self.commit(self.root)
        recipe = redrock.Recipe(
            source=self.root, targets=("fixture-engine",), outputs=("fixture-engine",),
            defines=(("STRATA_BUILD_IK2", "OFF"), ("STRATA_BUILD_FIXTURE", "ON")),
            documents=("docs/FIXTURE.md",),
        )
        self.args.engine = "fixture-engine"
        with patch.dict(redrock.RECIPES, {"fixture-engine": lambda args: recipe}):
            redrock.build_candidate(self.args)
        runtime = self.args.candidate / "runtime"
        self.assertEqual((runtime / "bin/fixture-engine").read_bytes(), b"fixture payload: fixture-engine")
        flags = json.loads((self.args.candidate / "build/flags.json").read_text())
        self.assertIn("-DSTRATA_BUILD_FIXTURE=ON", flags)
        self.assertIn("-DSTRATA_FRONTEND=OFF", flags)
        self.assertEqual((runtime / "share/redrock/docs/FIXTURE.md").read_text(), "Fixture recipe guide\n")
        self.assertFalse((self.args.candidate / "INCOMPLETE").exists())

    def test_recipe_cannot_escape_checkout_or_override_shared_flags(self):
        self.args.engine = "fixture-engine"
        outside = self.base / "outside-source"
        outside.mkdir()
        link = self.root / "linked-source"
        link.symlink_to(outside, target_is_directory=True)
        for source in (outside, link):
            recipe = redrock.Recipe(source=source, targets=("fixture-engine",), outputs=("fixture-engine",))
            with patch.dict(redrock.RECIPES, {"fixture-engine": lambda args: recipe}):
                with self.assertRaisesRegex(RuntimeError, "inside the Redrock checkout"):
                    redrock.build_candidate(self.args)
            self.assertFalse(self.args.candidate.exists())
        link.unlink()
        recipe = redrock.Recipe(source=self.root, targets=("fixture-engine",), outputs=("fixture-engine",),
                                defines=(("STRATA_FRONTEND", "ON"),))
        with patch.dict(redrock.RECIPES, {"fixture-engine": lambda args: recipe}):
            with self.assertRaisesRegex(RuntimeError, "shared build flag"):
                redrock.build_candidate(self.args)
        self.assertFalse(self.args.candidate.exists())

    def test_missing_inkling_documents_retain_incomplete_candidate(self):
        self.args.engine = "strata-ik2"
        with self.assertRaises(FileNotFoundError), contextlib.redirect_stderr(io.StringIO()):
            redrock.build_candidate(self.args)
        self.assertTrue((self.args.candidate / "INCOMPLETE").exists())
        self.assertFalse((self.args.candidate / "runtime/share/redrock/build.json").exists())

    def test_inkling_rejects_other_backend_or_architecture_before_creating_candidate(self):
        self.args.engine = "strata-ik2"
        for backend, arch in (("cuda", "86"), ("hip", "gfx1101")):
            with self.subTest(backend=backend, arch=arch):
                self.args.backend, self.args.arch = backend, arch
                with self.assertRaisesRegex(RuntimeError, "one R9700"):
                    redrock.build_candidate(self.args)
                self.assertFalse(self.args.candidate.exists())

    def test_build_environment_is_controlled_and_recorded(self):
        overrides = (
            "CMAKE_TOOLCHAIN_FILE", "CFLAGS", "CXXFLAGS", "CUDAFLAGS", "HIPFLAGS", "LDFLAGS", "CPPFLAGS",
            "CMAKE_C_COMPILER_LAUNCHER", "CMAKE_CXX_COMPILER_LAUNCHER", "CMAKE_CUDA_COMPILER_LAUNCHER",
            "CMAKE_HIP_COMPILER_LAUNCHER", "CMAKE_PREFIX_PATH", "NVCC_PREPEND_FLAGS", "NVCC_APPEND_FLAGS",
            "CC", "CXX", "CUDACXX", "CUDAHOSTCXX", "HIPCXX", "HIPHOSTCXX",
        )
        for name in overrides:
            with self.subTest(variable=name), patch.dict(os.environ, {name: f"override-payload-{name}"}):
                self.args.candidate = self.base / name
                with self.assertRaises(RuntimeError):
                    redrock.build_candidate(self.args)
                self.assertFalse(self.args.candidate.exists())
        self.args.candidate = self.base / "controlled-candidate"
        with patch.dict(os.environ, {"CPATH": "unreviewed-include-path", "BASH_ENV": "unreviewed-shell-script",
                                     "ROCM_PATH": "explicit-platform-path", "LC_ALL": "C"}):
            redrock.build_candidate(self.args)
        record = json.loads((self.args.candidate / "runtime/share/redrock/build.json").read_text())
        for stage in ("configure", "build"):
            consumed = json.loads((self.args.candidate / f"build/{stage}-environment.json").read_text())
            self.assertEqual(consumed, record["build_environment"])
            self.assertEqual(consumed["ROCM_PATH"], "explicit-platform-path")
            self.assertNotIn("CPATH", consumed)
            self.assertNotIn("BASH_ENV", consumed)
            self.assertTrue(set(overrides).isdisjoint(consumed))
        self.assertFalse((self.args.candidate / "INCOMPLETE").exists())

    def test_existing_installation_and_rollback_remain_untouched(self):
        self.args.candidate.mkdir()
        active = self.args.candidate / "model-or-rollback"
        active.write_bytes(b"keep me")
        with self.assertRaises(RuntimeError):
            redrock.build_candidate(self.args)
        self.assertEqual(active.read_bytes(), b"keep me")
        self.assertEqual(list(self.args.candidate.iterdir()), [active])

    def test_unsupported_architecture_does_not_fall_back_or_create_candidate(self):
        self.args.arch = "86"
        with self.assertRaises(RuntimeError):
            redrock.build_candidate(self.args)
        self.assertFalse(self.args.candidate.exists())

    def test_dirty_dependency_and_lock_mismatch_fail_before_configuration(self):
        (self.root / redrock.DEPENDENCY / "LICENSE").write_text("local work")
        with self.assertRaises(RuntimeError):
            redrock.build_candidate(self.args)
        self.assertFalse(self.args.candidate.exists())
        self.git(self.root / redrock.DEPENDENCY, "restore", "LICENSE")
        lock = self.root / "redrock.lock.json"
        lock.write_text(json.dumps({"llama_cpp": {"commit": "0" * 40}}))
        self.commit(self.root)
        with self.assertRaises(RuntimeError):
            redrock.build_candidate(self.args)
        self.assertFalse(self.args.candidate.exists())

    def test_missing_toolchain_never_acquires_or_creates_candidate(self):
        self.args.gpu_compiler = "redrock-absent-compiler"
        with self.assertRaises(RuntimeError):
            redrock.build_candidate(self.args)
        self.assertFalse(self.args.candidate.exists())

    def test_configure_source_mutation_leaves_only_incomplete_candidate(self):
        (self.root.parent / "mutate").touch()
        with self.assertRaises(RuntimeError), contextlib.redirect_stderr(io.StringIO()):
            redrock.build_candidate(self.args)
        self.assertTrue((self.args.candidate / "INCOMPLETE").exists())
        self.assertFalse((self.args.candidate / "runtime").exists())

    def lock_patch(self, patch_text, digest=None, base=None):
        patch_file = self.root / "patches/llama.cpp/fixture.patch"
        patch_file.parent.mkdir(parents=True, exist_ok=True)
        patch_file.write_text(patch_text)
        entry = {"base": base or self.pin, "patches": [{
            "path": "patches/llama.cpp/fixture.patch", "source": "fixture",
            "sha256": digest or redrock.hashlib.sha256(patch_text.encode()).hexdigest()}]}
        (self.root / "redrock.lock.json").write_text(json.dumps({"llama_cpp": {"commit": self.pin, "url": "fixture"},
                                                                 redrock.PATCHED_SOURCE: entry}))
        self.commit(self.root)

    PATCH = ("Fixture backport\n\ndiff --git a/LICENSE b/LICENSE\n--- a/LICENSE\n+++ b/LICENSE\n"
             "@@ -1 +1,2 @@\n Dependency license\n+Backported line\n")

    def test_qwen4_source_patches_a_reproducible_copy_and_leaves_the_dependency(self):
        self.lock_patch(self.PATCH)
        records = []
        for name in ("first", "second"):
            out = self.base / name
            redrock.prepare_qwen4_source(out)
            self.assertEqual((out / "llama.cpp/LICENSE").read_text(), "Dependency license\nBackported line\n")
            records.append(json.loads((out / "source.json").read_text()))
        self.assertEqual(records[0], records[1])
        self.assertEqual(records[0]["base"]["commit"], self.pin)
        self.assertEqual(records[0]["patches"][0]["sha256"], redrock.hashlib.sha256(self.PATCH.encode()).hexdigest())
        self.assertEqual((self.root / redrock.DEPENDENCY / "LICENSE").read_text(), "Dependency license\n")
        redrock.identity()

    def test_qwen4_source_refuses_mismatched_inputs_before_writing(self):
        out = self.base / "prepared"
        cases = {
            "digest": dict(digest="0" * 64),
            "base": dict(base="1" * 40),
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.lock_patch(self.PATCH, **change)
                with self.assertRaises(RuntimeError):
                    redrock.prepare_qwen4_source(out)
                self.assertFalse(out.exists())
        self.lock_patch(self.PATCH.replace(" Dependency license", " Other license"))
        with self.assertRaises(subprocess.CalledProcessError), contextlib.redirect_stderr(io.StringIO()):
            redrock.prepare_qwen4_source(out)
        self.assertFalse((out / "source.json").exists())
        self.lock_patch(self.PATCH)
        for target in (self.root / "inside", out):
            with self.assertRaises(RuntimeError):
                redrock.prepare_qwen4_source(target)
        self.assertEqual((self.root / redrock.DEPENDENCY / "LICENSE").read_text(), "Dependency license\n")

    def test_prepare_of_ready_source_is_offline_and_does_not_move_dependency(self):
        with patch.object(redrock.subprocess, "run", wraps=subprocess.run) as calls:
            redrock.prepare()
        self.assertFalse(any(call.args[0][0:3] == ["git", "submodule", "update"] for call in calls.call_args_list))
        self.assertEqual(self.git(self.root / redrock.DEPENDENCY, "rev-parse", "HEAD").strip(), self.pin)


if __name__ == "__main__":
    unittest.main()
