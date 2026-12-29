#!/usr/bin/env bash
# Linux x86-64 entries from https://developer.download.nvidia.com/compute/cuda/redist/redistrib_13.5.1.json
# Link against the SDK driver stub. No driver installation or toolkit redistribution.
set -euo pipefail
destination=${1:?usage: ci/prepare-cuda.sh NEW_DIRECTORY}
mkdir "$destination"
cd "$destination"
while read -r sha path; do
    curl -fsSL --retry 3 "https://developer.download.nvidia.com/compute/cuda/redist/$path" -o component.tar.xz
    echo "$sha  component.tar.xz" | sha256sum --check -
    tar -xJf component.tar.xz --strip-components=1 --no-same-owner
done <<'COMPONENTS'
f1d6e5fa74d91c7c18ebeeb13d0067530ad288b6b173b643167a97b8870a3826 cuda_cudart/linux-x86_64/cuda_cudart-linux-x86_64-13.5.76-archive.tar.xz
5139f641e72df6b0c64ee9e68cabaeafa9a5e36a4b1f7d370a1dc0dac62dd72f cccl/linux-x86_64/cccl-linux-x86_64-13.3.5.0.6-archive.tar.xz
4112b29757a19e88b2a3e580575f067b16e2699d331b4323967ee1951bc7be5c cuda_crt/linux-x86_64/cuda_crt-linux-x86_64-13.5.79-archive.tar.xz
76d11137cd996c32fbc81e6100625767101d6134a7f0a8d53ed6cbe8cb92b98d cuda_nvcc/linux-x86_64/cuda_nvcc-linux-x86_64-13.5.79-archive.tar.xz
00f710d7596767458b8fb40ed184d7649ec6861e88666cd96288b5daa46ec130 libnvvm/linux-x86_64/libnvvm-linux-x86_64-13.5.79-archive.tar.xz
ac479efa183ae2e7913b4fe13299ad5c093613b525f88e55433d9c7ffda04ed1 libcublas/linux-x86_64/libcublas-linux-x86_64-13.11.0.59-archive.tar.xz
COMPONENTS
rm component.tar.xz
# nvcc.profile searches lib64; the redistributable archives unpack into lib.
ln -s lib lib64
test -x bin/nvcc && test -f lib/stubs/libcuda.so && test -f lib/libcublas.so
