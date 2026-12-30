"""Reviewed Linux binary sets. Publication must not infer the expected targets from uploaded files."""

COMMON = ('strata', 'strata-poly', 'strata-dsv41', 'strata-dsv41-1214')
NATIVE_GGUF = ('maya-nemochonk', 'strata-hy41-gguf')
ENGINES = {
    'gfx1201': COMMON + ('strata-ik2', 'strata-poly-qwen4', 'strata-hy4') + NATIVE_GGUF,
    'gfx1101': COMMON,
    'sm86': COMMON + ('strata-poly-qwen4',) + NATIVE_GGUF,
}


def platform(target):
    return ('cuda', target[2:]) if target.startswith('sm') else ('hip', target)


def prefix(version, target):
    # Preserve the original R9700 asset names for consumers.
    return version if target == 'gfx1201' else f'{version}-{target}'
