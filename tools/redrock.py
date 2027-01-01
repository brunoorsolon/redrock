#!/usr/bin/env python3
"""Explicit dependency preparation and fresh, engine-only Linux candidates."""
import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
DEPENDENCY = Path("third_party/llama.cpp")
PATCHED_SOURCE = "llama_cpp_qwen4"
IMPORTED_ENGINE = "polystrata_qwen4"
TARGETS = {"hip": ("gfx1201", "gfx1101"), "cuda": ("86",)}


@dataclass(frozen=True)
class Recipe:
    source: Path
    targets: tuple
    outputs: tuple
    defines: tuple = ()
    documents: tuple = ()
    document_dirs: tuple = ()
    ggml: Path = None  # None: the pinned llama.cpp dependency
    imported: str = None  # lock entry of an engine tree with its own CMake project and ggml


def run(args, cwd=ROOT, env=None):
    return subprocess.check_output([str(a) for a in args], cwd=cwd, env=env, text=True)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def pins():
    lock = json.loads((ROOT / "redrock.lock.json").read_text())
    entry = run(["git", "ls-tree", "HEAD", "--", DEPENDENCY]).split()
    require(entry[:2] == ["160000", "commit"] and entry[2] == lock["llama_cpp"]["commit"],
            "Dependency lock differs from HEAD's gitlink; review and commit the pins together.")
    return lock


def clean(repo):
    require(not run(["git", "status", "--porcelain", "--untracked-files=all", "--ignored"], repo).strip(),
            f"Source is not clean: {repo}. Commit changes and move generated files outside the checkout.")


def identity():
    lock = pins()
    require((ROOT / DEPENDENCY / ".git").exists(),
            "Dependency is missing; run python3 tools/redrock.py prepare explicitly (network required).")
    require(run(["git", "rev-parse", "HEAD"], ROOT / DEPENDENCY).strip() == lock["llama_cpp"]["commit"],
            "Dependency revision mismatch; preserve local work and check out the locked commit explicitly.")
    clean(ROOT / DEPENDENCY)
    clean(ROOT)
    return {"redrock_commit": run(["git", "rev-parse", "HEAD"]).strip(), "sources": lock}


def prepare():
    pins()
    if not (ROOT / DEPENDENCY / ".git").exists():
        require(not (ROOT / DEPENDENCY).exists() or not any((ROOT / DEPENDENCY).iterdir()),
                "Dependency directory is nonempty; preserve it before initializing the pinned submodule.")
        subprocess.run(["git", "submodule", "update", "--init", "--checkout", "--", str(DEPENDENCY)],
                       cwd=ROOT, check=True)
    identity()
    print("Pinned dependency is ready. Build does not acquire dependencies.")


def tree_digest(path):
    """SHA-256 over every file's relative path, kind and content, so two preparations compare by one value."""
    digest = hashlib.sha256()
    for item in sorted(path.rglob("*")):
        if item.is_symlink():
            kind, data = "link", os.readlink(item).encode()
        elif item.is_file():
            kind, data = ("exec" if os.access(item, os.X_OK) else "file"), item.read_bytes()
        else:
            continue
        digest.update(f"{item.relative_to(path).as_posix()}\0{kind}\0{hashlib.sha256(data).hexdigest()}\n".encode())
    return digest.hexdigest()


