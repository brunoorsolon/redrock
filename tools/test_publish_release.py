import copy
import hashlib
import io
import tarfile
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('publish_release', Path(__file__).resolve().parents[1] / 'ci/publish_release.py')
publisher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publisher)


class PublishTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.commit = 'a' * 40
        self.names = ['1.1.0.json', '1.1.0-runtime.json', 'rocr-filtered-gpu-memory-policy.patch',
                      'redrock-1.1.0-source.tar.gz', 'redrock-1.1.0-linux-x86_64-gfx1201.tar.gz']
        for name in self.names:
            (self.directory / name).write_text(name)
        (self.directory / self.names[0]).write_text(json.dumps({
            'schema': 'redrock-build-candidate/1', 'status': 'unqualified',
            'source_commit': self.commit, 'version': '1.1.0'}))
        self.checksums()
        self.release = {'id': 123, 'tag_name': 'v1.1.0', 'draft': False, 'assets': [], 'body': 'Human notes'}
        self.requests = []
        self.uploads = []
        self.api = patch.object(publisher, 'api', side_effect=self.read_api)
        self.api.start()
        self.addCleanup(self.api.stop)
        self.run = patch.object(publisher.subprocess, 'run', side_effect=self.upload)
        self.run.start()
        self.addCleanup(self.run.stop)

    def checksums(self):
        (self.directory / 'SHA256SUMS').write_text(''.join(
            f'{publisher.digest(self.directory / name)}  {name}\n' for name in self.names))

    def read_api(self, repository, endpoint):
        self.assertEqual(repository, 'owner/repo')
        self.requests.append(endpoint)
        return copy.deepcopy(self.release) if endpoint == 'releases/tags/v1.1.0' else {'sha': self.commit}

    def upload(self, args, check):
        self.assertEqual(args[:4], ['gh', 'release', 'upload', 'v1.1.0'])
        self.assertEqual(args[5:], ['--repo', 'owner/repo'])
        self.assertTrue(check)
        path = Path(args[4])
        self.uploads.append(path.name)
        self.release['assets'].append({'name': path.name, 'size': path.stat().st_size,
                                      'digest': 'sha256:' + publisher.digest(path)})

    def publish(self):
        publisher.publish('owner/repo', 'v1.1.0', 'a' * 40, self.directory)

    def multi_target(self, omit=None, extra_cuda=None):
        root = self.directory / 'artifacts'
        for target, engines in publisher.ENGINES.items():
            folder = root / ('release-' + target)
            folder.mkdir(parents=True)
            backend, arch = publisher.platform(target)
            info = {'version': '1.2.0', 'source_commit': self.commit, 'backend': backend, 'architecture': arch}
            stem = '1.2.0' if target == 'gfx1201' else '1.2.0-' + target
            paths = ['bin/' + name for name in (*engines, 'unbiased-strata')]
            link = 'lib/libhsa-runtime64.so.1'
            paths.extend(['bin/libstrata_kq.so'] if target == 'sm86' else [link, link + '.18.0'])
            if extra_cuda and target == 'sm86':
                paths.append(extra_cuda)
            data = {name: b'payload' for name in paths}
            inventory = [{'path': name, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}
                         for name, raw in data.items()]
            (folder / (stem + '.json')).write_text(json.dumps(dict(info, schema='redrock-build-candidate/1',
                status='unqualified', engines=engines, artifacts=inventory)))
            (folder / (stem + '-runtime.json')).write_text(json.dumps(info))
            data.update({'share/redrock/' + f.name: f.read_bytes() for f in folder.glob('*.json')})
            base = f'redrock-1.2.0-linux-x86_64-{target}'
            with tarfile.open(folder / (base + '.tar.gz'), 'w:gz') as tar:
                for name, raw in data.items():
                    if name == omit:
                        continue
                    member = tarfile.TarInfo(base + '/' + name)
                    if name == link:
                        member.type = tarfile.SYMTYPE
                        member.linkname = 'libhsa-runtime64.so.1.18.0'
                        tar.addfile(member)
                    else:
                        member.size = len(raw)
                        member.mode = 0o755
                        tar.addfile(member, io.BytesIO(raw))
            if target == 'gfx1201':
                (folder / 'redrock-1.2.0-source.tar.gz').touch()
                (folder / 'rocr-filtered-gpu-memory-policy.patch').touch()
            self.part_checksums(folder)
        return root

    def part_checksums(self, folder):
        (folder / 'SHA256SUMS').write_text(''.join(f'{publisher.digest(p)}  {p.name}\n'
                                                for p in folder.iterdir() if p.name != 'SHA256SUMS'))

    def test_complete_matrix_has_one_reproducible_checksum_list(self):
        root = self.multi_target()
        files, digests = publisher.release_assets(root, '1.2.0', self.commit)
        self.assertEqual(len(files), 12)
        self.assertEqual({name: publisher.digest(p) for name, p in files.items()}, digests)
        self.assertEqual((root / 'SHA256SUMS').read_text().splitlines(),
                         [f'{digests[name]}  {name}' for name in sorted(files.keys() - {'SHA256SUMS'})])
        self.assertEqual(publisher.release_assets(root, '1.2.0', self.commit), (files, digests))

    def test_manifest_listed_driver_refuses_before_network(self):
        root = self.multi_target(extra_cuda='lib/libcuda.so.1')
        with self.assertRaisesRegex(ValueError, 'Unexpected CUDA runtime library'):
            publisher.publish('owner/repo', 'v1.2.0', self.commit, root)
        self.assertEqual(self.requests, [])

    def test_missing_sidecar_with_valid_outer_checksums_refuses_before_network(self):
        root = self.multi_target(omit='bin/libstrata_kq.so')
        with self.assertRaisesRegex(ValueError, 'Missing archive payloads'):
            publisher.publish('owner/repo', 'v1.2.0', self.commit, root)
        self.assertEqual(self.requests, [])

    def test_wrong_runtime_inventory_or_missing_target_refuses_before_network(self):
        root = self.multi_target()
        cuda = root / 'release-sm86'
        for suffix, key, value in [('-runtime.json', 'architecture', 'gfx1201'), ('.json', 'artifacts', [])]:
            path = cuda / ('1.2.0-sm86' + suffix)
            original = path.read_text()
            path.write_text(json.dumps(json.loads(original) | {key: value}))
            self.part_checksums(cuda)
            with self.assertRaises(ValueError):
                publisher.publish('owner/repo', 'v1.2.0', self.commit, root)
            path.write_text(original)
        cuda.rename(self.directory / 'missing')
        with self.assertRaises(ValueError):
            publisher.publish('owner/repo', 'v1.2.0', self.commit, root)
        self.assertEqual(self.requests, [])

    def test_uploads_to_existing_release_with_checksums_last_and_preserves_notes(self):
        self.publish()
        self.assertEqual(set(self.uploads), set(self.names) | {'SHA256SUMS'})
        self.assertEqual(self.uploads[-1], 'SHA256SUMS')
        self.assertEqual(self.release['body'], 'Human notes')
        self.uploads.clear()
        self.publish()
        self.assertEqual(self.uploads, [])

    def test_partial_prior_upload_resumes_only_missing_identical_assets(self):
        self.upload(['gh', 'release', 'upload', 'v1.1.0', str(self.directory / self.names[0]), '--repo', 'owner/repo'], True)
        self.uploads.clear()
        self.publish()
        self.assertNotIn(self.names[0], self.uploads)
        self.assertEqual(len(self.uploads), 5)

    def test_different_or_unverifiable_existing_asset_refuses_before_any_write(self):
        for digest in ('sha256:' + '0' * 64, None):
            with self.subTest(digest=digest):
                self.release['assets'] = [{'name': self.names[-1], 'size': 10, 'digest': digest}]
                with self.assertRaisesRegex(ValueError, 'Existing asset differs'):
                    self.publish()
                self.assertEqual(self.uploads, [])

    def test_changed_payload_and_wrong_source_refuse_before_network_access(self):
        path = self.directory / self.names[0]
        original = path.read_text()
        path.write_text(original + ' ')
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.publish()
        self.checksums()
        manifest = json.loads(original)
        manifest['source_commit'] = 'b' * 40
        path.write_text(json.dumps(manifest))
        self.checksums()
        with self.assertRaisesRegex(ValueError, 'does not bind'):
            self.publish()
        self.assertEqual(self.requests, [])
        self.assertEqual(self.uploads, [])

    def test_tag_movement_or_draft_refuses_before_upload(self):
        self.commit = 'b' * 40
        with self.assertRaisesRegex(ValueError, 'Tag moved'):
            self.publish()
        self.commit = 'a' * 40
        self.release['draft'] = True
        with self.assertRaisesRegex(ValueError, 'published release'):
            self.publish()
        self.assertEqual(self.uploads, [])

    def test_extra_file_or_symlink_is_not_uploaded(self):
        extra = self.directory / 'unexpected'
        extra.write_text('not an artifact')
        with self.assertRaisesRegex(ValueError, 'asset set'):
            self.publish()
        extra.unlink()
        path = self.directory / self.names[1]
        path.unlink()
        path.symlink_to(self.names[0])
        with self.assertRaisesRegex(ValueError, 'asset set'):
            self.publish()
        self.assertEqual(self.uploads, [])


if __name__ == '__main__':
    unittest.main()
