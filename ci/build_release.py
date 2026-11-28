#!/usr/bin/env python3
"""Build complete, unqualified HIP candidates; never install, activate or publish."""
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
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-ci\.[0-9]+\.[0-9]+)?', value):
        raise ValueError('Expected X.Y.Z or X.Y.Z-ci.RUN.ATTEMPT')
    return value


def dynamic(path):
    text = run('readelf', '-dW', path)
    fields = {}
    for tag, key in [('NEEDED', 'needed'), ('SONAME', 'soname'), ('RPATH', 'rpath'), ('RUNPATH', 'runpath')]:
        values = re.findall(r'\(' + tag + r'\).*?\[(.*?)\]', text)
        fields[key] = values[0] if key == 'soname' and values else ('' if key == 'soname' else values)
    return fields


def runtime_inventory(payloads, rocr):
    # Include the HIP dlopen roots as well as every recursively declared ELF dependency.
    lookup = {}
    for line in run('ldconfig', '-p').splitlines():
        match = re.match(r'\s*(\S+) .*=> (\S+)', line)
        if match and 'x86-64' in line:
            lookup[match[1]] = Path(match[2]).resolve()
    lookup[dynamic(rocr)['soname']] = rocr
    pending = list(payloads) + [Path('/usr/lib64') / name for name in (
        'libamdhip64.so', 'libhipblas.so', 'librocblas.so', 'libamd_comgr.so')]
    objects = {}
    while pending:
        path = pending.pop().resolve(strict=True)
        if path in objects:
            continue
        info = dynamic(path)
        redrock.require(not info['rpath'] and not info['runpath'], f'Unexpected embedded search path: {path.name}')
        label = '${BUNDLE}/lib/' + path.name if path == rocr else str(path)
        if path in payloads:
            label = '${BUNDLE}/bin/' + path.name
        objects[path] = {'path': label, **identity(path), 'dynamic': info}
        names = list(info['needed'])
        interpreter = re.search(r'Requesting program interpreter: (.*?)\]', run('readelf', '-lW', path))
        if interpreter:
            pending.append(Path(interpreter[1]))
        for name in names:
            redrock.require(name in lookup, f'Unresolved runtime dependency: {name}')
            pending.append(lookup[name])
    data = sorted(p for p in Path('/usr/lib64/rocblas/library').iterdir()
                  if p.is_file() and ('gfx1201' in p.name or not re.search(r'gfx[0-9]', p.name)))
    redrock.require(any('gfx1201' in p.name for p in data), 'Missing gfx1201 rocBLAS data')
    data.append(Path('/usr/share/libdrm/amdgpu.ids'))
    return {'scope': 'Build-platform prerequisites, not bundled system libraries or GPU qualification.',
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


def assemble(args):
    source = redrock.identity()
    rocr_source = args.rocr.resolve(strict=True)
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
    compilers = {'cc': redrock.executable('gcc'), 'cxx': redrock.executable('g++'),
                 'gpu': redrock.executable('/usr/lib64/rocm/llvm/bin/clang++')}
    build = work / 'engine'
    recipe = argparse.Namespace(engine='strata-ik2', backend='hip', arch='gfx1201')
    flags = redrock.configure_args(recipe, build, compilers)
    flags = [flag for flag in flags if not flag.startswith('-DSTRATA_FRONTEND=')] + ['-DSTRATA_FRONTEND=ON']
    commands = [
        ['cmake', '-S', str(ROOT), '-B', str(build), '-G', 'Ninja', *flags],
        ['cmake', '--build', str(build), '--parallel', '2', '--target', 'strata', 'strata-ik2', 'unbiased-strata'],
        ['cmake', '-S', str(rocr_source), '-B', str(work / 'rocr'), '-G', 'Ninja',
         '-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_SKIP_RPATH=ON', '-DEXPORT_TO_USER_PACKAGE_REGISTRY=OFF',
         '-DClang_DIR=/usr/lib64/rocm/llvm/lib/cmake/clang', '-DLLVM_DIR=/usr/lib64/rocm/llvm/lib/cmake/llvm'],
        ['cmake', '--build', str(work / 'rocr'), '--parallel', '2', '--target', 'hsa-runtime64'],
    ]
    for command in commands:
        subprocess.run(command, env=environment, check=True)
    redrock.require(redrock.identity() == source, 'Source changed during build')
    redrock.clean(rocr_source)
    libraries = list((work / 'rocr').rglob('libhsa-runtime64.so.1.*'))
    libraries = [p for p in libraries if p.is_file() and not p.is_symlink()]
    redrock.require(len(libraries) == 1, 'Expected one built ROCr library')
    rocr = libraries[0].resolve()
    bundle = work / f'redrock-{args.version}-linux-x86_64-gfx1201'
    (bundle / 'bin').mkdir(parents=True)
    (bundle / 'lib').mkdir()
    payloads = [(build / 'bin' / name).resolve() for name in ('strata', 'strata-ik2', 'unbiased-strata')]
    for path in payloads:
        shutil.copy2(path, bundle / 'bin' / path.name)
    shutil.copy2(rocr, bundle / 'lib' / rocr.name)
    (bundle / 'lib' / dynamic(rocr)['soname']).symlink_to(rocr.name)
    metadata = bundle / 'share/redrock'
    metadata.mkdir(parents=True)
    redrock.licenses(metadata / 'licenses')
    shutil.copytree(ROOT / 'releases/licenses', metadata / 'licenses/ROCr')
    for name in ('README.md', 'RELEASING.md', 'docs/KERNEL_POLICY.md', 'docs/INKLING_MINI_HIP.md'):
        target = metadata / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    output = work / 'dist'
    output.mkdir()
    runtime = runtime_inventory(payloads, rocr)
    manifest = {
        'schema': 'redrock-build-candidate/1', 'version': args.version,
        'status': 'unqualified', 'source_commit': source['redrock_commit'],
        'dependencies': source['sources'], 'architecture': 'gfx1201',
        'hardware_qualification': 'Not run by CI. Historical records do not qualify these new bytes.',
        'artifacts': [{'path': str(p.relative_to(bundle)), **identity(p)}
                      for p in sorted(bundle.rglob('*')) if p.is_file() and p.parent.name in ('bin', 'lib')],
        'commands': [[str(a).replace(str(ROOT), '${SOURCE}').replace(str(rocr_source), '${ROCR_SOURCE}')
                      .replace(str(work), '${WORK}') for a in command] for command in commands],
        'compiler_versions': {name: run(path, '--version').splitlines()[0] for name, path in compilers.items()},
        'packages': run('rpm', '-qa', '--qf', '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n').splitlines(),
    }
    for name, value in [(args.version + '.json', manifest), (args.version + '-runtime.json', runtime)]:
        write_json(output / name, value)
        shutil.copy2(output / name, metadata / name)
    epoch = int(run('git', 'show', '-s', '--format=%ct', 'HEAD'))
    archive(output / (bundle.name + '.tar.gz'), epoch, directory=bundle)
    prefix = f'redrock-{args.version}-source'
    archive(output / (prefix + '.tar.gz'), epoch, repositories=[
        (ROOT, prefix), (ROOT / redrock.DEPENDENCY, prefix + '/third_party/llama.cpp'),
        (rocr_source, prefix + '/dependencies/ROCR-Runtime')])
    shutil.copy2(ROOT / lock['patch'], output / Path(lock['patch']).name)
    (output / 'SHA256SUMS').write_text(''.join(f'{digest(p)}  {p.name}\n' for p in sorted(output.iterdir())))
    redrock.require(redrock.identity() == source, 'Source changed during packaging')
    redrock.clean(rocr_source)
    redrock.require(run('git', 'rev-parse', 'HEAD^{tree}', cwd=rocr_source) == lock['tree'],
                    'ROCr source changed during packaging')
    (work / 'INCOMPLETE').unlink()
    print(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', type=version, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--rocr', type=Path, required=True, help='Clean checkout of the repaired locked tree')
    assemble(parser.parse_args())


if __name__ == '__main__':
    main()