def prepare_qwen4_source(out):
    """Export the locked base into a new directory and apply the locked patches there; the submodule is only read."""
    provenance = identity()
    lock = provenance["sources"]
    entry = lock[PATCHED_SOURCE]
    require(entry["base"] == lock["llama_cpp"]["commit"],
            "Patched-source base differs from the dependency lock; review and commit the pins together.")
    patches = []
    for patch in entry["patches"]:
        path = (ROOT / patch["path"]).resolve()
        require(path.is_relative_to(ROOT.resolve()) and path.is_file(), f"Locked patch is missing: {patch['path']}")
        require(hashlib.sha256(path.read_bytes()).hexdigest() == patch["sha256"],
                f"Patch digest differs from the lock: {patch['path']}. Review the patch and commit the lock with it.")
        patches.append(path)
    out = out.expanduser().resolve()
    require(not out.is_relative_to(ROOT.resolve()) and not ROOT.resolve().is_relative_to(out),
            "Prepared source must be outside the Redrock checkout and must not contain it.")
    require(not out.exists(), "Prepared source already exists; choose a new path.")
    require(out.parent.is_dir(), f"Parent directory does not exist: {out.parent}")
    dependency = ROOT / DEPENDENCY
    out.mkdir()
    source = out / "llama.cpp"
    # From the commit object, not the working tree; nothing is written to the submodule or its Git directory.
    # Python before 3.11.4 has no extraction filters; git archive of a commit never emits absolute or ".." paths.
    safe = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
    with subprocess.Popen(["git", "archive", "--format=tar", entry["base"]], cwd=dependency,
                          stdout=subprocess.PIPE) as archive, tarfile.open(fileobj=archive.stdout, mode="r|") as tar:
        tar.extractall(source, **safe)
    require(archive.returncode == 0, "git archive of the locked base failed.")
    # The ceiling keeps git apply from treating an enclosing repository as the patch root.
    environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"GIT_CEILING_DIRECTORIES": str(out)}
    for path in patches:
        for mode in (["--check"], []):
            subprocess.run(["git", "apply", *mode, str(path)], cwd=source, env=environment, check=True)
    require(identity() == provenance, "Source identity changed during preparation.")
    record = {
        "redrock_commit": provenance["redrock_commit"],
        "base": {"url": lock["llama_cpp"]["url"], "commit": entry["base"],
                 "tree": run(["git", "rev-parse", entry["base"] + "^{tree}"], dependency).strip()},
        "patches": entry["patches"],
        "source": source.name,
        "tree_sha256": tree_digest(source),
    }
    (out / "source.json").write_text(json.dumps(record, indent=2) + "\n")
    print(f"Prepared source: {source} (tree {record['tree_sha256']}); configure with -DSTRATA_GGML_DIR={source}")


def executable(value):
    path = shutil.which(value)
    require(path, f"Required tool '{value}' is missing. Provision it explicitly; Redrock installs nothing.")
    return str(Path(path).resolve())


def build_environment():
    overrides = sorted(name for name, value in os.environ.items() if value and (
        name.startswith(("CMAKE_", "NVCC_")) or name in {
            "CC", "CXX", "CUDACXX", "CUDAHOSTCXX", "HIPCXX", "HIPHOSTCXX",
            "CFLAGS", "CXXFLAGS", "CUDAFLAGS", "HIPFLAGS", "CPPFLAGS", "LDFLAGS"}))
    require(not overrides,
            f"Unset ambient build overrides: {', '.join(overrides)}. Select compilers with --cc, --cxx and --gpu-compiler.")
    # Preserve only platform discovery/loading inputs; never pass compiler or build-system injection variables.
    return {name: value for name, value in os.environ.items() if name in {
        "PATH", "HOME", "TMPDIR", "LD_LIBRARY_PATH", "CUDA_PATH", "ROCM_PATH", "HIP_PATH"}} | {"LC_ALL": "C"}


def _engine_recipe(args, defines, documents=(), document_dirs=()):
    sidecar = (("strata_kq", "libstrata_kq.so"),) if args.backend == "cuda" else ()
    return Recipe(
        source=ROOT,
        targets=(args.engine,) + tuple(target for target, _ in sidecar),
        outputs=(args.engine,) + tuple(output for _, output in sidecar),
        defines=defines,
        documents=documents,
        document_dirs=document_dirs,
    )


def strata_recipe(args):
    return _engine_recipe(args, (("STRATA_BUILD_IK2", "OFF"),))


def strata_poly_recipe(args):
    return _engine_recipe(args, (("STRATA_BUILD_IK2", "OFF"),))


def strata_ik2_recipe(args):
    require((args.backend, args.arch) == ("hip", "gfx1201"),
            "strata-ik2 candidates currently require HIP and gfx1201 (one R9700).")
    documents = (
        "docs/INKLING_MINI_HIP.md", "docs/KERNEL_POLICY.md",
        "docs/qualification/inkling-mini-hip-inputs.json",
        "docs/qualification/inkling-mini-hip-qualification.json",
    )
    return _engine_recipe(args, (("STRATA_BUILD_IK2", "ON"),), documents,
                          document_dirs=("docs/qualification/inkling-mini-hip",))


