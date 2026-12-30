// Partial-tile regression only, adapted from Niko1221/Strata fb86667dab9899c412059ab071de0d979934243c.
#include "ds4_kernels.cuh"
#include <cuda_runtime.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <vector>

namespace {
int g_failures = 0;

#define CHECK(cond, msg, ...)                                                                        \
    do {                                                                                             \
        if (!(cond)) {                                                                               \
            std::fprintf(stderr, "FAIL [%s:%d]: " msg "\n", __FILE__, __LINE__, ##__VA_ARGS__);      \
            ++g_failures;                                                                            \
        }                                                                                            \
    } while (0)

#define CK(call)                                                                                     \
    do {                                                                                             \
        cudaError_t _e = (call);                                                                     \
        if (_e != cudaSuccess) {                                                                     \
            std::fprintf(stderr, "CUDA ERROR [%s:%d]: %s\n", __FILE__, __LINE__,                     \
                         cudaGetErrorString(_e));                                                    \
            std::exit(1);                                                                            \
        }                                                                                            \
    } while (0)

// Regression test for #11671: partial WMMA/packed attention tiles (n_win = 1..15 at query positions 0..14)
// must stay strictly finite and match exact softmax reference n/(n+1) for zero Q/sinks and BF16 window=1.0.
void test_sparse_attn_partial_tile_finite() {
    constexpr int T = 32;
    constexpr int H = 16;
    constexpr int D = 512;
    constexpr int WIN = 64;
    const size_t q_elems = (size_t) T * H * D;
    const size_t win_rows = (size_t) (WIN + T);
    const size_t win_elems = win_rows * D;

    std::vector<uint16_t> h_win(win_elems, 0x3f80u);   // BF16 +1.0f
    float* d_q = nullptr;
    uint16_t* d_win = nullptr;
    uint8_t* d_ckv = nullptr;
    int* d_sel = nullptr;
    float* d_sink = nullptr;
    float* d_out = nullptr;

    CK(cudaMalloc(&d_q, q_elems * sizeof(float)));
    CK(cudaMalloc(&d_win, win_elems * sizeof(uint16_t)));
    CK(cudaMalloc(&d_ckv, 512));
    CK(cudaMalloc(&d_sel, (size_t) T * 16 * sizeof(int)));
    CK(cudaMalloc(&d_sink, (size_t) H * sizeof(float)));
    CK(cudaMalloc(&d_out, q_elems * sizeof(float)));

    CK(cudaMemset(d_q, 0, q_elems * sizeof(float)));
    CK(cudaMemcpy(d_win, h_win.data(), win_elems * sizeof(uint16_t), cudaMemcpyHostToDevice));
    CK(cudaMemset(d_ckv, 0, 512));
    CK(cudaMemset(d_sel, 0, (size_t) T * 16 * sizeof(int)));
    CK(cudaMemset(d_sink, 0, (size_t) H * sizeof(float)));

    strata::ds4::AttnRows ar{};
    ar.gen = 1;
    ar.p0 = 0;
    ar.t0 = 0;
    ar.win = WIN;
    ar.R = 0;
    ar.kcap = 0;

    std::vector<float> h_out(q_elems, 0.0f);
    for (int iter = 0; iter < 5; ++iter) {
        CK(cudaMemset(d_out, 0xff, q_elems * sizeof(float)));   // poison output with NaNs before launch
        strata::ds4::sparse_attn(d_q, d_win, d_ckv, d_sel, 16, ar, d_sink, H, D, T,
                                 1.0f / std::sqrt((float) D), d_out, 0, strata::ds4::kKvFp4, 0, nullptr);
        CK(cudaDeviceSynchronize());
        CK(cudaMemcpy(h_out.data(), d_out, q_elems * sizeof(float), cudaMemcpyDeviceToHost));
        int nonfinite = 0;
        double max_err = 0.0;
        for (int t = 0; t < T; ++t) {
            const double n = (double) (t + 1);
            const double want = n / (n + 1.0);
            for (int h = 0; h < H; ++h) {
                for (int c = 0; c < D; ++c) {
                    const float v = h_out[((size_t) t * H + h) * D + c];
                    if (!std::isfinite(v)) {
                        ++nonfinite;
                    } else {
                        max_err = std::max(max_err, std::abs((double) v - want));
                    }
                }
            }
        }
        CHECK(nonfinite == 0, "sparse_attn partial-tile iter=%d had %d nonfinite outputs", iter, nonfinite);
        CHECK(max_err < 1e-3, "sparse_attn partial-tile iter=%d max_err=%g (expected < 1e-3)", iter, max_err);
    }

    cudaFree(d_q);
    cudaFree(d_win);
    cudaFree(d_ckv);
    cudaFree(d_sel);
    cudaFree(d_sink);
    cudaFree(d_out);
}
}  // namespace

int main() {
    int count = 0;
    if (cudaGetDeviceCount(&count) != cudaSuccess || !count) return 77;
#ifdef STRATA_USE_HIP
    // Force WMMA even on gfx1101. gen=1, T>=16, 16 heads, FP4 and no scratch select it.
    if (setenv("DS4_FAST_ATTN", "1", 1) != 0) return 1;
#endif
    test_sparse_attn_partial_tile_finite();
    return g_failures ? 1 : 0;
}
