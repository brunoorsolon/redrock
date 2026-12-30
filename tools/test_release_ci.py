import importlib.util
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('build_release', Path(__file__).resolve().parents[1] / 'ci/build_release.py')
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


class ReleaseTest(unittest.TestCase):
    def test_versions_cannot_be_paths_or_shell_inputs(self):
        for value in ('1.1.0', '2.0.0'):
            self.assertEqual(release.version(value), value)
        for value in ('../1.1.0', 'v1.1.0', '1.1.0\n', '1.1.0;true', 'latest', ''):
            with self.subTest(value=value), self.assertRaises(ValueError):
                release.version(value)

    def test_all_supported_engines_use_separate_projects_and_the_matching_adapter(self):
        common = {'strata', 'strata-poly', 'strata-dsv41', 'strata-dsv41-1214', 'unbiased-strata'}
        dual = {'maya-nemochonk', 'strata-hy41-gguf', 'strata-poly-qwen4'}
        for target, extras in [('gfx1201', dual | {'strata-ik2', 'strata-hy4'}),
                               ('gfx1101', set()), ('sm86', dual | {'libstrata_kq.so'})]:
            with self.subTest(target=target):
                qwen4 = Path('/prepared/llama.cpp') if 'strata-poly-qwen4' in extras else None
                compilers = {'cc': 'gcc', 'cxx': 'g++', 'gpu': '/sdk/bin/nvcc' if target == 'sm86' else 'clang++'}
                plans = list(release.engine_plan(target, Path('/tmp/work'), compilers, qwen4))
                outputs = [name for _, _, names, _ in plans for name in names]
                self.assertCountEqual(outputs, common | extras)
                self.assertEqual(len(plans), len({build for build, *_ in plans}))
                for build, _, names, (configure, compile_cmd) in plans:
                    self.assertIn('-DSTRATA_FRONTEND=' + ('ON' if 'unbiased-strata' in names else 'OFF'), configure)
                    self.assertIn('-DCMAKE_CUDA_ARCHITECTURES=86' if target == 'sm86'
                                  else '-DCMAKE_HIP_ARCHITECTURES=' + target, configure)
                    self.assertEqual('-DSTRATA_GGML_DIR=/prepared/llama.cpp' in configure,
                                     bool(qwen4 and 'unbiased-strata' in names))
                    if 'strata-poly-qwen4' in names:
                        self.assertEqual(names, ['strata-poly-qwen4'])
                        self.assertIn('strata-poly', compile_cmd)
                    if 'strata-dsv41' in names:
                        self.assertIn('-DSTRATA_BUILD_DSV41=ON', configure)
                        self.assertIn('-DSTRATA_BUILD_DSV41_1214=ON', configure)

    def test_binary_archive_keeps_bytes_modes_and_relative_loader_link(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = root / 'redrock-1.1.0'
            (bundle / 'bin').mkdir(parents=True)
            engine = bundle / 'bin/strata'
            engine.write_bytes(b'engine bytes')
            engine.chmod(0o755)
            (bundle / 'lib').mkdir()
            (bundle / 'lib/libhsa.so.1').symlink_to('../bin/strata')
            first, second = root / 'first.tar.gz', root / 'second.tar.gz'
            release.archive(first, 123, directory=bundle)
            release.archive(second, 123, directory=bundle)
            self.assertEqual(release.digest(first), release.digest(second))
            with tarfile.open(first) as archive:
                self.assertEqual(archive.extractfile('redrock-1.1.0/bin/strata').read(), engine.read_bytes())
                self.assertEqual(archive.getmember('redrock-1.1.0/bin/strata').mode, 0o755)
                self.assertEqual(archive.getmember('redrock-1.1.0/lib/libhsa.so.1').linkname, '../bin/strata')
                self.assertTrue(all(member.mtime == 123 and member.uid == 0 for member in archive))
            with self.assertRaises(FileExistsError):
                release.archive(first, 123, directory=bundle)

    def test_source_archives_include_dependencies_but_not_untracked_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repositories = []
            for name in ('redrock', 'llama', 'rocr'):
                repo = root / name
                subprocess.run(['git', 'init', '-q', str(repo)], check=True)
                (repo / 'tracked').write_text(name)
                subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True)
                subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c', 'user.email=test@invalid',
                                'commit', '-qm', 'fixture'], check=True)
                (repo / 'private-untracked').write_text('not distributed')
                repositories.append((repo, name))
            target = root / 'sources.tar.gz'
            release.archive(target, 123, repositories=repositories)
            with tarfile.open(target) as archive:
                files = [member.name for member in archive if member.isfile()]
                self.assertEqual(files, ['redrock/tracked', 'llama/tracked', 'rocr/tracked'])

    def test_runtime_inspection_records_dependencies_without_executing_binaries(self):
        with patch.object(release, 'run', return_value=' 0 (NEEDED) Shared library: [libc.so.6]\n 0 (SONAME) Library soname: [libx.so.1]') as run:
            self.assertEqual(release.dynamic(Path('fixture')), {
                'needed': ['libc.so.6'], 'soname': 'libx.so.1', 'rpath': [], 'runpath': []})
            run.assert_called_once_with('readelf', '-dW', Path('fixture'))


if __name__ == '__main__':
    unittest.main()