def strata_poly_qwen4_recipe(args):
    require((args.backend, args.arch) in {("hip", "gfx1201"), ("cuda", "86")},
            "strata-poly-qwen4 candidates require HIP gfx1201 or CUDA 86.")
    entry = pins()[IMPORTED_ENGINE]
    # The tree's CMake target is strata-poly; its output file is strata-poly-qwen4. It has no k-quant sidecar.
    return Recipe(source=ROOT / entry["path"], targets=("strata-poly",), outputs=(args.engine,),
                  ggml=ROOT / entry["bundled_ggml"]["path"], imported=IMPORTED_ENGINE)


def strata_hy4_recipe(args):
    require((args.backend, args.arch) == ("hip", "gfx1201"),
            "strata-hy4 candidates require HIP and gfx1201 (one R9700).")
    return Recipe(source=ROOT / "src/hy4flash", targets=(args.engine,), outputs=(args.engine,),
                  defines=(("HY4_HIP", "ON"),),
                  documents=("docs/HY4.md", "docs/HY4_HIP_FEASIBILITY.md", "docs/KERNEL_POLICY.md"))


def strata_dsv41_recipe(args):
    # DSV41 links its own kernels, not the CUDA K-quant sidecar used by strata/strata-poly.
    return Recipe(source=ROOT, targets=(args.engine,), outputs=(args.engine,),
                  defines=(("STRATA_BUILD_DSV41", "ON"),),
                  documents=("docs/DEEPSEEK41-1017.md", "data/dsv41/unsloth-1017-UD-Q8_K_XL.sha256",
                             "data/dsv41/chat_template-unsloth-1017.jinja", "tools/dsv41/pack_gguf.py"))


def strata_dsv41_1214_recipe(args):
    return Recipe(source=ROOT, targets=(args.engine,), outputs=(args.engine,),
                  defines=(("STRATA_BUILD_DSV41_1214", "ON"),),
                  documents=("docs/DEEPSEEK41-1214.md", "data/dsv41/ista-1214-IQ2_XXS.sha256",
                             "data/dsv41/ista-1214-IQ1_S.sha256", "data/dsv41/ista-1214-IQ1_M.sha256",
                             "data/dsv41/chat_template-ista-1214.jinja", "third_party/strata-dsv41-1214/PROVENANCE.md"))


def native_gguf_recipe(args):
    require((args.backend, args.arch) in {("hip", "gfx1201"), ("cuda", "86")},
            f"{args.engine} candidates require HIP gfx1201 or CUDA 86.")
    path = "third_party/" + args.engine
    docs = (path + "/PROVENANCE.md",)
    if args.engine == "maya-nemochonk":
        docs += ("data/nemochonk/chat_template.jinja",)
    return Recipe(source=ROOT / path, targets=(args.engine,), outputs=(args.engine,), documents=docs)


RECIPES = {"strata": strata_recipe, "strata-poly": strata_poly_recipe, "strata-ik2": strata_ik2_recipe,
           "strata-poly-qwen4": strata_poly_qwen4_recipe, "strata-hy4": strata_hy4_recipe,
           "strata-dsv41": strata_dsv41_recipe, "strata-dsv41-1214": strata_dsv41_1214_recipe,
           "maya-nemochonk": native_gguf_recipe, "strata-hy41-gguf": native_gguf_recipe}


