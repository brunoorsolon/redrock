#!/usr/bin/env python3
"""Build and verify the isolated upstream llama.cpp/HIP control. Offline: see docs/qualification/llama-reference.md."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

from redrock import ROOT, build_environment, clean, executable, require, run

RECORD = ROOT / "docs/qualification/llama-reference-build.json"
TARGETS = ("llama-server", "llama-bench", "llama-perplexity", "llama-tokenize")
ARCHITECTURE = "gfx1201"
DEVICE = "AMD Radeon AI PRO R9700"
MODELS = ("qwen4exp", "hy_v4_flash")


def pin():
    return json.loads((ROOT / "redrock.lock.json").read_text())["llama_cpp_reference"]


def check_source(source, lock):
    # Compare the root too: a plain directory inside another repository would otherwise answer for that repository.
    require(Path(run(["git", "rev-parse", "--show-toplevel"], source).strip()) == source,
            f"Reference source is not a Git checkout: {source}")
    require(run(["git", "rev-parse", "HEAD", "HEAD^{tree}"], source).split() == [lock["commit"], lock["tree"]],
            f"Reference source is not the locked revision {lock['commit']}: {source}")
    clean(source)


def flags(lock, compilers):
    values = {
        "CMAKE_BUILD_TYPE": "Release", "CMAKE_C_COMPILER": compilers["cc"], "CMAKE_CXX_COMPILER": compilers["cxx"],
        "CMAKE_HIP_COMPILER": compilers["gpu"],
        # Not CMAKE_BUILD_RPATH_USE_ORIGIN: it pads RUNPATH with an empty entry, which means the current directory.
        "CMAKE_BUILD_WITH_INSTALL_RPATH": "ON", "CMAKE_INSTALL_RPATH": "$ORIGIN",
        "GGML_HIP": "ON", "GPU_TARGETS": ARCHITECTURE,
        # Explicit CPU features instead of GGML_NATIVE: the recipe must not depend on the build machine.
        "GGML_NATIVE": "OFF", "GGML_AVX_VNNI": "ON", "GGML_AVX512": "ON", "GGML_AVX512_VBMI": "ON",
        "GGML_AVX512_VNNI": "ON", "GGML_AVX512_BF16": "ON",
        # The build acquires nothing. The tools still speak plain HTTP, so runs must also pass --offline.
        "FETCHCONTENT_FULLY_DISCONNECTED": "ON", "GGML_OPENMP_FETCH": "OFF", "LLAMA_LLGUIDANCE": "OFF",
        "LLAMA_BUILD_UI": "OFF", "LLAMA_USE_PREBUILT_UI": "OFF", "LLAMA_CONNECT": "OFF", "LLAMA_OPENSSL": "OFF",
        "GGML_CCACHE": "OFF", "LLAMA_BUILD_TESTS": "OFF", "LLAMA_BUILD_EXAMPLES": "OFF", "LLAMA_BUILD_APP": "OFF",
        # A shallow checkout cannot count upstream's commits.
        "LLAMA_BUILD_NUMBER": lock["tag"].removeprefix("b"), "LLAMA_BUILD_COMMIT": lock["commit"][:9],
    }
    return [f"-D{name}={value}" for name, value in values.items()]


def recipe(lock, source, out, jobs, tools):
    return [[tools["cmake"], "-G", "Ninja", "-S", source, "-B", f"{out}/build", *flags(lock, tools)],
            [tools["cmake"], "--build", f"{out}/build", "--parallel", str(jobs), "--target", *TARGETS]]


def digests(binary):
    """File digests and link targets: the loader finds the libraries through their links."""
    return {path.name: f"-> {path.readlink()}" if path.is_symlink() else hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(binary.iterdir()) if path.is_symlink() or path.is_file()}


def packages(paths, environment):
    """RPM packages owning the paths; rpm names an unowned path instead, which belongs in the record too."""
    owners = subprocess.run([executable("rpm"), "-qf", *paths], env=environment, text=True, stdout=subprocess.PIPE).stdout
    return sorted(set(owners.splitlines()))


def build_packages(source, out, tools, environment):
    """Everything compiled or linked in: tools, linkers, device bitcode and the headers Ninja saw."""
    gpu = tools["gpu"]
    paths = {*tools.values(), shutil.which(run([tools["cc"], "-print-prog-name=ld"], env=environment).strip()),
             run([gpu, "--print-prog-name=ld.lld"], env=environment).strip()}
    paths |= set(map(str, Path(run([gpu, "--print-resource-dir"], env=environment).strip()).glob("lib/amdgcn/bitcode/*.bc")))
    headers = re.findall(r"^    (/.+)$", run([tools["ninja"], "-C", out / "build", "-t", "deps"], env=environment), re.M)
    paths |= {path for path in headers if not Path(path).is_relative_to(source) and not Path(path).is_relative_to(out)}
    return packages(sorted(paths), environment)


def select(environment, device):
    """The build itself opens no GPU, but the built tools do: show them the selected one alone."""
    require(re.fullmatch(r"GPU-\w+", device), "--device must be one ROCr GPU UUID; an index can move to another GPU.")
    return environment | {"ROCR_VISIBLE_DEVICES": device, "HIP_VISIBLE_DEVICES": "0"}


def host_libraries(binary, environment):
    """Host libraries the loader resolves; the build's own libraries must all come from the build."""
    built, found = {path.name for path in binary.iterdir()}, []
    for name in sorted(built):
        if (binary / name).is_symlink():
            continue
        for line in run(["ldd", binary / name], env=environment).splitlines():
            require("not found" not in line, f"{name}: unresolved library: {line.strip()}")
            found += re.findall(r"^\s*(\S+) => (/\S+)", line)
    # HIP opens its code-object library by name once it sees a GPU. ldd cannot show which file that is; the loader can.
    probe = subprocess.run([binary / "llama-server", "--list-devices"], env=environment | {"LD_DEBUG": "libs"}, check=True,
                           capture_output=True, text=True, errors="replace")
    devices = re.findall(r"^  \w+: (.+) \(\d+ MiB", probe.stdout, re.M)
    require(devices == [DEVICE], f"--device must select the {DEVICE} alone; it shows {devices}.")
    found += [(Path(path).name, path) for path in re.findall(r"calling init: (/\S+)", probe.stderr)]
    host = {}
    for name, path in found:
        path = Path(path).resolve()
        if name in built:
            require(path.parent == binary, f"{name} resolves outside the build: {path}")
        else:
            host[name] = path
    require("libamd_comgr.so.3" in host, "HIP did not load libamd_comgr.so.3.")
    return {name: {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                   "package": packages([path], environment)}
            for name, path in sorted(host.items())}


