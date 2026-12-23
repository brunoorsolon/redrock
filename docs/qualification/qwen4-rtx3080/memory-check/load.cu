// load FILE GIB PASSES: copies the file's start to the card as the engine does (mapped file, cudaMemcpy) and compares a checksum per 16 KiB with the first pass
#include <cuda_runtime.h>
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <fcntl.h>
#include <sys/mman.h>
#define ck(x) do { cudaError_t e = (x); if (e) { std::fprintf(stderr, "%s: %s\n", #x, cudaGetErrorString(e)); return 2; } } while (0)
__global__ void sum(const unsigned* p, size_t blocks, unsigned long long* out) {
    __shared__ unsigned long long s[256];
    for (size_t b = blockIdx.x; b < blocks; b += gridDim.x) {
        unsigned long long t = 0; for (int i = threadIdx.x; i < 4096; i += 256) t += (unsigned long long) p[b * 4096 + i] * (2ull * i + 1);
        s[threadIdx.x] = t; __syncthreads();
        if (threadIdx.x == 0) { unsigned long long a = 0; for (int k = 0; k < 256; ++k) a += s[k]; out[b] = a; } __syncthreads();
    }
}
int main(int, char** v) {
    const size_t n = (size_t) (std::atof(v[2]) * (1ull << 30)) >> 14 << 14, blocks = n >> 14; const int fd = open(v[1], O_RDONLY);
    char* f = (char*) mmap(nullptr, n, PROT_READ, MAP_SHARED, fd, 0); if (f == MAP_FAILED) return 2;
    char* d; unsigned long long* o; ck(cudaMalloc(&d, n)); ck(cudaMalloc(&o, blocks * 8)); std::vector<unsigned long long> a(blocks), h(blocks); size_t bad = 0;
    for (int p = 0; p < std::atoi(v[3]); ++p) {
        for (size_t at = 0; at < n; at += 1 << 20) ck(cudaMemcpy(d + at, f + at, std::min<size_t>(1 << 20, n - at), cudaMemcpyHostToDevice));
        sum<<<2048, 256>>>((unsigned*) d, blocks, o); ck(cudaMemcpy(h.data(), o, blocks * 8, cudaMemcpyDeviceToHost));
        if (!p) a = h; for (size_t b = 0; b < blocks; ++b) if (a[b] != h[b]) { ++bad; std::printf("pass %d block %zu differs\n", p, b); }
    }
    std::printf("load: %s passes of %.1f GiB, %zu wrong blocks\n", v[3], n / 1073741824., bad); return bad != 0;
}
