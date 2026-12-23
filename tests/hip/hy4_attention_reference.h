// Scalar CPU reference of one Hy4-Flash attention layer (issue #35), for tests/hip/hy4_attention.cpp.
// The arithmetic follows llama.cpp's implementation (src/models/hy-v4-flash.cpp build_hc_pre, build_attention, build_pool_select and build_hc_post at
// 37ef73b56d010c3ea5de411e6bd9b02542ca9cb9, the control of issue #32), not the kernels under test. It keeps every past
// token, so it has no ring, no reservation and no chunks: those exist only in the engine.
// Weights come from S_K wire bytes through strata::quant::sk::dequant_sk_row. Accumulation is in double.
#pragma once
#include "strata/quant/sk_codecs.hpp"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <numeric>
#include <random>
#include <string>
#include <thread>
#include <vector>

namespace hy4ref {

constexpr int HIDDEN = 3072, Q_LORA = 1024, LATENT = 512, ROPE = 64, ROW = LATENT + ROPE, NOPE = 192, HEAD = 256;
constexpr int WINDOW = 512, POOL = 4, TOP_K = 2048, IDX_HEADS = 16, IDX = 128;
constexpr int STREAMS = 4, STATE = STREAMS * HIDDEN;  // a token's state between layers: four residual streams
constexpr double EPS = 1e-5f, GATE_EPS = 1e-6f, GATE_SCALE = 2;  // from the model file's metadata

// Limits, fixed before any GPU result. hy4_attention_reference_test.cpp imitates the engine's FP16 storage and FP32 angles
// (Rounding::device), near the start and beyond position 98,304, and requires at least 2x room below each limit.
constexpr double TOL_ROW = 2e-3;     // the part of cache rows and pooled keys that is not rotated, relative L2 per token
constexpr double TOL_PLACE = 2e-2;   // their rotated part: an FP32 angle loses precision as the position grows
constexpr double TOL_OUT = 1e-2;     // layer output after o_proj, and what the layer adds to the state the next one reads, relative L2 per token
constexpr double TOL_SCORE = 1e-2;   // a pool may be picked instead of another only this close to the threshold, relative to the largest score

template <class F>
void parallel_for(int n, F f) {
    const int nt = std::max(1u, std::min(12u, std::thread::hardware_concurrency()));
    std::vector<std::thread> th;
    for (int t = 0; t < nt; ++t)
        th.emplace_back([&, t] {
            for (int i = t; i < n; i += nt) f(i);
        });
    for (auto& x : th) x.join();
}

template <class A, class B>
double dot(const A* a, const B* b, int n) {
    double s[8] = {};
    for (int i = 0; i < n; i += 8)
        for (int j = 0; j < 8; ++j) s[j] += (double)a[i + j] * (double)b[i + j];
    return ((s[0] + s[1]) + (s[2] + s[3])) + ((s[4] + s[5]) + (s[6] + s[7]));
}

struct Matrix {
    int fmt = 0, rows = 0, cols = 0;  // fmt: S_K code, or 100 for [rows f32 scales][rows x cols int8]
    std::vector<uint8_t> wire;        // what the engine reads
    std::vector<float> w;             // the same weights for the reference

