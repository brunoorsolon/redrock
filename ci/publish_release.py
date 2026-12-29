#!/usr/bin/env python3
"""Attach verified missing assets to an existing release; never replace anything."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_targets import ENGINES, platform, prefix


def api(repository, endpoint):
    return json.loads(subprocess.check_output(['gh', 'api', f'repos/{repository}/{endpoint}'], text=True))


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify_bundle(archive, manifest, records):
    # Inspect as a stream: never extract or run code from an artifact in the write-enabled job.
    root = archive.name.removesuffix('.tar.gz')
    wanted = {a['path']: (a['bytes'], a['sha256']) for a in manifest['artifacts']}
    if len(wanted) != len(manifest['artifacts']):
        raise ValueError('Duplicate payload in manifest')
    link = 'lib/libhsa-runtime64.so.1'
    libraries = {p for p in wanted if not p.startswith('bin/')}
    if manifest['backend'] == 'hip':
        libraries.discard(link)
        if len(libraries) != 1:
            raise ValueError('Expected only the versioned ROCr library and loader link')
        library = libraries.pop()
        if not re.fullmatch(r'lib/libhsa-runtime64[.]so[.]1(?:[.][0-9]+)+', library) or wanted[link] != wanted[library]:
            raise ValueError('Invalid ROCr loader inventory')
        loader = Path(library).name
    elif libraries:
        raise ValueError('Unexpected CUDA runtime library')
    for path in records:
        wanted['share/redrock/' + path.name] = (path.stat().st_size, digest(path))
    seen = set()
    with tarfile.open(archive, 'r|gz') as bundle:
        for member in bundle:
            parts = member.name.split('/')
            if parts[0] != root or any(p in ('', '.', '..') for p in parts) or member.name in seen:
                raise ValueError(f'Unexpected archive path: {member.name}')
            seen.add(member.name)
            if member.isdir():
                continue
            name = '/'.join(parts[1:])
            if name == link:
                if manifest['backend'] != 'hip' or not member.issym() or member.linkname != loader:
                    raise ValueError('Invalid ROCr loader link')
                wanted.pop(name)
                continue
            if not member.isfile():
                raise ValueError(f'Unexpected archive link or special file: {name}')
            if name not in wanted:
                if not name.startswith('share/redrock/'):
                    raise ValueError(f'Unlisted payload: {name}')
                continue
            if name.startswith('bin/') and not name.endswith('.so') and not member.mode & 0o111:
                raise ValueError(f'Not executable: {name}')
            with bundle.extractfile(member) as stream:
                actual = (member.size, hashlib.file_digest(stream, 'sha256').hexdigest())
            if actual != wanted.pop(name):
                raise ValueError(f'Payload differs from manifest: {name}')
    if wanted:
        raise ValueError(f'Missing archive payloads: {sorted(wanted)}')


def verify_part(directory, version, commit, target):
    stem = prefix(version, target)
    expected = {f'{stem}.json', f'{stem}-runtime.json', f'redrock-{version}-linux-x86_64-{target}.tar.gz'}
    if target == 'gfx1201':
        expected.update({'rocr-filtered-gpu-memory-policy.patch', f'redrock-{version}-source.tar.gz'})
    files = {p.name: p for p in directory.iterdir()}
    if set(files) != expected | {'SHA256SUMS'} or any(p.is_symlink() or not p.is_file() for p in files.values()):
        raise ValueError('Unexpected or incomplete release asset set')
    recorded = {}
    for line in files['SHA256SUMS'].read_text().splitlines():
        match = re.fullmatch(r'([0-9a-f]{64})  ([A-Za-z0-9_.-]+)', line)
        if not match or match[2] in recorded:
            raise ValueError('Invalid or duplicate checksum entry')
        recorded[match[2]] = match[1]
    if set(recorded) != expected or any(digest(files[name]) != sha for name, sha in recorded.items()):
        raise ValueError('Release asset checksum mismatch')
    manifest = json.loads(files[f'{stem}.json'].read_text())
    if (manifest.get('schema') != 'redrock-build-candidate/1' or manifest.get('status') != 'unqualified'
            or manifest.get('source_commit') != commit or manifest.get('version') != version):
        raise ValueError('Build manifest does not bind the requested source/version as an unqualified candidate')
    if version != '1.1.0':
        backend, arch = platform(target)
        binaries = set(ENGINES[target]) | {'unbiased-strata'}
        if backend == 'cuda':
            binaries.add('libstrata_kq.so')
        paths = {a['path'] for a in manifest['artifacts']}
        if (manifest.get('backend') != backend or manifest.get('architecture') != arch
                or manifest.get('engines') != list(ENGINES[target])
                or {p for p in paths if p.startswith('bin/')} != {'bin/' + b for b in binaries}
                or ('lib/libhsa-runtime64.so.1' in paths) != (backend == 'hip')):
            raise ValueError(f'Unexpected target or payload inventory: {target}')
        runtime = json.loads(files[f'{stem}-runtime.json'].read_text())
        if any(runtime.get(k) != manifest[k] for k in ('backend', 'architecture', 'source_commit', 'version')):
            raise ValueError(f'Runtime manifest mismatch: {target}')
        verify_bundle(files[f'redrock-{version}-linux-x86_64-{target}.tar.gz'], manifest,
                      [files[f'{stem}.json'], files[f'{stem}-runtime.json']])
    return {name: files[name] for name in expected}, recorded


def release_assets(directory, version, commit):
    if version == '1.1.0':  # Historical recovery preserves the original six assets and checksum order.
        files, recorded = verify_part(directory, version, commit, 'gfx1201')
    else:
        sums = directory / 'SHA256SUMS'
        parts = {p.name: p for p in directory.iterdir() if p != sums}
        if (set(parts) != {'release-' + t for t in ENGINES}
                or any(p.is_symlink() or not p.is_dir() for p in parts.values())):
            raise ValueError('Expected one release artifact directory per target')
        files, recorded = {}, {}
        for target in ENGINES:
            paths, hashes = verify_part(parts['release-' + target], version, commit, target)
            files.update(paths)
            recorded.update(hashes)
        combined = ''.join(f'{recorded[name]}  {name}\n' for name in sorted(recorded))
        if sums.is_symlink() or (sums.exists() and (not sums.is_file() or sums.read_text() != combined)):
            raise ValueError('Unexpected aggregate checksum file')
        if not sums.exists():
            with sums.open('x') as out:
                out.write(combined)
    files['SHA256SUMS'] = directory / 'SHA256SUMS'
    recorded['SHA256SUMS'] = digest(files['SHA256SUMS'])
    return files, recorded


def publish(repository, tag, commit, directory):
    if not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag) or not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('Expected a version tag and full source commit')
    files, recorded = release_assets(directory, tag[1:], commit)

    def release():
        value = api(repository, f'releases/tags/{tag}')
        if value['tag_name'] != tag or value['draft']:
            raise ValueError('Expected the existing published release')
        if api(repository, f'commits/{tag}')['sha'] != commit:
            raise ValueError('Tag moved since the build; refusing publication')
        return value

    before = release()
    existing = {item['name']: item for item in before['assets']}
    # Check all collisions before the first write, including partially completed prior uploads.
    for name in files.keys() & existing.keys():
        if (existing[name].get('digest') != 'sha256:' + recorded[name]
                or existing[name]['size'] != files[name].stat().st_size):
            raise ValueError(f'Existing asset differs or has no verifiable digest: {name}; use a new version')
    for name in sorted(files.keys() - {'SHA256SUMS'}) + ['SHA256SUMS']:
        if name not in existing:
            subprocess.run(['gh', 'release', 'upload', tag, str(files[name]), '--repo', repository], check=True)
    after = release()
    if after['id'] != before['id']:
        raise ValueError('Release changed during upload')
    uploaded = {item['name']: item for item in after['assets']}
    if any(name not in uploaded or uploaded[name].get('digest') != 'sha256:' + sha
           or uploaded[name]['size'] != files[name].stat().st_size for name, sha in recorded.items()):
        raise ValueError('Uploaded assets do not match the verified build')
    print(f'Verified {len(files)} assets on {tag}; existing assets and release notes preserved.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--tag', required=True)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--directory', type=Path, required=True)
    args = parser.parse_args()
    publish(args.repo, args.tag, args.commit, args.directory)
