// Hy4-Flash HIP matrix/expert parity on one gfx12 device (issue #30). The reference is independent of the GPU kernels:
// CPU dequantization of the same S_K wire bytes (strata::quant::sk::dequant_sk_row) with double accumulation.
//   linear_h:    S2..S6 and S8 at Hy4 shapes and an N tail, every M branch (GEMV, small-tile WMMA, WMMA GEMM) under the
//                default and speculative GEMV limits and the three gfx12 WMMA modes (FP16, 1-term and 2-term INT8), and the
//                gfx12 prefill route that dequantizes to FP16 once (linear_h_dequant_f16, M >= 256).
//   moe_experts: mixed (S2,S3) / (S3,S3) / (S4,S4) experts, token counts that select every decode and 16/32/64/128 tile,
//                the one-token slot_rec, fp32-z and accumulate variants, and host placement: CPU-resident experts are
//                skipped by the GPU and computed by CpuExperts from a synthetic .strata file, each partial graded alone.
// Synthetic weights only; no model file. Run with exactly one R9700 visible (ROCR_VISIBLE_DEVICES).
#include "skhy4.hip.h"
#include "hy4_cpu_experts.h"
#include "strata/quant/sk_codecs.hpp"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <string>
#include <thread>
#include <unistd.h>
#include <vector>

using namespace hy4;
namespace sk = strata::quant::sk;