    void fill(std::mt19937& rng, int fmt_, int rows_, int cols_, double rms) {
        fmt = fmt_, rows = rows_, cols = cols_;
        w.resize((size_t)rows * cols);
        std::uniform_int_distribution<int> byte(0, 255), scale(128, 255), s8(-127, 127);
        if (fmt == 100) {
            wire.resize((size_t)rows * 4 + w.size());
            for (int r = 0; r < rows; ++r) {
                const float s = (float)(rms / 73.3);
                std::memcpy(&wire[(size_t)r * 4], &s, 4);
                for (int c = 0; c < cols; ++c) {
                    const int8_t q = (int8_t)s8(rng);
                    wire[(size_t)rows * 4 + (size_t)r * cols + c] = (uint8_t)q;
                    w[(size_t)r * cols + c] = s * q;
                }
            }
            return;
        }
        const int sb = fmt == 2 ? 70 : fmt == 3 ? 102 : fmt == 4 ? 134 : fmt == 5 ? 166 : fmt == 6 ? 198 : 262;
        const double levels = 1 << fmt, level_rms = fmt == 8 ? 73.3 : std::sqrt((levels * levels - 1) / 12);
        const _Float16 d = (_Float16)(rms / (level_rms * 0.751));
        const size_t row_bytes = (size_t)(cols / 256) * sb;
        wire.resize(rows * row_bytes);
        for (size_t b = 0; b < wire.size(); b += sb) {
            std::memcpy(&wire[b], &d, 2);
            for (int g = 0; g < 4; ++g) wire[b + 2 + g] = (uint8_t)scale(rng);
            for (int i = 6; i < sb; ++i) wire[b + i] = (uint8_t)(fmt == 8 ? s8(rng) : byte(rng));
        }
        for (int r = 0; r < rows; ++r)
            strata::quant::sk::dequant_sk_row(&wire[r * row_bytes], (strata::quant::sk::SkCode)fmt, &w[(size_t)r * cols], cols);
    }
    template <class T>
    std::vector<double> mul(const T* x) const {
        std::vector<double> y(rows);
        for (int r = 0; r < rows; ++r) y[r] = dot(&w[(size_t)r * cols], x, cols);
        return y;
    }
};

inline std::vector<float> random_vector(std::mt19937& rng, size_t n, float lo, float hi) {
    std::uniform_real_distribution<float> u(lo, hi);
    std::vector<float> v(n);
    for (float& x : v) x = u(rng);
    return v;
}

struct Weights {
    bool sparse;
    int heads;
    double theta;
    Matrix q_a, q_b, kv_a, kv_b, gate, o;
    std::vector<float> mix, mix_base, mix_scale{0.8f, 1.25f}, in_norm, post_norm;  // read and write gates of the streams, norms around the layer
    std::vector<float> q_a_norm, kv_a_norm, sinks;
    Matrix idx_k, idx_v, idx_g, idx_q, idx_w;  // sparse layers only
    std::vector<float> idx_k_norm, idx_ape, idx_pool_norm;

    // Scales give attention scores a spread of about 2, so a few dozen keys carry a query and a wrong key shows.
    Weights(std::mt19937& rng, bool sparse_, int fmt, int kv_b_fmt) : sparse(sparse_), heads(sparse_ ? 32 : 64), theta(sparse_ ? 1e7 : 1e4) {
        q_a.fill(rng, fmt, Q_LORA, HIDDEN, 1 / std::sqrt((double)HIDDEN));
        q_b.fill(rng, fmt, heads * HEAD, Q_LORA, 1.3 / std::sqrt((double)Q_LORA));
        kv_a.fill(rng, fmt, ROW, HIDDEN, 1 / std::sqrt((double)HIDDEN));
        kv_b.fill(rng, kv_b_fmt, heads * (NOPE + HEAD), LATENT, 1 / std::sqrt((double)NOPE));
        gate.fill(rng, fmt, heads * HEAD, HIDDEN, 1 / std::sqrt((double)HIDDEN));
        o.fill(rng, fmt, HIDDEN, heads * HEAD, 1 / std::sqrt((double)heads * HEAD));
        mix = random_vector(rng, (size_t)2 * STREAMS * STATE, -1 / std::sqrt((float)STATE), 1 / std::sqrt((float)STATE));
        mix_base = random_vector(rng, 2 * STREAMS, -1.f, 1.f);
        in_norm = random_vector(rng, HIDDEN, 0.5f, 1.5f);
        post_norm = random_vector(rng, HIDDEN, 0.5f, 1.5f);
        q_a_norm = random_vector(rng, Q_LORA, 0.5f, 1.5f);
        kv_a_norm = random_vector(rng, LATENT, 0.5f, 1.5f);
        sinks = random_vector(rng, heads, 6.f, 10.f);
        if (!sparse) return;
        idx_k.fill(rng, fmt, IDX, HIDDEN, 1 / std::sqrt((double)HIDDEN));
        idx_v.fill(rng, 100, IDX, IDX, 1 / std::sqrt((double)IDX));
        idx_g.fill(rng, 100, IDX, IDX, 1 / std::sqrt((double)IDX));
        idx_q.fill(rng, fmt, IDX_HEADS * IDX, Q_LORA, 1 / std::sqrt((double)Q_LORA));
        idx_w.fill(rng, fmt, IDX_HEADS, HIDDEN, 1 / std::sqrt((double)HIDDEN));
        idx_k_norm = random_vector(rng, IDX, 0.5f, 1.5f);
        idx_ape = random_vector(rng, POOL * IDX, -1.f, 1.f);
        idx_pool_norm = random_vector(rng, IDX, 0.5f, 1.5f);
    }
};

enum class Rounding { exact, device };

// Deliberate mistakes for the self-test: each must exceed the limits.
struct Mistake {
    int window = 0, top_pools = 0, query_pos = 0, pool_pos = 0, lost_below = 0;
    bool no_sink = false, no_own_pool = false, no_ape = false, no_gate = false, wrong_scale = false, no_post_norm = false, swapped_gates = false;
};

struct Reference {
    const Weights& L;
    Rounding rounding = Rounding::exact;
    Mistake bad;
    int origin = 0, spread = 1;      // self-test only: token p is rotated as if at origin + p * spread
    int n = 0;                       // tokens held
    std::vector<float> rows;         // [n][576] normed latent | rotated position part
    std::vector<float> iv, ig;       // [n][128]
    std::vector<float> pools;        // [n / 4][128]