def check_contents(binary, lock, environment):
    device = {match.decode() for match in re.findall(rb"amdgcn-amd-amdhsa--(gfx\w+)", (binary / "libggml-hip.so").read_bytes())}
    require(device == {ARCHITECTURE}, f"Device code is for {sorted(device)}, not {ARCHITECTURE} alone.")
    library = (binary / "libllama.so").read_bytes()
    for model in MODELS:
        require(model.encode() in library, f"libllama lacks the {model} model.")
    version = subprocess.run([binary / "llama-server", "--version"], env=environment, check=True, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout
    require(lock["commit"][:9] in version, f"llama-server reports another revision: {version}")


def build(args):
    lock, environment = pin(), build_environment()
    selected = select(environment, args.device)
    source, out = args.source.expanduser().resolve(), args.out.expanduser().resolve()
    for path in (source, out):
        require(not path.is_relative_to(ROOT) and not ROOT.is_relative_to(path),
                f"Reference paths must be outside the Redrock checkout: {path}")
    require(not out.is_relative_to(source), "Build output must be outside the reference source.")
    require(not out.exists(), "Build output already exists; choose a new path.")
    require(args.jobs > 0, "--jobs must be positive.")
    check_source(source, lock)
    tools = {"cc": executable(args.cc), "cxx": executable(args.cxx), "gpu": executable(args.gpu_compiler),
             "cmake": executable("cmake"), "ninja": executable("ninja")}
    # ggml embeds `git rev-parse --short`, whose length otherwise depends on how much history was fetched.
    environment |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.abbrev", "GIT_CONFIG_VALUE_0": "9"}
    inputs = {"source": str(source), "out": str(out), "jobs": args.jobs, "tools": tools}
    commands = recipe(lock, **inputs)
    out.mkdir()
    for command in commands:
        subprocess.run(command, env=environment, check=True)
    check_source(source, lock)
    binary = out / "build" / "bin"
    check_contents(binary, lock, selected)
    record = {
        "source": lock, "architecture": ARCHITECTURE, "inputs": inputs, "commands": commands,
        "build_environment": environment,
        "tool_versions": {name: run([tool, "--version"], env=environment).strip() for name, tool in tools.items()},
        "build_packages": build_packages(source, out, tools, environment),
        "sha256": digests(binary), "host_libraries": host_libraries(binary, selected),
        "hardware_qualification": "unqualified",
    }
    # Written last: a directory without build.json is not a completed build.
    (out / "build.json").write_text(json.dumps(record, indent=2) + "\n")
    print(f"Reference build: {binary} (unqualified; nothing activated)")


def check_record(name, record, lock):
    """A record must be enough to repeat the build, not only to recognise its files."""
    require(record.get("source") == lock, f"{name} and the lock name different sources.")
    require(record.get("architecture") == ARCHITECTURE and record.get("hardware_qualification") == "unqualified",
            f"{name} is not an unqualified {ARCHITECTURE} build.")
    missing = [field for field in ("inputs", "commands", "build_environment", "tool_versions", "build_packages", "sha256",
                                   "host_libraries") if not record.get(field)]
    require(not missing, f"{name} lacks {', '.join(missing)}.")
    try:
        expected = recipe(lock, **record["inputs"])
    except (KeyError, TypeError):
        expected = None
    require(record["commands"] == expected, f"{name} does not hold this tool's build commands.")
    versions = record["tool_versions"]
    require(versions.keys() == record["inputs"]["tools"].keys() and all(versions.values()),
            f"{name} does not identify every build tool.")


def provenance(record):
    """What produced the files, without the job count and home directory, which do not matter."""
    return {"inputs": {key: value for key, value in record["inputs"].items() if key != "jobs"},
            "build_environment": {key: value for key, value in record["build_environment"].items() if key != "HOME"},
            "tool_versions": record["tool_versions"], "build_packages": record["build_packages"]}


def differences(recorded, current):
    return {name: {"recorded": recorded.get(name), "current": current.get(name)}
            for name in sorted(current.keys() | recorded.keys()) if current.get(name) != recorded.get(name)}


def verify(args):
    lock, environment = pin(), select(build_environment(), args.device)
    out = args.out.expanduser().resolve()
    binary = out / "build" / "bin"
    record, committed = json.loads((out / "build.json").read_text()), json.loads(RECORD.read_text())
    records = (("its own build.json", record), (RECORD.name, committed))
    for name, expected in records:
        check_record(name, expected, lock)
    actual = digests(binary)
    for name, expected in records:
        changed = differences(expected["sha256"], actual)
        require(not changed, f"Files differ from {name}: {', '.join(changed)}")
    check_contents(binary, lock, environment)
    # The host is maintained, so newer tools and libraries are reported for the run record, not refused.
    print(json.dumps({
        "commit": lock["commit"], "files_verified": len(actual),
        "build_differences": differences(provenance(committed), provenance(record)),
        "host_library_drift": differences(committed["host_libraries"], host_libraries(binary, environment)),
    }, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("build", help="compile the locked revision from an already fetched, clean source")
    command.add_argument("--source", type=Path, required=True)
    command.add_argument("--out", type=Path, required=True)
    command.add_argument("--jobs", type=int, default=4)
    command.add_argument("--cc", default="gcc")
    command.add_argument("--cxx", default="g++")
    command.add_argument("--gpu-compiler", required=True, help="ROCm clang++ (not hipcc)")
    command.set_defaults(action=build)
    command = commands.add_parser("verify", help="check a build against its own record, the committed record and the lock")
    command.add_argument("--out", type=Path, required=True)
    command.set_defaults(action=verify)
    for command in commands.choices.values():
        command.add_argument("--device", required=True, help=f"ROCr UUID of the {DEVICE}")
    args = parser.parse_args()
    try:
        args.action(args)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"llama_reference: {error}\n")


if __name__ == "__main__":
    main()
