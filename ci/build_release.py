#!/usr/bin/env python3
"""Build complete, unqualified HIP and CUDA candidates; never install, activate or publish."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import redrock
sys.path.insert(0, str(ROOT / 'ci'))
from release_targets import ENGINES, platform, prefix


def run(*args, cwd=ROOT):
    return subprocess.check_output([str(a) for a in args], cwd=cwd, text=True).strip()


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def identity(path):
    return {'bytes': path.stat().st_size, 'sha256': digest(path)}


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def version(value):
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', value):
        raise ValueError('Expected X.Y.Z')
    return value


def dynamic(path):
    text = run('readelf', '-dW', path)
    fields = {}
    for tag, key in [('NEEDED', 'needed'), ('SONAME', 'soname'), ('RPATH', 'rpath'), ('RUNPATH', 'runpath')]:
        values = re.findall(r'\(' + tag + r'\).*?\[(.*?)\]', text)
        fields[key] = values[0] if key == 'soname' and values else ('' if key == 'soname' else values)
    return fields


def runtime_inventory(payloads, rocr, arch, cuda):
    # Include the HIP dlopen roots as well as every recursively declared ELF dependency.
    lookup = {}
    for line in run('ldconfig', '-p').splitlines():
        match = re.match(r'\s*(\S+) .*=> (\S+)', line)
        if match and 'x86-64' in line:
            lookup[match[1]] = Path(match[2]).resolve()
    pending = list(payloads)
    if cuda:
        # The link stub is not a runtime library. libcuda.so.1 must come from the operator's driver.
        lookup.update({p.name: p.resolve() for p in (cuda / 'lib').glob('*.so*') if p.is_file()})
    else:
        lookup[dynamic(rocr)['soname']] = rocr
        pending.extend(Path('/usr/lib64') / name for name in (
            'libamdhip64.so', 'libhipblas.so', 'librocblas.so', 'libamd_comgr.so'))
    objects = {}
    while pending:
        path = pending.pop().resolve(strict=True)
        if path in objects:
            continue
        info = dynamic(path)
        search = info['rpath'] + info['runpath']
        redrock.require(not search or (cuda and path.is_relative_to(cuda) and search == ['$ORIGIN']),
                        f'Unexpected embedded search path: {path.name}')
        label = '${BUNDLE}/lib/' + path.name if path == rocr else str(path)
        if cuda and path.is_relative_to(cuda):
            label = '${CUDA_PATH}/' + str(path.relative_to(cuda))
        if path in payloads:
            label = '${BUNDLE}/bin/' + path.name
        objects[path] = {'path': label, **identity(path), 'dynamic': info}
        names = list(info['needed'])
        interpreter = re.search(r'Requesting program interpreter: (.*?)\]', run('readelf', '-lW', path))
        if interpreter:
            pending.append(Path(interpreter[1]))
        for name in names:
            if cuda and name == 'libcuda.so.1':
                continue
            redrock.require(name in lookup, f'Unresolved runtime dependency: {name}')
            pending.append(lookup[name])
    data = []
    if not cuda:
        data = sorted(p for p in Path('/usr/lib64/rocblas/library').iterdir()
                      if p.is_file() and (arch in p.name or not re.search(r'gfx[0-9]', p.name)))
        redrock.require(any(arch in p.name for p in data), f'Missing {arch} rocBLAS data')
        data.append(Path('/usr/share/libdrm/amdgpu.ids'))
    return {'scope': 'Build-platform prerequisites, not bundled system libraries or GPU qualification.',
            'external_driver': 'NVIDIA driver providing libcuda.so.1' if cuda else 'amdgpu',
            'objects': sorted(objects.values(), key=lambda item: item['path']),
            'data': [{'path': str(p), **identity(p)} for p in data]}


def archive(destination, epoch, *, directory=None, repositories=()):
    # Normalize archive headers, including gzip's timestamp, without modifying payload bytes.
    with destination.open('xb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode='w') as out:
            def add(info, stream=None):
                info.uid = info.gid = 0
                info.uname = info.gname = ''
                info.mtime = epoch
                info.pax_headers = {}
                out.addfile(info, stream)
            if directory:
                for path in [directory, *sorted(directory.rglob('*'))]:
                    info = out.gettarinfo(str(path), arcname=str(path.relative_to(directory.parent)))
                    with path.open('rb') if path.is_file() and not path.is_symlink() else open(os.devnull, 'rb') as stream:
                        add(info, stream if info.isfile() else None)
            for repo, prefix in repositories:
                # git archive excludes untracked build files, credentials and .git metadata.
                temporary = destination.parent / (destination.name + '.source.tar')
                subprocess.run(['git', '-C', str(repo), 'archive', '--format=tar',
                                '--prefix=' + prefix + '/', '--output=' + str(temporary), 'HEAD'], check=True)
                try:
                    with tarfile.open(temporary) as source:
                        for info in source:
                            add(info, source.extractfile(info) if info.isfile() else None)
                finally:
                    temporary.unlink()


def engine_plan(target, work, compilers, qwen4):
    backend, arch = platform(target)
    projects = {}
    for engine in ENGINES[target]:
        args = argparse.Namespace(engine=engine, backend=backend, arch=arch)
        recipe = redrock.RECIPES[engine](args)
        # The imported Qwen4 project also calls its target strata-poly. Never share a build tree with it.
        projects.setdefault(recipe.source, []).append((args, recipe))
    for source, entries in projects.items():
        root = source == ROOT
        build = work / ('engine' if root else entries[0][0].engine)
        flags = redrock.configure_args(entries[0][0], build, compilers)
        targets = list(dict.fromkeys(t for _, recipe in entries for t in recipe.targets))
        outputs = list(dict.fromkeys(o for _, recipe in entries for o in recipe.outputs))
        if root:
            # Enable all selected optional targets in one configure, sharing the costly kernel compilation.
            options = {'STRATA_FRONTEND': 'ON'}
            if qwen4:
                options['STRATA_GGML_DIR'] = str(qwen4)
            for _, recipe in entries:
                options.update(recipe.defines)
            flags = [f for f in flags if f[2:].split('=')[0] not in options]
            flags.extend(f'-D{k}={v}' for k, v in options.items())
            targets.append('unbiased-strata')
            outputs.append('unbiased-strata')
        if backend == 'cuda':
            toolkit = Path(compilers['gpu']).parent.parent
            flags.append(f'-DCUDA_cuda_driver_LIBRARY={toolkit}/lib/stubs/libcuda.so')
        yield (build, [recipe for _, recipe in entries], outputs, [
            ['cmake', '-S', str(source), '-B', str(build), '-G', 'Ninja', *flags],
            ['cmake', '--build', str(build), '--parallel', '2', '--target', *targets],
        ])


def assemble(args):
    source = redrock.identity()
    target = args.target
    backend, arch = platform(target)
    redrock.require(bool(args.rocr) == (backend == 'hip'), 'Supply --rocr for HIP only')
    redrock.require(bool(args.qwen4) == ('strata-poly-qwen4' in ENGINES[target]),
                    'Supply --qwen4 only and always for targets with the Qwen4 engine')
    qwen4 = args.qwen4.resolve(strict=True) / 'llama.cpp' if args.qwen4 else None
    if qwen4:
        patch = source['sources'][redrock.PATCHED_SOURCE]
        redrock.require(redrock.tree_digest(qwen4) == patch['tree_sha256'], 'Unexpected Qwen4 adapter source')
    rocr_source = args.rocr.resolve(strict=True) if args.rocr else None
    if rocr_source:
        lock = source['sources']['rocr_r9700']
        redrock.clean(rocr_source)
        redrock.require(run('git', 'rev-parse', 'HEAD^{tree}', cwd=rocr_source) == lock['tree'],
                        'ROCr source does not match the reviewed repaired tree')
    work = args.work.resolve()
    redrock.require(not work.exists() and not work.is_relative_to(ROOT) and not ROOT.is_relative_to(work),
                    'Work directory must be new and outside the checkout')
    work.mkdir(parents=True)
    (work / 'INCOMPLETE').touch()
    environment = redrock.build_environment()
    if qwen4:
        # The exported tree has no .git; llama.cpp must not embed an enclosing repository's identity.
        environment['GIT_CEILING_DIRECTORIES'] = str(qwen4.parent)
    compilers = {'cc': redrock.executable('gcc'), 'cxx': redrock.executable('g++'),
                 'gpu': redrock.executable('nvcc' if backend == 'cuda' else '/usr/lib64/rocm/llvm/bin/clang++')}
    bundle = work / f'redrock-{args.version}-linux-x86_64-{target}'
    (bundle / 'bin').mkdir(parents=True)
    metadata = bundle / 'share/redrock'
    metadata.mkdir(parents=True)
    commands, payloads, imports = [], [], {}
    for build, recipes, outputs, steps in engine_plan(target, work, compilers, qwen4):
        for command in steps:
            subprocess.run(command, env=environment, check=True)
        commands.extend(steps)
        for name in outputs:
            path = build / 'bin' / name
            shutil.copy2(path, bundle / 'bin' / name)
            payloads.append(path)
        for recipe in recipes:
            redrock.copy_documents(recipe, metadata)
            if recipe.imported:
                imports[recipe.imported] = redrock.imported_source_record(recipe, build, source['sources'])
    if qwen4:
        redrock.require(redrock.tree_digest(qwen4) == patch['tree_sha256'], 'Qwen4 source changed during build')
        imports[redrock.PATCHED_SOURCE] = patch
        # This pinned fixture is vocabulary-only. Exercise the real qwen4 pre-tokenizer, not its qwen35 fallback.
        vocab = (ROOT / redrock.DEPENDENCY / 'models/ggml-vocab-qwen35.gguf').read_bytes()
        key = b'tokenizer.ggml.pre' + (8).to_bytes(4, 'little')
        old = key + (6).to_bytes(8, 'little') + b'qwen35'
        redrock.require(vocab.count(old) == 1, 'Expected one qwen35 pre-tokenizer field')
        model = work / 'qwen4-vocab.gguf'
        model.write_bytes(vocab.replace(old, key + (5).to_bytes(8, 'little') + b'qwen4'))
        subprocess.run([sys.executable, '-B', ROOT / 'frontend/tests/qwen4_chat.py', bundle / 'bin/unbiased-strata',
                        model, ROOT / 'frontend/tests/data/qwen4-chat-template.jinja'], check=True, timeout=90)
    rocr = None
    if rocr_source:
        steps = [
            ['cmake', '-S', str(rocr_source), '-B', str(work / 'rocr'), '-G', 'Ninja',
             '-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_SKIP_RPATH=ON', '-DEXPORT_TO_USER_PACKAGE_REGISTRY=OFF',
             '-DClang_DIR=/usr/lib64/rocm/llvm/lib/cmake/clang', '-DLLVM_DIR=/usr/lib64/rocm/llvm/lib/cmake/llvm'],
            ['cmake', '--build', str(work / 'rocr'), '--parallel', '2', '--target', 'hsa-runtime64'],
        ]
        for command in steps:
            subprocess.run(command, env=environment, check=True)
        commands.extend(steps)
        libraries = [p for p in (work / 'rocr').rglob('libhsa-runtime64.so.1.*') if p.is_file() and not p.is_symlink()]
        redrock.require(len(libraries) == 1, 'Expected one built ROCr library')
        rocr = libraries[0].resolve()
        (bundle / 'lib').mkdir()
        shutil.copy2(rocr, bundle / 'lib' / rocr.name)
        (bundle / 'lib' / dynamic(rocr)['soname']).symlink_to(rocr.name)
        shutil.copytree(ROOT / 'releases/licenses', metadata / 'licenses/ROCr')
    redrock.require(redrock.identity() == source, 'Source changed during build')
    redrock.licenses(metadata / 'licenses')
    for name in ('RELEASING.md', 'docs/KERNEL_POLICY.md', 'docs/strata-poly-models.md'):
        path = metadata / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, path)
    output = work / 'dist'
    output.mkdir()
    cuda = Path(compilers['gpu']).parent.parent if backend == 'cuda' else None
    runtime = runtime_inventory(payloads, rocr, arch, cuda)
    runtime.update(backend=backend, architecture=arch, source_commit=source['redrock_commit'], version=args.version)
    stem = prefix(args.version, target)
    paths = [(ROOT, '${SOURCE}'), (work, '${WORK}'), (rocr_source or cuda, '${ROCR_SOURCE}' if rocr else '${CUDA_PATH}')]
    if qwen4:
        paths.append((qwen4, '${QWEN4_SOURCE}/llama.cpp'))

    def normalize(arg):
        for path, label in paths:
            arg = arg.replace(str(path), label)
        return arg
    manifest = {
        'schema': 'redrock-build-candidate/1', 'version': args.version,
        'status': 'unqualified', 'source_commit': source['redrock_commit'],
        'dependencies': source['sources'], 'architecture': arch, 'backend': backend,
        'engines': ENGINES[target], 'imports': imports,
        'hardware_qualification': 'Not run by CI. Historical records do not qualify these new bytes.',
        'artifacts': [{'path': str(p.relative_to(bundle)), **identity(p)}
                      for p in sorted(bundle.rglob('*')) if p.is_file() and p.parent.name in ('bin', 'lib')],
        'commands': [[normalize(a) for a in command] for command in commands],
        'compiler_versions': {name: run(path, '--version') for name, path in compilers.items()},
        'packages': run('rpm', '-qa', '--qf', '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n').splitlines(),
    }
    for name, value in [(stem + '.json', manifest), (stem + '-runtime.json', runtime)]:
        write_json(output / name, value)
        shutil.copy2(output / name, metadata / name)
    epoch = int(run('git', 'show', '-s', '--format=%ct', 'HEAD'))
    archive(output / (bundle.name + '.tar.gz'), epoch, directory=bundle)
    if target == 'gfx1201':
        root = f'redrock-{args.version}-source'
        archive(output / (root + '.tar.gz'), epoch, repositories=[
            (ROOT, root), (ROOT / redrock.DEPENDENCY, root + '/third_party/llama.cpp'),
            (rocr_source, root + '/dependencies/ROCR-Runtime')])
        shutil.copy2(ROOT / lock['patch'], output / Path(lock['patch']).name)
    (output / 'SHA256SUMS').write_text(''.join(f'{digest(p)}  {p.name}\n' for p in sorted(output.iterdir())))
    redrock.require(redrock.identity() == source, 'Source changed during packaging')
    if rocr_source:
        redrock.clean(rocr_source)
        redrock.require(run('git', 'rev-parse', 'HEAD^{tree}', cwd=rocr_source) == lock['tree'],
                        'ROCr source changed during packaging')
    (work / 'INCOMPLETE').unlink()
    print(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', type=version, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--target', choices=ENGINES, default='gfx1201')
    parser.add_argument('--qwen4', type=Path, help='Directory prepared by tools/redrock.py qwen4-source')
    parser.add_argument('--rocr', type=Path, help='Clean checkout of the repaired locked tree')
    assemble(parser.parse_args())


if __name__ == '__main__':
    main()