    explicit Reference(const Weights& w) : L(w) {}

    double r(double x) const { return rounding == Rounding::device ? (double)(_Float16)(float)x : x; }

    void rope(double* x, int p) const {
        const int pos = origin + p * spread;
        for (int i = 0; i < ROPE / 2; ++i) {
            double angle = pos * std::pow(L.theta, -2.0 * i / ROPE);
            if (rounding == Rounding::device)  // with a power that is off by one unit in the last place
                angle = (float)pos * (1.0f / std::nextafter(std::pow((float)L.theta, (float)(2 * i) / (float)ROPE), INFINITY));
            const double s = std::sin(angle), c = std::cos(angle), a = x[2 * i], b = x[2 * i + 1];
            x[2 * i] = a * c - b * s;
            x[2 * i + 1] = a * s + b * c;
        }
    }
    static void rms_norm(double* x, const float* weight, int len) {
        const double inv = 1 / std::sqrt(dot(x, x, len) / len + EPS);
        for (int i = 0; i < len; ++i) x[i] *= inv * weight[i];
    }

    void truncate(int length) {
        n = length;
        rows.resize((size_t)n * ROW);
        iv.resize((size_t)n * IDX * L.sparse);
        ig.resize(iv.size());
        pools.resize((size_t)(n / POOL) * IDX * L.sparse);
    }

    // what the layer reads from a token's state x [4][3072] after input_layernorm, and how much of its output each stream gets
    struct Input {
        std::vector<double> cur;
        double post[STREAMS];
    };
    Input input(const float* x) const {
        const double inv = 1 / std::sqrt(dot(x, x, STATE) / STATE + EPS);
        double gate[2 * STREAMS];
        for (int i = 0; i < 2 * STREAMS; ++i)
            gate[i] = 1 / (1 + std::exp(-(dot(&L.mix[(size_t)i * STATE], x, STATE) * inv * L.mix_scale[i / STREAMS] + L.mix_base[i])));
        Input in{std::vector<double>(HIDDEN), {}};
        for (int s = 0; s < STREAMS; ++s) {
            for (int i = 0; i < HIDDEN; ++i) in.cur[i] += (gate[s] + GATE_EPS) * x[s * HIDDEN + i];
            in.post[s] = GATE_SCALE * gate[bad.swapped_gates ? s : STREAMS + s] + GATE_EPS;
        }
        rms_norm(in.cur.data(), L.in_norm.data(), HIDDEN);
        for (double& v : in.cur) v = r(v);
        return in;
    }

    // what the layer adds to the token's state, from its output after o_proj
    std::vector<double> update(std::vector<double> out, const double* post) const {
        if (!bad.no_post_norm) rms_norm(out.data(), L.post_norm.data(), HIDDEN);
        std::vector<double> u(STATE);
        for (int i = 0; i < STATE; ++i) u[i] = out[i % HIDDEN] * post[i / HIDDEN];
        return u;
    }

