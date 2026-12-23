// Is this card's arithmetic and memory repeatable? No atomics, no shared outputs, no library: every thread writes its own word.
//   hw mem GIB SECONDS    fills GIB with a pattern once, then reads it back again and again
//   (a 4th argument: microseconds of rest before each pass, so that the card is not at its power limit and clocks higher)
//   hw calc GIB SECONDS   the same float and int8 dot products over GIB of fixed data, again and again, compared with the first
#include <cuda_runtime.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <thread>
#define ck(x) do { cudaError_t e = (x); if (e) { std::fprintf(stderr, "%s: %s\n", #x, cudaGetErrorString(e)); return 2; } } while (0)
__host__ __device__ inline unsigned mix(unsigned long long i) { unsigned x = (unsigned) (i ^ (i >> 32)) * 2654435761u; x ^= x >> 15; x *= 2246822519u; return x ^ (x >> 13); }
__global__ void fill(unsigned* p, size_t n) { for (size_t i = blockIdx.x * (size_t) 256 + threadIdx.x; i < n; i += gridDim.x * (size_t) 256) p[i] = mix(i); }
// each block checks its own stretch and writes its own count and one example
__global__ void check(const unsigned* p, size_t n, unsigned* bad, unsigned long long* at) {
    __shared__ unsigned cnt[256]; unsigned c = 0; unsigned long long w = 0;
    for (size_t i = blockIdx.x * (size_t) 256 + threadIdx.x; i < n; i += gridDim.x * (size_t) 256) { unsigned v = p[i]; if (v != mix(i)) { ++c; w = i; } }
    cnt[threadIdx.x] = c; __syncthreads();
    if (c) at[blockIdx.x] = w;
    if (threadIdx.x == 0) { unsigned s = 0; for (int k = 0; k < 256; ++k) s += cnt[k]; bad[blockIdx.x] = s; }
}
// row r: 4096 words of data as int8 against the next 4096, and as floats in [-1, 1); its two sums go to out[r]
__global__ void dots(const unsigned* p, size_t rows, uint2* out) {
    __shared__ float f[256]; __shared__ int q[256];
    for (size_t r = blockIdx.x; r < rows; r += gridDim.x) {
        const unsigned* a = p + r * 4096; const unsigned* b = p + ((r + 1) % rows) * 4096; float s = 0; int t = 0;
        for (int i = threadIdx.x; i < 4096; i += 256) {
            const unsigned x = a[i], y = b[i];
            for (int k = 0; k < 4; ++k) t += (int) (signed char) (x >> (8 * k)) * (int) (signed char) (y >> (8 * k));
            float u = (float) (int) x * 4.656612873e-10f, v = (float) (int) y * 4.656612873e-10f;
            for (int k = 0; k < 16; ++k) { s = fmaf(u, v, s); u = sqrtf(fabsf(u) + 0.25f) - 0.5f; v = 1.0f / (1.0f + expf(-v)); }
        }
        f[threadIdx.x] = s; q[threadIdx.x] = t; __syncthreads();
        for (int m = 128; m; m >>= 1) { if (threadIdx.x < m) { f[threadIdx.x] += f[threadIdx.x + m]; q[threadIdx.x] += q[threadIdx.x + m]; } __syncthreads(); }
        if (threadIdx.x == 0) { uint2 o; o.x = __float_as_uint(f[0]); o.y = (unsigned) q[0]; out[r] = o; }
        __syncthreads();
    }
}
int main(int argc, char** argv) {
    const bool mem = !std::strcmp(argv[1], "mem"); const size_t n = (size_t) (std::atof(argv[2]) * (1ull << 30)) / 4 / 4096 * 4096; const double secs = std::atof(argv[3]); const int pause = argc > 4 ? std::atoi(argv[4]) : 0;
    unsigned* p; ck(cudaMalloc(&p, n * 4)); const int B = 4096;
    fill<<<B, 256>>>(p, n); ck(cudaDeviceSynchronize());
    using C = std::chrono::steady_clock; const auto t0 = C::now(); const auto el = [&] { return std::chrono::duration<double>(C::now() - t0).count(); };
    long pass = 0, bad_pass = 0; unsigned long long bad = 0;
    if (mem) {
        unsigned* c; unsigned long long* at; ck(cudaMalloc(&c, B * 4)); ck(cudaMalloc(&at, B * 8)); std::vector<unsigned> h(B); std::vector<unsigned long long> w(B);
        for (; el() < secs; ++pass) {
            if (pause) std::this_thread::sleep_for(std::chrono::microseconds(pause));
            check<<<B, 256>>>(p, n, c, at); ck(cudaMemcpy(h.data(), c, B * 4, cudaMemcpyDeviceToHost)); unsigned long long s = 0;
            for (int k = 0; k < B; ++k) if (h[k]) { s += h[k]; if (bad < 20) { ck(cudaMemcpy(w.data(), at, B * 8, cudaMemcpyDeviceToHost)); unsigned v; ck(cudaMemcpy(&v, p + w[k], 4, cudaMemcpyDeviceToHost));
                std::printf("pass %ld word %llu: xor on reading again %08x\n", pass, w[k], v ^ mix(w[k])); } }
            bad += s; bad_pass += s != 0;
        }
        std::printf("mem: %ld passes over %.1f GiB in %.0f s (%.0f GiB read), %llu wrong words in %ld passes\n", pass, n * 4. / (1 << 30), el(), pass * (n * 4. / (1 << 30)), bad, bad_pass);
    } else {
        const size_t rows = n / 4096; uint2* o; ck(cudaMalloc(&o, rows * 8)); std::vector<unsigned> first(rows * 2), h(rows * 2);
        for (; el() < secs; ++pass) {
            if (pause) std::this_thread::sleep_for(std::chrono::microseconds(pause));
            dots<<<B, 256>>>(p, rows, o); ck(cudaMemcpy(h.data(), o, rows * 8, cudaMemcpyDeviceToHost));
            if (!pass) { first = h; continue; }
            unsigned long long s = 0; for (size_t k = 0; k < rows * 2; ++k) if (h[k] != first[k]) { ++s; if (bad + s <= 20) std::printf("pass %ld row %zu %s: %08x, first %08x\n", pass, k / 2, k & 1 ? "int8" : "float", h[k], first[k]); }
            bad += s; bad_pass += s != 0;
        }
        std::printf("calc: %ld passes of %zu rows in %.0f s, %llu wrong results in %ld passes\n", pass, rows, el(), bad, bad_pass);
    }
    return bad ? 1 : 0;
}
