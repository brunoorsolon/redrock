#!/usr/bin/env python3
"""Attach verified missing assets to an existing release; never replace anything."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


def api(repository, endpoint):
    return json.loads(subprocess.check_output(['gh', 'api', f'repos/{repository}/{endpoint}'], text=True))


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def publish(repository, tag, commit, directory):
    if not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag) or not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('Expected a version tag and full source commit')
    version = tag[1:]
    expected = {f'{version}.json', f'{version}-runtime.json', 'rocr-filtered-gpu-memory-policy.patch',
                f'redrock-{version}-source.tar.gz', f'redrock-{version}-linux-x86_64-gfx1201.tar.gz'}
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
    manifest = json.loads(files[f'{version}.json'].read_text())
    if (manifest.get('schema') != 'redrock-build-candidate/1' or manifest.get('status') != 'unqualified'
            or manifest.get('source_commit') != commit or manifest.get('version') != version):
        raise ValueError('Build manifest does not bind the requested source/version as an unqualified candidate')
    recorded['SHA256SUMS'] = digest(files['SHA256SUMS'])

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
    for name in sorted(expected) + ['SHA256SUMS']:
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