def configure_args(args, build, compilers):
    recipe = RECIPES[args.engine](args)
    flags = {
        "CMAKE_BUILD_TYPE": "Release", "CMAKE_C_COMPILER": compilers["cc"],
        "CMAKE_CXX_COMPILER": compilers["cxx"],
        "CMAKE_RUNTIME_OUTPUT_DIRECTORY": str(build / "bin"),
        "CMAKE_LIBRARY_OUTPUT_DIRECTORY": str(build / "bin"),
        "CMAKE_SKIP_RPATH": "ON", "STRATA_GGML_DIR": str(recipe.ggml or ROOT / DEPENDENCY),
        "STRATA_PORTABLE": "ON", "STRATA_NATIVE_EXPERTS": "ON",
        "STRATA_FRONTEND": "OFF", "STRATA_BUILD_TESTS": "OFF",
    }
    rest = {
        "STRATA_ENABLE_CUDA": "ON" if args.backend == "cuda" else "OFF",
        "STRATA_ENABLE_HIP": "ON" if args.backend == "hip" else "OFF",
        "STRATA_PREFILL_MMQ": "ON" if args.backend == "hip" else "OFF",
        "STRATA_MMQ_KQUANTS": "ON", "STRATA_Q6K_EXPERTS": "ON",
        "GGML_CPU_KLEIDIAI": "OFF", "GGML_OPENMP_FETCH": "OFF",
        "GGML_CCACHE": "OFF", "FETCHCONTENT_FULLY_DISCONNECTED": "ON",
        "FETCHCONTENT_UPDATES_DISCONNECTED": "ON",
    }
    if args.backend == "cuda":
        rest.update(CMAKE_CUDA_ARCHITECTURES=args.arch, CMAKE_CUDA_COMPILER=compilers["gpu"],
                    CMAKE_CUDA_HOST_COMPILER=compilers["cxx"])
    else:
        rest.update(CMAKE_HIP_ARCHITECTURES=args.arch, CMAKE_HIP_COMPILER=compilers["gpu"])
    defines = dict(recipe.defines)
    overrides = set(defines) & (set(flags) | set(rest))
    require(not overrides,
            f"Engine recipe cannot override shared build flag(s): {', '.join(sorted(overrides))}")
    flags.update(defines)
    flags.update(rest)
    return [f"-D{k}={v}" for k, v in flags.items()]


def imported_source_record(recipe, build, lock):
    """Name an imported engine tree and its bundled ggml by their Git trees at HEAD, and say if CMake configured that ggml."""
    entry = lock[recipe.imported]
    ggml = entry["bundled_ggml"]
    # CMake caches each project's source directory, so this is what was configured rather than what was asked for.
    prefix = "ggml_SOURCE_DIR:STATIC="
    configured = [line[len(prefix):] for line in (build / "CMakeCache.txt").read_text().splitlines()
                  if line.startswith(prefix)]
    require(all(Path(path) == recipe.ggml / "ggml" for path in configured),
            f"Build configured another ggml than {ggml['path']}: {', '.join(configured)}")
    return {
        "engine_source": {"path": entry["path"], "tree": run(["git", "rev-parse", f"HEAD:{entry['path']}"]).strip(),
                          "lock_entry": recipe.imported},
        "bundled_ggml": dict(ggml, tree=run(["git", "rev-parse", f"HEAD:{ggml['path']}"]).strip(),
                             configured=bool(configured)),
    }


def licenses(destination):
    for repo, relative in ((ROOT, Path()), (ROOT / DEPENDENCY, DEPENDENCY)):
        for name in run(["git", "ls-files", "-z"], repo).split("\0"):
            if name and Path(name).name.upper().startswith(("LICENSE", "NOTICE", "COPYING", "AUTHORS")):
                target = destination / relative / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(repo / name, target)


# The same README ships in engine-only candidates and complete bundles. Keep its entry points usable offline.
GUIDES = (
    "README.md", "UPSTREAM.md", "RELEASING.md", "LICENSE", "releases/1.0.0.md",
    "docs/README.md", "docs/BUILD.md", "docs/AMD_HIP.md", "docs/PROTOCOL.md", "docs/BATCHING.md",
    "docs/adr/0001-upstream-first.md", "docs/roadmap/README.md", "docs/strata-poly-models.md",
    "docs/QWEN4.md", "docs/INKLING_MINI_MAINLINE.md", "docs/INKLING_MINI_HIP.md",
    "docs/NATIVE-GGUF.md", "docs/HY4.md", "docs/DEEPSEEK41-1017.md", "docs/DEEPSEEK41-1214.md",
)


def copy_documents(recipe, metadata):
    documents = [*GUIDES, *recipe.documents]
    for directory in recipe.document_dirs:
        documents.extend(str(path.relative_to(ROOT)) for path in sorted((ROOT / directory).iterdir()))
    for name in dict.fromkeys(documents):
        target = metadata / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)


