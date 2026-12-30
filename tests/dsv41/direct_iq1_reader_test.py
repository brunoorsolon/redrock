#!/usr/bin/env python3
"""Exercise the real 1214 loader on tiny IQ1_S/M five-shard GGUFs, no model files."""
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from gguf_writer import GGUFWriter, TYPE_IDS, _Tensor

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    exe = tmp / 'reader'
    src = ROOT / 'third_party/strata-dsv41-1214/engine/src/dsv41'
    subprocess.run(['c++', '-std=c++17', '-O0', '-I', str(src),
                    str(ROOT / 'tests/dsv41/direct_iq1_reader_test.cpp'),
                    str(src / 'ds4_direct_gguf.cpp'), '-o', str(exe)], check=True, timeout=100)
    # The publisher's IQ1_S allocation also uses Q1_0 and IQ1_M; IQ1_M mixes in IQ2_S.
    for quant, code, size, other, other_code, other_size in [
            ('IQ1_S', 19, 50, 'Q1_0', 41, 36), ('IQ1_M', 29, 56, 'IQ2_S', 22, 82)]:
        paths = [tmp / f'{quant}-{i:05d}-of-00005.gguf' for i in range(1, 6)]
        for i, path in enumerate(paths):
            w = GGUFWriter()
            w.add('general.architecture', 'deepseek41')
            w.add('split.no', i, 'u16')
            w.add('split.count', 5, 'u16')
            w.add('split.tensors.count', 3, 'i32')
            if i == 0:
                w.tensors.append(_Tensor('token_embd.weight', [256, 2], 'F32', bytes(2048)))
            if i == 1:
                w.tensors.append(_Tensor('blk.0.ffn_gate_exps.weight', [256, 1, 2], quant, bytes(size * 2)))
            if i == 2:
                w.tensors.append(_Tensor('blk.0.ffn_down_exps.weight', [256, 1, 2], other, bytes(other_size * 2)))
            with patch.dict(TYPE_IDS, {quant: code, other: other_code}):
                w.write(path)
        subprocess.run([exe, paths[0], quant], check=True, timeout=10)
        paths[-1].unlink()
        p = subprocess.run([exe, paths[0], quant], capture_output=True, timeout=10)
        assert p.returncode != 0, 'missing shard unexpectedly accepted'