    // cur: [T][3072] activations after input_layernorm, at positions n .. n + T - 1
    void append(const float* cur, int T) {
        const int p0 = n;
        truncate(n + T);
        parallel_for(T, [&](int t) {
            const float* x = cur + (size_t)t * HIDDEN;
            std::vector<double> k = L.kv_a.mul(x);
            rms_norm(k.data(), L.kv_a_norm.data(), LATENT);
            rope(&k[LATENT], p0 + t);
            for (int i = 0; i < ROW; ++i) rows[(size_t)(p0 + t) * ROW + i] = (float)r(k[i]);
            if (!L.sparse) return;
            std::vector<double> ik = L.idx_k.mul(x);
            rms_norm(ik.data(), L.idx_k_norm.data(), IDX);
            for (double& v : ik) v = r(v);
            const std::vector<double> v = L.idx_v.mul(ik.data()), g = L.idx_g.mul(ik.data());
            for (int i = 0; i < IDX; ++i) {
                iv[(size_t)(p0 + t) * IDX + i] = (float)r(v[i]);
                ig[(size_t)(p0 + t) * IDX + i] = (float)r(g[i]);
            }
        });
        if (!L.sparse) return;
        const int first = p0 / POOL;
        parallel_for(n / POOL - first, [&](int j) {
            const int g = first + j;
            std::vector<double> p(IDX);
            for (int i = 0; i < IDX; ++i) {
                double sum = 0, value = 0;
                for (int m = 0; m < POOL; ++m) {
                    const size_t at = (size_t)(g * POOL + m) * IDX + i;
                    const double e = std::exp((double)ig[at] + (bad.no_ape ? 0 : L.idx_ape[m * IDX + i]));
                    sum += e;
                    value += e * iv[at];
                }
                p[i] = value / sum;
            }
            rms_norm(p.data(), L.idx_pool_norm.data(), IDX);
            rope(&p[IDX - ROPE], g * POOL + bad.pool_pos);
            for (int i = 0; i < IDX; ++i) pools[(size_t)g * IDX + i] = (float)r(p[i]);
        });
    }

    std::vector<double> query_residual(const float* cur) const {
        std::vector<double> q = L.q_a.mul(cur);
        rms_norm(q.data(), L.q_a_norm.data(), Q_LORA);
        for (double& v : q) v = r(v);
        return q;
    }

    // scores of the finished pools before the token's own one
    std::vector<double> scores(const float* cur, int pos) const {
        std::vector<double> q = L.idx_q.mul(query_residual(cur).data()), s(pos / POOL);
        const std::vector<double> weight = L.idx_w.mul(cur);
        for (int h = 0; h < IDX_HEADS; ++h) rope(&q[h * IDX + IDX - ROPE], pos);
        for (double& v : q) v = r(v);
        for (size_t g = 0; g < s.size(); ++g)
            for (int h = 0; h < IDX_HEADS; ++h)
                s[g] += std::max(0.0, dot(&q[h * IDX], &pools[g * IDX], IDX)) * weight[h] / std::sqrt((double)IDX * IDX_HEADS);
        return s;
    }

    // positions a token attends to, ascending
    std::vector<int> select(const float* cur, int pos) const {
        std::vector<int> keys;
        const int own = pos / POOL, top = TOP_K / POOL - 1 + bad.top_pools;
        if (!L.sparse) {
            keys.resize(std::min(pos + 1, WINDOW + bad.window));
            std::iota(keys.begin(), keys.end(), pos + 1 - (int)keys.size());
            return keys;
        }
        std::vector<int> pick(own);
        std::iota(pick.begin(), pick.end(), 0);
        if (own > top) {
            const std::vector<double> s = scores(cur, pos);
            std::nth_element(pick.begin(), pick.begin() + top, pick.end(), [&](int a, int b) { return s[a] != s[b] ? s[a] > s[b] : a < b; });
            pick.resize(top);
            std::sort(pick.begin(), pick.end());
        }
        for (int g : pick)
            for (int m = 0; m < POOL; ++m) keys.push_back(g * POOL + m);
        for (int p = own * POOL; p <= pos; ++p)
            if (!bad.no_own_pool || p == pos) keys.push_back(p);
        return keys;
    }