#define CHECK(call)                                                                                  \
    do {                                                                                             \
        const hipError_t e_ = (call);                                                                \
        if (e_ != hipSuccess) {                                                                      \
            std::fprintf(stderr, "%s:%d %s: %s\n", __FILE__, __LINE__, #call, hipGetErrorString(e_)); \
            std::exit(2);                                                                            \
        }                                                                                            \
    } while (0)

// Relative-L2 limits, fixed from the activation precision of each path before grading:
// FP16 activations (and FP16 weight dequantization in the GEMV) round at 2^-11, so 2e-3 leaves 4x margin;
// 1-term INT8 / Q8_1 groups quantize activations to 1/127 of the group maximum (about 6e-3 per stage, two stages in an expert);
// the 2-term (hi) variants carry the residual, which returns them to the FP16 bound.
constexpr double TOL_F16 = 2e-3, TOL_I8 = 3e-2, TOL_I8_HI = 2e-3;

static int failures = 0, checks = 0;

static void grade(const char* what, const float* got, const double* ref, size_t n, double tol) {
    double e2 = 0, r2 = 0;
    bool finite = true;
    for (size_t i = 0; i < n; ++i) {
        if (!std::isfinite(got[i])) finite = false;
        const double d = (double)got[i] - ref[i];
        e2 += d * d;
        r2 += ref[i] * ref[i];
    }
    const double rel = r2 > 0 ? std::sqrt(e2 / r2) : std::sqrt(e2);
    const bool ok = finite && rel <= tol && r2 > 0;
    ++checks;
    if (!ok) ++failures;
    std::printf("%s %-58s rel_l2 %.3e (limit %.0e)%s\n", ok ? "ok  " : "FAIL", what, rel, tol, finite ? "" : " non-finite");
}

template <class F>
static void parallel_for(int n, F f) {
    const int nt = std::max(1u, std::min(16u, std::thread::hardware_concurrency()));
    std::vector<std::thread> th;
    for (int t = 0; t < nt; ++t)
        th.emplace_back([&, t] {
            for (int i = t; i < n; i += nt) f(i);
        });
    for (auto& x : th) x.join();
}

static double dot(const float* a, const float* b, int n) {
    double s0 = 0, s1 = 0, s2 = 0, s3 = 0;
    for (int i = 0; i < n; i += 4) {
        s0 += (double)a[i] * b[i];
        s1 += (double)a[i + 1] * b[i + 1];
        s2 += (double)a[i + 2] * b[i + 2];
        s3 += (double)a[i + 3] * b[i + 3];
    }
    return (s0 + s1) + (s2 + s3);
}

static float h2f(float x) { return __half2float(__float2half(x)); }

// rms of the centered quantized level, so an S_K row gets the requested weight rms whatever its width
static double level_rms(int fmt) {
    if (fmt == FMT_S8) return 73.3;
    const double L = (double)(1 << (fmt == FMT_S2 ? 2 : fmt == FMT_S3 ? 3 : fmt == FMT_S4 ? 4 : fmt == FMT_S5 ? 5 : 6));
    return std::sqrt((L * L - 1) / 12);
}

// rows x (K/256) valid superblocks: fp16 D, four u8 sub-scales in [128, 255], random levels (S8: int8 in [-127, 127])
static void fill_rows(std::mt19937& rng, int fmt, uint8_t* dst, size_t rows, int K, double w_rms) {
    const int sb = sk_sb_bytes(fmt);
    const size_t nsb = rows * (size_t)(K / 256);
    std::uniform_int_distribution<int> ub(128, 255), byte(0, 255), s8(-127, 127);
    const float D = (float)(w_rms / (level_rms(fmt) * (191.5 / 255.0)));
    const __half hd = __float2half(D);
    for (size_t b = 0; b < nsb; ++b) {
        uint8_t* p = dst + b * sb;
        std::memcpy(p, &hd, 2);
        for (int g = 0; g < 4; ++g) p[2 + g] = (uint8_t)ub(rng);
        for (int i = 6; i < sb; ++i) p[i] = (uint8_t)(fmt == FMT_S8 ? (int8_t)s8(rng) : byte(rng));
    }
}

static std::vector<float> dequant(int fmt, const uint8_t* w, int N, int K) {
    std::vector<float> out((size_t)N * K);
    const size_t rb = (size_t)(K / 256) * sk_sb_bytes(fmt);
    for (int n = 0; n < N; ++n) sk::dequant_sk_row(w + n * rb, (sk::SkCode)fmt, out.data() + (size_t)n * K, K);
    return out;
}

// ------------------------------------------------------------------------------------------------ linear_h
static void dense(hipStream_t st, std::mt19937& rng) {
    const int fmts[] = {FMT_S2, FMT_S3, FMT_S4, FMT_S5, FMT_S6, FMT_S8};
    const int shapes[][2] = {{3072, 1536}, {1536, 3072}, {200, 512}};  // Hy4 projections, and an N tail of every tile width
    const int Ms[] = {1, 2, 4, 5, 7, 16, 17, 31, 64, 65, 129, 256, 300};
    const int MMAX = 300;
    std::normal_distribution<float> nd(0.f, 1.f);
    for (auto& sh : shapes) {
        const int N = sh[0], K = sh[1];
        std::vector<__half> X((size_t)MMAX * K);
        std::vector<float> Xf(X.size());
        for (size_t i = 0; i < X.size(); ++i) {
            X[i] = __float2half(nd(rng));
            Xf[i] = __half2float(X[i]);
        }
        __half* dX;
        float* dY;
        CHECK(hipMalloc(&dX, X.size() * 2));
        CHECK(hipMalloc(&dY, (size_t)MMAX * N * 4));
        CHECK(hipMemcpy(dX, X.data(), X.size() * 2, hipMemcpyHostToDevice));
        for (int fmt : fmts) {
            std::vector<uint8_t> W(weight_bytes(fmt, N, K));
            fill_rows(rng, fmt, W.data(), N, K, 1.0 / std::sqrt((double)K));
            const std::vector<float> Wf = dequant(fmt, W.data(), N, K);
            std::vector<double> ref((size_t)MMAX * N);
            parallel_for(N, [&](int n) {
                for (int m = 0; m < MMAX; ++m) ref[(size_t)m * N + n] = dot(Wf.data() + (size_t)n * K, Xf.data() + (size_t)m * K, K);
            });
            void* dW;
            CHECK(hipMalloc(&dW, W.size()));
            CHECK(hipMemcpy(dW, W.data(), W.size(), hipMemcpyHostToDevice));
            std::vector<float> Y((size_t)MMAX * N);
            char what[128];
            for (int gemv : {4, 16}) {
                skd::lin_gemv_max_m() = gemv;
                for (int i8 : {0, 1, 2}) {
                    skd::int8_wmma_mode() = i8;
                    for (int M : Ms) {
                        if ((gemv == 16 && M > 16) || (M <= gemv && i8)) continue;  // repeats: the GEMV ignores the WMMA mode
                        CHECK(hipMemsetAsync(dY, 0xff, (size_t)M * N * 4, st));
                        linear_h(st, fmt, dW, N, K, dX, dY, M);
                        CHECK(hipGetLastError());
                        CHECK(hipStreamSynchronize(st));
                        CHECK(hipMemcpy(Y.data(), dY, (size_t)M * N * 4, hipMemcpyDeviceToHost));
                        const bool gv = M <= gemv;
                        const char* path = gv ? "gemv" : M <= 16 ? "gemm_s" : "gemm";
                        std::snprintf(what, sizeof what, "linear_h S%d N=%d K=%d M=%d %s%s gemv<=%d", fmt, N, K, M, path,
                                      gv ? "" : i8 == 0 ? " fp16" : i8 == 1 ? " i8" : " i8hi", gemv);
                        grade(what, Y.data(), ref.data(), (size_t)M * N, gv || i8 == 0 ? TOL_F16 : i8 == 1 ? TOL_I8 : TOL_I8_HI);
                    }
                }
            }
            skd::lin_gemv_max_m() = 4;
            skd::int8_wmma_mode() = 0;
            __half* w16;
            CHECK(hipMalloc(&w16, (size_t)N * K * 2));
            for (int M : {256, 300}) {  // the graph's FP16-weight prefill route on gfx12
                CHECK(hipMemsetAsync(dY, 0xff, (size_t)M * N * 4, st));
                linear_h_dequant_f16(st, fmt, dW, N, K, dX, dY, M, w16);
                CHECK(hipGetLastError());
                CHECK(hipStreamSynchronize(st));
                CHECK(hipMemcpy(Y.data(), dY, (size_t)M * N * 4, hipMemcpyDeviceToHost));
                std::snprintf(what, sizeof what, "linear_h_dequant_f16 S%d N=%d K=%d M=%d", fmt, N, K, M);
                grade(what, Y.data(), ref.data(), (size_t)M * N, TOL_F16);
            }
            CHECK(hipFree(w16));
            CHECK(hipFree(dW));
        }
        CHECK(hipFree(dX));
        CHECK(hipFree(dY));
    }
}

// ------------------------------------------------------------------------------------------------ moe_experts
struct Pool {
    std::vector<int> id, gu, dn;     // pool index -> expert id, codes
    std::vector<uint64_t> off;       // body offset in sec4
    std::vector<uint32_t> bytes, dn_off;
    std::vector<uint8_t> sec4;
};

static std::string write_strata(const Pool& P, const char* dir) {
    std::string path = std::string(dir) + "/hy4-matrix-expert-XXXXXX";
    const int fd = mkstemp(path.data());
    if (fd < 0) { std::perror("mkstemp"); std::exit(2); }
    std::vector<uint8_t> head(4096 + 512 * 32, 0);
    std::memcpy(head.data(), "STRATA\0\1", 8);
    const uint64_t s3_off = 4096, s3_len = 512 * 32, s4_off = head.size(), s4_len = P.sec4.size();
    std::memcpy(head.data() + 0x10 + 3 * 64, &s3_off, 8);
    std::memcpy(head.data() + 0x10 + 3 * 64 + 8, &s3_len, 8);
    std::memcpy(head.data() + 0x10 + 4 * 64, &s4_off, 8);
    std::memcpy(head.data() + 0x10 + 4 * 64 + 8, &s4_len, 8);
    for (int r = 0; r < 512; ++r) {  // rank r holds expert (5r + 3) mod 512, so a rank/id mix-up would misplace bodies
        const int e = (5 * r + 3) % 512;  // experts outside the pool reuse pool 0's (never resident) body
        int p = (int)(std::find(P.id.begin(), P.id.end(), e) - P.id.begin());
        if (p == (int)P.id.size()) p = 0;
        uint8_t* d = head.data() + 4096 + r * 32;
        const uint16_t eid = (uint16_t)e;
        std::memcpy(d, &eid, 2);
        d[2] = (uint8_t)P.gu[p];
        d[3] = (uint8_t)P.dn[p];
        std::memcpy(d + 8, &P.off[p], 8);
        std::memcpy(d + 16, &P.bytes[p], 4);
        std::memcpy(d + 20, &P.dn_off[p], 4);
    }
    bool ok = write(fd, head.data(), head.size()) == (ssize_t)head.size();
    for (size_t o = 0; ok && o < P.sec4.size();) {
        const ssize_t k = write(fd, P.sec4.data() + o, std::min<size_t>(P.sec4.size() - o, 1 << 24));
        ok = k > 0;
        o += ok ? (size_t)k : 0;
    }
    close(fd);
    if (!ok) { std::fprintf(stderr, "cannot write %s\n", path.c_str()); unlink(path.c_str()); std::exit(2); }
    return path;
}

static void experts(hipStream_t st, std::mt19937& rng, const char* tmpdir) {
    const int NP = 24, MMAX = 130, D = MOE_D;
    const int code_pairs[3][2] = {{FMT_S2, FMT_S3}, {FMT_S3, FMT_S3}, {FMT_S4, FMT_S4}};  // the SQ-64 directory's pairs
    Pool P;
    uint64_t cur = 0;
    for (int p = 0; p < NP; ++p) {
        P.id.push_back((7 + 21 * p) % 512);
        P.gu.push_back(code_pairs[p % 3][0]);
        P.dn.push_back(code_pairs[p % 3][1]);
        const uint32_t dno = 3072u + 18432u * sk_sb_bytes(P.gu[p]);
        P.dn_off.push_back(dno);
        P.bytes.push_back(dno + 9216u * sk_sb_bytes(P.dn[p]));
        P.off.push_back(cur);
        cur += (P.bytes[p] + 4095) & ~4095ull;
    }
    P.sec4.assign(cur, 0);
    std::uniform_real_distribution<float> sq(0.5f, 2.f);
    std::vector<std::vector<float>> Wgu(NP), Wdn(NP), sqv(NP, std::vector<float>(D));
    for (int p = 0; p < NP; ++p) {
        uint8_t* b = P.sec4.data() + P.off[p];
        for (int i = 0; i < D; ++i) {
            const __half h = __float2half(sq(rng));
            std::memcpy(b + 2 * i, &h, 2);
            sqv[p][i] = __half2float(h);
        }
        fill_rows(rng, P.gu[p], b + 3072, 2 * D, D, 4.0 / std::sqrt((double)D));  // gate/up beyond +-10 exercises both clamps
        fill_rows(rng, P.dn[p], b + P.dn_off[p], D, D, 1.0 / std::sqrt((double)D));
        Wgu[p] = dequant(P.gu[p], b + 3072, 2 * D, D);
        Wdn[p] = dequant(P.dn[p], b + P.dn_off[p], D, D);
    }

    // routing: 16 distinct pool experts per token, two always-hot ones, slot order shuffled
    std::normal_distribution<float> nd(0.f, 1.f);
    std::uniform_real_distribution<float> uw(0.02f, 0.15f);
    std::vector<__half> zh((size_t)MMAX * D);
    std::vector<float> zf(zh.size());
    for (size_t i = 0; i < zh.size(); ++i) {
        zh[i] = __float2half(nd(rng));
        zf[i] = __half2float(zh[i]);
    }
    std::vector<int32_t> idx((size_t)MMAX * 16);
    std::vector<int> pidx(idx.size());
    std::vector<float> w(idx.size());
    for (int t = 0; t < MMAX; ++t) {
        std::vector<int> c(NP);
        for (int p = 0; p < NP; ++p) c[p] = p;
        std::shuffle(c.begin() + 2, c.end(), rng);
        c.resize(16);
        std::shuffle(c.begin(), c.end(), rng);
        for (int s = 0; s < 16; ++s) {
            pidx[t * 16 + s] = c[s];
            idx[t * 16 + s] = P.id[c[s]];
            w[t * 16 + s] = uw(rng);
        }
    }

    // reference y per (token, slot); expert-major so each weight row is reused across its tokens
    std::vector<float> yref((size_t)MMAX * 16 * D);
    {
        std::vector<std::vector<int>> pairs(NP);
        for (int i = 0; i < MMAX * 16; ++i) pairs[pidx[i]].push_back(i);
        std::vector<float> h2((size_t)MMAX * 16 * D);
        for (int p = 0; p < NP; ++p) {
            parallel_for(D, [&](int n) {
                for (int i : pairs[p]) {
                    const float* z = zf.data() + (size_t)(i / 16) * D;
                    const double g = dot(Wgu[p].data() + (size_t)n * D, z, D), u = dot(Wgu[p].data() + (size_t)(n + D) * D, z, D);
                    const double h = std::min(g / (1 + std::exp(-g)), 10.0) * std::min(std::max(u, -10.0), 10.0);
                    h2[(size_t)i * D + n] = (float)(h / sqv[p][n]);
                }
            });
            parallel_for(D, [&](int n) {
                for (int i : pairs[p]) yref[(size_t)i * D + n] = (float)dot(Wdn[p].data() + (size_t)n * D, h2.data() + (size_t)i * D, D);
            });
        }
    }
    // reference z_out over the first M tokens, counting only slots whose expert `take` accepts
    auto ref_out = [&](int M, auto take) {
        std::vector<double> r((size_t)M * D, 0.0);
        for (int t = 0; t < M; ++t)
            for (int s = 0; s < 16; ++s)
                if (take(pidx[t * 16 + s]))
                    for (int n = 0; n < D; ++n) r[(size_t)t * D + n] += (double)w[t * 16 + s] * yref[((size_t)t * 16 + s) * D + n];
        return r;
    };
    auto all = [](int) { return true; };

    std::vector<ExpertDev> ex(512);
    for (int e = 0; e < 512; ++e) ex[e] = {P.off[0], P.dn_off[0], (uint8_t)P.gu[0], (uint8_t)P.dn[0], 0};
    for (int p = 0; p < NP; ++p) ex[P.id[p]] = {P.off[p], P.dn_off[p], (uint8_t)P.gu[p], (uint8_t)P.dn[p], 0};

    uint8_t* d_sec4;
    ExpertDev *d_ex, *d_rec;
    __half *d_zh, *d_oh;
    float *d_zf, *d_w, *d_out;
    int32_t* d_idx;
    void* d_ws;
    const size_t wsb = moe_ws_bytes(MMAX);
    CHECK(hipMalloc(&d_sec4, P.sec4.size()));
    CHECK(hipMalloc(&d_ex, 512 * sizeof(ExpertDev)));
    CHECK(hipMalloc(&d_rec, 16 * sizeof(ExpertDev)));
    CHECK(hipMalloc(&d_zh, zh.size() * 2));
    CHECK(hipMalloc(&d_oh, zh.size() * 2));
    CHECK(hipMalloc(&d_zf, zf.size() * 4));
    CHECK(hipMalloc(&d_w, w.size() * 4));
    CHECK(hipMalloc(&d_out, zf.size() * 4));
    CHECK(hipMalloc(&d_idx, idx.size() * 4));
    CHECK(hipMalloc(&d_ws, wsb));
    CHECK(hipMemset(d_ws, 0, wsb));  // the slot_rec tickets must start at zero
    CHECK(hipMemcpy(d_sec4, P.sec4.data(), P.sec4.size(), hipMemcpyHostToDevice));
    CHECK(hipMemcpy(d_ex, ex.data(), 512 * sizeof(ExpertDev), hipMemcpyHostToDevice));
    CHECK(hipMemcpy(d_zh, zh.data(), zh.size() * 2, hipMemcpyHostToDevice));
    CHECK(hipMemcpy(d_zf, zf.data(), zf.size() * 4, hipMemcpyHostToDevice));
    CHECK(hipMemcpy(d_w, w.data(), w.size() * 4, hipMemcpyHostToDevice));
    CHECK(hipMemcpy(d_idx, idx.data(), idx.size() * 4, hipMemcpyHostToDevice));

    std::vector<float> out(zf.size());
    std::vector<__half> outh(zh.size());
    auto run = [&](int M, const ExpertDev* table, const __half* z, const float* z32, __half* oh, const ExpertDev* rec, int accum) {
        if (!accum) CHECK(hipMemsetAsync(d_out, 0xff, (size_t)M * D * 4, st));
        moe_experts(st, d_sec4, table, z, d_idx, d_w, d_out, M, d_ws, z32, oh, rec, accum);
        CHECK(hipGetLastError());
        CHECK(hipStreamSynchronize(st));
        CHECK(hipMemcpy(out.data(), d_out, (size_t)M * D * 4, hipMemcpyDeviceToHost));
    };
    const int Ms[] = {1, 2, 3, 4, 5, 8, 16, 17, 33, 65, 130};
    for (int dec : {4, 16}) {
        skd::moe_dec_max_m() = dec;
        for (int i8 : {0, 1, 2}) {
            skd::int8_wmma_mode() = i8;
            for (int M : Ms) {
                const bool dk = M <= dec;
                if ((dec == 16 && M > 16) || (dk && i8)) continue;  // repeats: the decode kernels ignore the WMMA mode
                run(M, d_ex, d_zh, nullptr, nullptr, nullptr, 0);
                char what[128];
                std::snprintf(what, sizeof what, "moe_experts M=%d %s%s dec<=%d", M, dk ? "decode" : "grouped",
                              dk ? "" : i8 == 0 ? " fp16" : i8 == 1 ? " i8" : " i8hi", dec);
                const auto r = ref_out(M, all);
                grade(what, out.data(), r.data(), r.size(), dk || i8 == 0 ? TOL_F16 : i8 == 1 ? TOL_I8 : TOL_I8_HI);
                if (dk) {  // the launch-saving fp32-z input and fp16 copy of the output
                    run(M, d_ex, nullptr, d_zf, d_oh, nullptr, 0);
                    std::snprintf(what, sizeof what, "moe_experts M=%d decode fp32 z dec<=%d", M, dec);
                    grade(what, out.data(), r.data(), r.size(), TOL_F16);
                    CHECK(hipMemcpy(outh.data(), d_oh, (size_t)M * D * 2, hipMemcpyDeviceToHost));
                    std::vector<float> of((size_t)M * D);
                    for (size_t i = 0; i < of.size(); ++i) of[i] = __half2float(outh[i]);
                    std::snprintf(what, sizeof what, "moe_experts M=%d decode fp16 output dec<=%d", M, dec);
                    grade(what, of.data(), r.data(), r.size(), TOL_F16);
                }
            }
        }
    }
    skd::moe_dec_max_m() = 4;
    skd::int8_wmma_mode() = 0;

    {   // one-token decode with the router's per-slot records
        std::vector<ExpertDev> rec(16);
        for (int s = 0; s < 16; ++s) rec[s] = ex[idx[s]];
        CHECK(hipMemcpy(d_rec, rec.data(), 16 * sizeof(ExpertDev), hipMemcpyHostToDevice));
        const auto r = ref_out(1, all);
        for (int rep = 0; rep < 2; ++rep) {  // the tickets reset themselves
            run(1, d_ex, d_zh, nullptr, d_oh, d_rec, 0);
            grade(rep ? "moe_experts M=1 slot_rec (repeat)" : "moe_experts M=1 slot_rec", out.data(), r.data(), r.size(), TOL_F16);
        }
    }
    for (int M : {3, 5, 130}) {  // accumulate onto an existing z_out (decode and grouped)
        std::vector<float> base((size_t)M * D);
        for (auto& b : base) b = nd(rng);
        CHECK(hipMemcpy(d_out, base.data(), base.size() * 4, hipMemcpyHostToDevice));
        run(M, d_ex, d_zh, nullptr, nullptr, nullptr, 1);
        auto r = ref_out(M, all);
        for (size_t i = 0; i < r.size(); ++i) r[i] += base[i];
        char what[96];
        std::snprintf(what, sizeof what, "moe_experts M=%d accumulate", M);
        grade(what, out.data(), r.data(), r.size(), TOL_F16);
    }

    // host placement: these experts live in RAM (ExpertDev.pad = 1), the GPU skips them and CpuExperts computes them
    const std::vector<int> host = {3, 8, 13, 19, 22};
    auto on_host = [&](int p) { return std::find(host.begin(), host.end(), p) != host.end(); };
    std::vector<ExpertDev> exh = ex;
    for (int p : host) exh[P.id[p]].pad = 1;
    CHECK(hipMemcpy(d_ex, exh.data(), 512 * sizeof(ExpertDev), hipMemcpyHostToDevice));
    const std::string path = write_strata(P, tmpdir);
    CpuExperts cpu;
    std::vector<std::vector<bool>> mask(1, std::vector<bool>(512, false));
    for (int p : host) mask[0][P.id[p]] = true;
    std::string err;
    const bool loaded = cpu.init(path, 4, &mask, err);
    unlink(path.c_str());
    if (!loaded) {
        std::fprintf(stderr, "CpuExperts::init: %s\n", err.c_str());
        std::exit(2);
    }
    skd::moe_has_cpu() = 1;
    std::vector<float> zc(zf.size());
    for (int M : {1, 4, 5, 17, 130}) {
        const auto rg = ref_out(M, [&](int p) { return !on_host(p); });
        const auto rc = ref_out(M, on_host);
        char what[96];
        run(M, d_ex, d_zh, nullptr, nullptr, nullptr, 0);
        std::snprintf(what, sizeof what, "moe_experts M=%d device part (host experts skipped)", M);
        grade(what, out.data(), rg.data(), rg.size(), TOL_F16);
        if (M == 1) {  // the slot_rec shortcut must stand down when some experts are on the host
            run(1, d_ex, d_zh, nullptr, nullptr, d_rec, 0);
            grade("moe_experts M=1 slot_rec with host experts", out.data(), rg.data(), rg.size(), TOL_F16);
        }
        size_t host_pairs = 0;
        for (int i = 0; i < M * 16; ++i) host_pairs += on_host(pidx[i]);
        for (bool hi : {false, true}) {
            cpu.set_hi_activations(hi);
            cpu.reset_stats();
            cpu.submit(0, M, zf.data(), idx.data(), w.data(), nullptr, zc.data());
            cpu.wait();
            const CpuExpertStats s = cpu.stats();
            std::snprintf(what, sizeof what, "CpuExperts M=%d host part %s (%s)", M, hi ? "hi" : "q8", cpu.kernel_name());
            grade(what, zc.data(), rc.data(), rc.size(), hi ? TOL_I8_HI : TOL_I8);
            ++checks;
            // every host pair computed once, every device pair left to the GPU (use_pair = null asks for all of them)
            if (s.pairs != host_pairs || s.skipped_unresident != (size_t)M * 16 - host_pairs) {
                ++failures;
                std::printf("FAIL CpuExperts M=%d evaluated %llu and skipped %llu pairs, expected %zu and %zu\n", M, (unsigned long long)s.pairs,
                            (unsigned long long)s.skipped_unresident, host_pairs, (size_t)M * 16 - host_pairs);
            }
        }
        std::vector<float> sum((size_t)M * D);
        for (size_t i = 0; i < sum.size(); ++i) sum[i] = out[i] + zc[i];
        auto r = ref_out(M, all);
        std::snprintf(what, sizeof what, "moe_experts + CpuExperts M=%d combined", M);
        grade(what, sum.data(), r.data(), r.size(), TOL_F16);
    }
    skd::moe_has_cpu() = 0;

    for (void* p : {(void*)d_sec4, (void*)d_ex, (void*)d_rec, (void*)d_zh, (void*)d_oh, (void*)d_zf, (void*)d_w, (void*)d_out, (void*)d_idx, d_ws}) CHECK(hipFree(p));
}

int main(int argc, char** argv) {
    int nd = 0;
    CHECK(hipGetDeviceCount(&nd));
    hipDeviceProp_t prop{};
    if (nd == 1) CHECK(hipGetDeviceProperties(&prop, 0));
    if (nd != 1 || std::strncmp(prop.gcnArchName, "gfx12", 5) != 0) {
        std::fprintf(stderr, "isolate exactly one gfx12 device (the R9700) with ROCR_VISIBLE_DEVICES; %d visible%s%s\n", nd,
                     nd == 1 ? ", " : "", nd == 1 ? prop.gcnArchName : "");
        return 2;
    }
    setenv("STRATA_CPUEXP_PIN", "0", 0);  // leave the desktop's thread placement alone
    std::printf("device %s (%s)\n", prop.name, prop.gcnArchName);
    hipStream_t st;
    CHECK(hipStreamCreate(&st));
    std::mt19937 rng(0x4879'3431u);
    const char* tmp = argc > 1 ? argv[1] : getenv("TMPDIR") ? getenv("TMPDIR") : "/tmp";
    dense(st, rng);
    experts(st, rng, tmp);
    CHECK(hipStreamDestroy(st));
    std::printf("%d of %d checks passed\n", checks - failures, checks);
    return failures ? 1 : 0;
}