def build_candidate(args):
    require(platform.system() == "Linux" and platform.machine() == "x86_64",
            "This bootstrap supports Linux x86-64 build recipes only.")
    require(args.arch in TARGETS[args.backend],
            f"Architecture {args.arch!r} is not a Redrock {args.backend} target; choose {TARGETS[args.backend]}.")
    recipe = RECIPES[args.engine](args)
    source = recipe.source.resolve()
    require(source.is_relative_to(ROOT.resolve()),
            "Engine recipe source must stay inside the Redrock checkout for shared provenance checks.")
    require(args.jobs > 0, "--jobs must be positive.")
    candidate = args.candidate.expanduser().resolve()
    require(not candidate.is_relative_to(ROOT) and not ROOT.is_relative_to(candidate),
            "Candidate must be outside the source checkout and must not contain it.")
    require(not candidate.exists(), "Candidate already exists; choose a new path. Existing installations are never replaced.")
    environment = build_environment()
    provenance = identity()
    cmake = executable("cmake")
    compilers = {"cc": executable(args.cc), "cxx": executable(args.cxx),
                 "gpu": executable(args.gpu_compiler or ("nvcc" if args.backend == "cuda" else "clang++"))}
    build = candidate / "build"
    flags = configure_args(args, build, compilers)
    # A fresh directory prevents inherited CMake caches from enabling acquisition or another backend.
    candidate.mkdir()
    incomplete = candidate / "INCOMPLETE"
    incomplete.write_text("Not an installation: configure/build/package must complete successfully.\n")
    try:
        subprocess.run([cmake, "-S", str(source), "-B", str(build), *flags], env=environment, check=True)
        require(identity() == provenance, "Source identity changed during configuration.")
        subprocess.run([cmake, "--build", str(build), "--parallel", str(args.jobs), "--target", *recipe.targets],
                       env=environment, check=True)
        require(identity() == provenance, "Source identity changed during compilation.")
        package = candidate / "runtime"
        binary = package / "bin"
        binary.mkdir(parents=True)
        for name in recipe.outputs:
            shutil.copy2(build / "bin" / name, binary / name)
        metadata = package / "share" / "redrock"
        metadata.mkdir(parents=True)
        licenses(metadata / "licenses")
        copy_documents(recipe, metadata)
        require(identity() == provenance, "Source identity changed during packaging.")
        record = dict(provenance, backend=args.backend, architecture=args.arch, engine=args.engine,
                          cmake_version=run([cmake, "--version"], env=environment).splitlines()[0],
                          compiler_versions={k: run([v, "--version"], env=environment) for k, v in compilers.items()},
                          cmake_flags=flags, build_environment=environment, hardware_qualification="unqualified",
                          runtime_prerequisites="Linux/glibc, libstdc++, and the matching CUDA or ROCm toolkit and driver; see README.md")
        if recipe.imported:
            record.update(imported_source_record(recipe, build, provenance["sources"]))
        record["sha256"] = {name: hashlib.sha256((binary / name).read_bytes()).hexdigest() for name in recipe.outputs}
        (metadata / "build.json").write_text(json.dumps(record, indent=2) + "\n")
        require(identity() == provenance, "Source identity changed before candidate completion.")
        incomplete.unlink()
    except BaseException:
        print(f"Candidate is incomplete and retained at {candidate}; choose a new path for a retry.", file=sys.stderr)
        raise
    print(f"Candidate runtime: {candidate / 'runtime'} (unqualified; no activation performed)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare", help="explicitly acquire the pinned submodule; never updates an existing checkout")
    commands.add_parser("check", help="verify committed dependency identities and clean source trees offline")
    source = commands.add_parser("qwen4-source", help="offline: export the locked llama.cpp base and apply the locked "
                                 "Qwen4 patches in a new directory outside the checkout")
    source.add_argument("--out", type=Path, required=True)
    build = commands.add_parser("build", help="configure, compile and package an engine in a new candidate directory")
    build.add_argument("--backend", choices=TARGETS, required=True)
    build.add_argument("--arch", required=True)
    build.add_argument("--engine", choices=RECIPES, required=True)
    build.add_argument("--candidate", type=Path, required=True)
    build.add_argument("--jobs", type=int, default=4)
    build.add_argument("--cc", default="cc")
    build.add_argument("--cxx", default="c++")
    build.add_argument("--gpu-compiler", help="nvcc for CUDA or ROCm clang++ for HIP (not hipcc)")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare()
        elif args.command == "check":
            print(json.dumps(identity(), indent=2))
        elif args.command == "qwen4-source":
            prepare_qwen4_source(args.out)
        else:
            build_candidate(args)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"redrock: {error}\n")


if __name__ == "__main__":
    main()
