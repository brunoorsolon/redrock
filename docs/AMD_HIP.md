# AMD HIP runtime

Use the [engine matrix](../README.md#choose-an-engine) to check which executables are built for `gfx1201` and `gfx1101`. A device recognized by the inherited HIP code is not necessarily a Redrock release target.

## Select the runtime

The HIP release archives include a [repaired ROCr library](../releases/1.0.0.md#repaired-rocr) for selected-device isolation, not a complete ROCm installation. Keep the `lib/libhsa-runtime64.so.1` symlink and its target together. Provide compatible host HIP, hipBLAS, rocBLAS, architecture-specific kernel data and driver versions. Check the release runtime inventory, not just the executable names.

Run the following in a dedicated shell with `BUNDLE` set to the absolute path of your verified archive directory. Close the shell when finished. Do not replace the system library.

```sh
export LD_LIBRARY_PATH="$BUNDLE/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
ldd "$BUNDLE/bin/strata" | grep libhsa-runtime64
```

The resolved path must be inside `$BUNDLE/lib`. For dynamically loaded libraries, check the actual engine process mappings during an authorized run. A [local engine-only build](BUILD.md) does not include ROCr.

## If startup fails

Check the GPU architecture, device permissions and visible device order before changing model options. Confirm that rocBLAS has kernel data for the selected architecture. Keep device visibility scoped to the process. Do not widen access to work around an initialization failure.

For older architectures or flags mentioned in native diagnostics, see the [original HIP notes](https://github.com/robertkarl/UnbiasedStrata/blob/9f75192287c2abf88c77da3b4b6f54ccee01db83/docs/AMD_HIP.md). They describe upstream measurements, not Redrock compatibility.