    // "" when `keys` is what select() returns, or differs only by pools whose scores are within TOL_SCORE of the threshold
    // *gap: how far past the threshold the worst swapped pool was, relative to the largest score
    std::string judge_selection(const float* cur, int pos, std::vector<int> keys, double* gap = nullptr) const {
        std::sort(keys.begin(), keys.end());
        const std::vector<int> want = select(cur, pos);
        if (keys == want) return "";
        if (keys.size() != want.size()) return "has " + std::to_string(keys.size()) + " keys, expected " + std::to_string(want.size());
        const int own = pos / POOL;
        std::vector<char> in(own, 0);
        for (size_t i = 0; i < keys.size(); ++i) {
            const int k = keys[i], tail = pos - own * POOL + 1, at = (int)i - ((int)keys.size() - tail);
            if (at >= 0 ? k != own * POOL + at : (k < 0 || k / POOL >= own || k != keys[i / POOL * POOL] / POOL * POOL + (int)(i % POOL)))
                return "holds position " + std::to_string(k) + " outside a whole earlier pool or its own one";
            if (at < 0) {
                if (i % POOL == 0 && in[k / POOL]) return "holds pool " + std::to_string(k / POOL) + " twice";
                in[k / POOL] = 1;
            }
        }
        const std::vector<double> s = scores(cur, pos);
        double top = 0, lowest_in = INFINITY, highest_out = -INFINITY;
        for (int g = 0; g < own; ++g) {
            top = std::max(top, std::fabs(s[g]));
            if (in[g]) lowest_in = std::min(lowest_in, s[g]);
            else highest_out = std::max(highest_out, s[g]);
        }
        if (gap) *gap = (highest_out - lowest_in) / top;
        return highest_out - lowest_in <= TOL_SCORE * top ? "" : "leaves out a pool scoring " + std::to_string(highest_out) + " for one scoring " + std::to_string(lowest_in);
    }

    // layer output after o_proj, before the post norm, attending to `keys`
    std::vector<double> output(const float* cur, int pos, const std::vector<int>& keys) const {
        const std::vector<double> q = L.q_b.mul(query_residual(cur).data()), gate = L.gate.mul(cur);
        const double scale = 1 / std::sqrt((double)(bad.wrong_scale ? ROW : HEAD));
        std::vector<double> value(L.heads * HEAD);
        for (int h = 0; h < L.heads; ++h) {
            const float* k_b = &L.kv_b.w[(size_t)h * (NOPE + HEAD) * LATENT];
            double qa[ROW] = {}, ctx[LATENT] = {};
            for (int i = 0; i < NOPE; ++i)
                for (int c = 0; c < LATENT; ++c) qa[c] += q[h * HEAD + i] * k_b[i * LATENT + c];
            std::copy_n(&q[h * HEAD + NOPE], ROPE, qa + LATENT);
            rope(qa + LATENT, pos + bad.query_pos);
            for (double& v : qa) v = r(v);
            std::vector<double> p(keys.size());
            double top = bad.no_sink ? -INFINITY : L.sinks[h];
            for (size_t i = 0; i < keys.size(); ++i)
                top = std::max(top, p[i] = keys[i] < bad.lost_below ? 0 : dot(qa, &rows[(size_t)keys[i] * ROW], ROW) * scale);
            double sum = bad.no_sink ? 0 : std::exp(L.sinks[h] - top);
            for (double& v : p) sum += v = std::exp(v - top);
            for (size_t i = 0; i < keys.size(); ++i) {
                if (keys[i] < bad.lost_below) continue;
                const float* v = &rows[(size_t)keys[i] * ROW];
                const double w = r(p[i]) / sum;
                for (int c = 0; c < LATENT; ++c) ctx[c] += w * v[c];
            }
            for (double& v : ctx) v = r(v);
            for (int j = 0; j < HEAD; ++j) {
                const int at = h * HEAD + j;
                value[at] = r(dot(k_b + (size_t)(NOPE + j) * LATENT, ctx, LATENT) * (bad.no_gate ? 1 : 1 / (1 + std::exp(-gate[at]))));
            }
        }
        return L.o.mul(value.data());
    }
};

template <class A, class B>
double rel_l2(const A* got, const B* want, int n) {
    double e = 0, w = 0;
    for (int i = 0; i < n; ++i) {
        const double d = (double)got[i] - (double)want[i];
        e += d * d;
        w += (double)want[i] * (double)want[i];
    }
    return w > 0 && std::isfinite(e) ? std::sqrt(e / w) : INFINITY;
}

}  // namespace hy4ref
