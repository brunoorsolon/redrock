// Hy4-Flash attention and cache parity on one gfx12 device (issue #35).
// Runs the engine's own Runner::attention_layer and Runner::kv_grow_to on two synthetic layers, one sliding-window (64 heads)
// and one sparse (32 heads), with the buffers laid out and aliased as Runner::init does, and compares them with the scalar
// CPU reference in hy4_attention_reference.h, which holds the limits. Each layer is one continued conversation:
//   - chunks of 1 to 2,048 tokens, so every decode and prefill path reads state another path wrote;
//   - the 512-token window and its ring, and the start of sparse selection at 2,048 tokens, each crossed by a decode and a prefill chunk;
//   - growth from the first 16,384 positions to beyond 98,304, with every earlier row compared bit for bit;
//   - new conversations from position 0 over the old contents, for every kv_b_proj format and with the smaller planned chunk of 1,024.
// Checked per chunk: the layer's input, the new cache rows and pooled keys, the selected keys, the layer output after o_proj, and
// what the layer adds to the state `x` that the next layer reads. A cache that does not grow ends the run at once.
// Not covered: drafting (tree) kernels, the move of the cache to host memory, and picture positions.
// Synthetic weights only; no model file. Run with exactly one R9700 visible (ROCR_VISIBLE_DEVICES).
#include "hy4_attention_reference.h"
#include "hy4_graph.hip.h"

using namespace hy4;
using namespace hy4ref;

#define CHECK(call)                                                                                  \
    do {                                                                                             \
        const hipError_t e_ = (call);                                                                \
        if (e_ != hipSuccess) {                                                                      \
            std::fprintf(stderr, "%s:%d %s: %s\n", __FILE__, __LINE__, #call, hipGetErrorString(e_)); \
            std::exit(2);                                                                            \
        }                                                                                            \
    } while (0)

static int failures = 0, checks = 0;

static void grade(const char* layer, int p0, int T, const char* what, double got, double limit) {
    ++checks;
    const bool ok = got <= limit;
    failures += !ok;
    std::printf("%s %-6s %6d +%-4d %-10s %.2e (limit %.0e)\n", ok ? "ok  " : "FAIL", layer, p0, T, what, got, limit);
}
static void require(bool ok, const char* layer, int p0, int T, const std::string& what) {
    ++checks;
    if (ok) return;
    ++failures;
    std::printf("FAIL %-6s %6d +%-4d %s\n", layer, p0, T, what.c_str());
}

template <class T>
static std::vector<T> read(const T* device, size_t n) {
    std::vector<T> v(n);
    CHECK(hipMemcpy(v.data(), device, n * sizeof(T), hipMemcpyDeviceToHost));
    return v;
}
static std::vector<float> read_half(const __half* device, size_t n) {
    const std::vector<__half> h = read(device, n);
    std::vector<float> v(n);
    for (size_t i = 0; i < n; ++i) v[i] = __half2float(h[i]);
    return v;
}

// The two layers' tensors, placed in one buffer the way the runner finds them.
struct Model {
    GpuModel g;
    std::vector<uint8_t> trunk;

    void add(const std::string& name, int fmt, std::vector<int64_t> shape, const void* data, size_t bytes, size_t reserve = 0) {
        TInfo t;
        t.name = name, t.fmt = fmt, t.shape = std::move(shape), t.off = trunk.size(), t.bytes = bytes;
        trunk.resize((trunk.size() + std::max(bytes, reserve) + 255) & ~(size_t)255);
        std::memcpy(&trunk[t.off], data, bytes);
        g.man.T[name] = t;
    }
    void add(const std::string& name, const Matrix& m, size_t reserve = 0) { add(name, m.fmt, {m.rows, m.cols}, m.wire.data(), m.wire.size(), reserve); }
    void add(const std::string& name, const std::vector<float>& v) { add(name, FMT_F32, {(int64_t)v.size()}, v.data(), v.size() * 4); }

    static std::string layer(int il) { return "model.layers." + std::to_string(il); }

    explicit Model(const std::vector<Weights>& layers) {
        g.man.c.n_layers = (int)layers.size();
        for (size_t il = 0; il < layers.size(); ++il) {
            const Weights& w = layers[il];
            g.man.c.is_swa.push_back(!w.sparse);
            const std::string hc = layer((int)il) + ".hc_attn_layer.hc_pre.", a = layer((int)il) + ".self_attn.", x = a + "compressed_indexer.";
            add(hc + "hc_fn", w.mix);
            add(hc + "hc_scale", w.mix_scale);
            add(hc + "hc_base", w.mix_base);
            add(layer((int)il) + ".input_layernorm.weight", w.in_norm);
            add(a + "q_a_proj.weight", w.q_a);
            add(a + "q_a_layernorm.weight", w.q_a_norm);
            add(a + "q_b_proj.weight", w.q_b);
            add(a + "kv_a_proj_with_mqa.weight", w.kv_a);
            add(a + "kv_a_layernorm.weight", w.kv_a_norm);
            add(a + "kv_b_proj.weight", w.kv_b, weight_bytes(FMT_S8, w.kv_b.rows, w.kv_b.cols));
            add(a + "learnable_sink_param", w.sinks);
            add(a + "linear_gate.weight", w.gate);
            add(a + "o_proj.weight", w.o);
            add(a + "post_proj_norm.weight", w.post_norm);
            if (!w.sparse) continue;
            add(x + "token_key_projection.weight", w.idx_k);
            add(x + "token_key_norm.weight", w.idx_k_norm);
            add(x + "key_value_projection.weight", w.idx_v);
            add(x + "key_gate_projection.weight", w.idx_g);
            add(x + "intra_group_ape", w.idx_ape);
            add(x + "key_norm.weight", w.idx_pool_norm);
            add(x + "query_projection.weight", w.idx_q);
            add(x + "head_weight_projection.weight", w.idx_w);
        }
        CHECK(hipMalloc((void**)&g.d_trunk, trunk.size()));
        CHECK(hipMemcpy(g.d_trunk, trunk.data(), trunk.size(), hipMemcpyHostToDevice));
    }
    void set_kv_b(int il, const Matrix& m) {
        TInfo& t = g.man.T.at(layer(il) + ".self_attn.kv_b_proj.weight");
        t.fmt = m.fmt, t.bytes = m.wire.size();
        CHECK(hipMemcpy(g.d_trunk + t.off, m.wire.data(), m.wire.size(), hipMemcpyHostToDevice));
    }
};

// The part of Runner::init that attention needs: same sizes, same aliasing of the work arena.
static void allocate(Runner& r) {
    const int T = r.Tc;
    const size_t big = (size_t)T * 16384;
    CHECK(hipStreamCreate(&r.st));
    r.x = r.dalloc<float>((size_t)T * 4 * HIDDEN);
    r.pre = r.dalloc<float>(T * 4);
    r.post = r.dalloc<float>(T * 4);
    r.cur_h = r.dalloc<__half>((size_t)T * HIDDEN);
    r.ldS = (size_t)(r.max_ctx / 4 + 8);
    r.F3_dec = r.dalloc<float>((size_t)8 * 16384);
    r.work_arena = r.dalloc<uint8_t>(std::max(2 * big, (size_t)T * r.ldS) * sizeof(float));
    r.F1 = r.F3 = r.score = (float*)r.work_arena;
    r.F2 = r.ctx_ws = r.F1 + big;
    r.H1 = r.o_h = r.dalloc<__half>(big);
    r.qr_h = r.dalloc<__half>((size_t)T * Q_LORA);
    r.qa_h = r.dalloc<__half>((size_t)T * 64 * ROW);
    r.ring = ((WINDOW + T + 15) / 16) * 16;
    r.kv_alloc_pos = std::min(r.max_ctx, 16384);
    r.slots_sparse = ((r.kv_alloc_pos + 8 + 15) / 16) * 16;
    r.kcache.assign(r.c.n_layers, nullptr);
    r.ivg.assign(r.c.n_layers, nullptr);
    r.pooled.assign(r.c.n_layers, nullptr);
    const auto zeroed = [&](size_t n) {
        __half* p = r.dalloc<__half>(n);
        CHECK(hipMemset(p, 0, n * 2));
        return p;
    };
    for (int il = 0; il < r.c.n_layers; ++il) {
        r.kcache[il] = zeroed(mla_cache_bytes(r.c.is_swa[il] ? r.ring : r.slots_sparse) / 2);
        if (r.c.is_swa[il]) continue;
        r.ivg[il] = zeroed((size_t)(r.kv_alloc_pos + 8) * 2 * IDX);
        r.pooled[il] = zeroed((size_t)(r.kv_alloc_pos / 4 + 8) * IDX);
    }
    r.ik_f = r.dalloc<float>((size_t)T * IDX);
    r.iv_f = r.dalloc<float>((size_t)T * IDX);
    r.ig_f = r.dalloc<float>((size_t)T * IDX);
    r.ik_h = r.dalloc<__half>((size_t)T * IDX);
    r.iq_f = r.dalloc<float>((size_t)T * IDX_HEADS * IDX);
    r.iq_h = r.dalloc<__half>((size_t)T * IDX_HEADS * IDX);
    r.hw_f = r.dalloc<float>((size_t)T * IDX_HEADS);
    r.keys = r.dalloc<int32_t>((size_t)T * (r.index_topk + 8));
    r.nkeys = r.dalloc<int32_t>(T);
    r.wk_layer = r.dalloc<__half>((size_t)64 * NOPE * LATENT);
    r.wv_layer = r.dalloc<__half>((size_t)64 * HEAD * LATENT);
    for (int il = 0; il < r.c.n_layers; ++il) {  // Runner::tune_init: one launch for the three projections of the same input
        const std::string a = Model::layer(il) + ".self_attn.";
        const std::string names[3] = {a + "q_a_proj.weight", a + "kv_a_proj_with_mqa.weight", a + "linear_gate.weight"};
        const void* W[3];
        float* Y[3] = {r.F1, r.F1 + 8192, r.F3_dec};
        int N[3];
        for (int j = 0; j < 3; ++j) W[j] = r.tw(names[j]), N[j] = (int)r.ti(names[j]).rows();
        r.lm_attn.push_back(linear_multi_build(r.ti(names[0]).fmt, HIDDEN, 3, W, Y, N));
    }
}

struct Conversation {
    Runner& r;
    std::vector<Reference> ref;  // per layer
    std::mt19937 rng{7};
    std::vector<float> parts;    // 1,024 random states; a token's state is the sum of two, which gives distinct tokens cheaply
    int pos = 0;

    Conversation(Runner& r_, const std::vector<Weights>& layers) : r(r_) {
        for (const Weights& w : layers) ref.emplace_back(w);
        std::normal_distribution<float> normal;
        parts.resize((size_t)1024 * 4 * HIDDEN);
        for (float& v : parts) v = normal(rng);
    }

    void restart() {
        pos = 0;
        for (Reference& l : ref) l.truncate(0);
    }

    // forward_chunk grows the cache before a chunk; every row already written must survive unchanged
    void grow(int T) {
        const int need = pos + T + 16, before = r.kv_alloc_pos;
        if (need <= before) return;
        const auto held = [&](int il) {
            std::vector<__half> v = read(r.kcache[il], (size_t)pos * ROW);
            for (const std::vector<__half>& more : {read(r.ivg[il], (size_t)pos * 2 * IDX), read(r.pooled[il], (size_t)(pos / POOL) * IDX)}) v.insert(v.end(), more.begin(), more.end());
            return v;
        };
        std::vector<std::vector<__half>> old(ref.size());
        for (size_t il = 0; il < ref.size(); ++il)
            if (ref[il].L.sparse) old[il] = held((int)il);
        r.kv_grow_to(need);
        if (r.kv_is_host || r.kv_alloc_pos < need) {  // the next kernels write by position without a bounds check
            std::printf("FAIL sparse %6d +%-4d the cache did not grow in GPU memory: %d positions of %d; stopped\n", pos, T, r.kv_alloc_pos, need);
            std::exit(1);
        }
        for (size_t il = 0; il < ref.size(); ++il) {
            if (!ref[il].L.sparse) continue;
            const std::vector<__half> now = held((int)il);
            require(!std::memcmp(now.data(), old[il].data(), now.size() * 2), "sparse", pos, T, "rows changed while the cache grew");
        }
        std::printf("     sparse %6d       grew from %d to %d positions\n", pos, before, r.kv_alloc_pos);
    }

    void chunk(int T) {
        grow(T);
        std::vector<float> x((size_t)T * 4 * HIDDEN);
        std::vector<int> a(T), b(T);
        for (int t = 0; t < T; ++t) a[t] = rng() % 512, b[t] = 512 + rng() % 512;
        parallel_for(T, [&](int t) {
            const float *u = &parts[(size_t)a[t] * 4 * HIDDEN], *v = &parts[(size_t)b[t] * 4 * HIDDEN];
            for (int i = 0; i < 4 * HIDDEN; ++i) x[(size_t)t * 4 * HIDDEN + i] = u[i] + v[i];
        });
        std::vector<int> sample;
        for (int t = 0; t < T; ++t) {
            const int p = pos + t;
            if (T <= 9 || t < 2 || t >= T - 2 || t == T / 3 || p == 511 || p == 512 || p == 2047 || p == 2048 || p == 16383 || p == 16384) sample.push_back(t);
        }
        for (size_t il = 0; il < ref.size(); ++il) layer((int)il, T, x, sample);
        pos += T;
    }

    void layer(int il, int T, const std::vector<float>& x, const std::vector<int>& sample) {
        Reference& R = ref[il];
        const bool sparse = R.L.sparse;
        const char* name = sparse ? "sparse" : "window";
        CHECK(hipMemcpy(r.x, x.data(), x.size() * 4, hipMemcpyHostToDevice));
        r.attention_layer(il, pos, T);
        CHECK(hipGetLastError());
        CHECK(hipStreamSynchronize(r.st));
        const std::vector<float> cur = read_half(r.cur_h, (size_t)T * HIDDEN), out = read(r.F1, (size_t)T * HIDDEN);
        const std::vector<float> after = read(r.x, (size_t)T * STATE);
        R.append(cur.data(), T);

        std::vector<Reference::Input> in(T);
        std::vector<double> in_err(T);
        parallel_for(T, [&](int t) {
            in[t] = R.input(&x[(size_t)t * STATE]);
            in_err[t] = rel_l2(&cur[(size_t)t * HIDDEN], in[t].cur.data(), HIDDEN);
        });
        grade(name, pos, T, "input", *std::max_element(in_err.begin(), in_err.end()), TOL_ROW);

        double latent = 0, place = 0, pool = 0, pool_place = 0;
        std::vector<float> rows;
        if (sparse) rows = read_half(r.kcache[il] + (size_t)pos * ROW, (size_t)T * ROW);
        const std::vector<float> ring = sparse ? std::vector<float>() : read_half(r.kcache[il], (size_t)r.ring * ROW);
        for (int t = 0; t < T; ++t) {
            const float *got = sparse ? &rows[(size_t)t * ROW] : &ring[(size_t)((pos + t) % r.ring) * ROW], *want = &R.rows[(size_t)(pos + t) * ROW];
            latent = std::max(latent, rel_l2(got, want, LATENT));
            place = std::max(place, rel_l2(got + LATENT, want + LATENT, ROPE));
        }
        grade(name, pos, T, "cache", latent, TOL_ROW);
        grade(name, pos, T, "positions", place, TOL_PLACE);
        const int g0 = pos / POOL, g1 = (pos + T) / POOL;
        if (sparse && g1 > g0) {
            const std::vector<float> got = read_half(r.pooled[il] + (size_t)g0 * IDX, (size_t)(g1 - g0) * IDX);
            for (int g = g0; g < g1; ++g) {
                const float *a = &got[(size_t)(g - g0) * IDX], *b = &R.pools[(size_t)g * IDX];
                pool = std::max(pool, rel_l2(a, b, IDX - ROPE));
                pool_place = std::max(pool_place, rel_l2(a + IDX - ROPE, b + IDX - ROPE, ROPE));
            }
            grade(name, pos, T, "pools", pool, TOL_ROW);
            grade(name, pos, T, "pool pos.", pool_place, TOL_PLACE);
        }

        std::vector<int32_t> keys, nkeys;
        require(r.last_use_list == (sparse && pos + T > TOP_K), name, pos, T, "sparse selection started at the wrong length");
        if (r.last_use_list) keys = read(r.keys, (size_t)T * r.index_topk), nkeys = read(r.nkeys, T);
        std::vector<double> err(sample.size()), added_err(sample.size());
        std::vector<std::string> judged(sample.size());
        parallel_for((int)sample.size(), [&](int i) {
            const int t = sample[i], p = pos + t;
            const float* c = &cur[(size_t)t * HIDDEN];
            std::vector<int> k;
            if (!r.last_use_list) k = R.select(c, p);
            else if (nkeys[t] < 1 || nkeys[t] > r.index_topk) judged[i] = "has " + std::to_string(nkeys[t]) + " keys";
            else {
                k.assign(&keys[(size_t)t * r.index_topk], &keys[(size_t)t * r.index_topk] + nkeys[t]);
                judged[i] = R.judge_selection(c, p, k);
            }
            err[i] = added_err[i] = INFINITY;
            if (!judged[i].empty()) return;
            const std::vector<double> want = R.output(c, p, k);
            err[i] = rel_l2(&out[(size_t)t * HIDDEN], want.data(), HIDDEN);
            std::vector<double> added(STATE);
            for (int j = 0; j < STATE; ++j) added[j] = (double)after[(size_t)t * STATE + j] - x[(size_t)t * STATE + j];
            added_err[i] = rel_l2(added.data(), R.update(want, in[t].post).data(), STATE);
        });
        for (size_t i = 0; i < sample.size(); ++i)
            require(judged[i].empty(), name, pos, T, "the selection at position " + std::to_string(pos + sample[i]) + " " + judged[i]);
        grade(name, pos, T, "output", *std::max_element(err.begin(), err.end()), TOL_OUT);
        grade(name, pos, T, "added", *std::max_element(added_err.begin(), added_err.end()), TOL_OUT);
    }
};

int main() {
    int nd = 0;
    CHECK(hipGetDeviceCount(&nd));
    hipDeviceProp_t prop{};
    if (nd == 1) CHECK(hipGetDeviceProperties(&prop, 0));
    if (nd != 1 || std::strncmp(prop.gcnArchName, "gfx12", 5) != 0) {
        std::fprintf(stderr, "isolate exactly one gfx12 device (the R9700) with ROCR_VISIBLE_DEVICES; %d visible%s%s\n", nd, nd == 1 ? ", " : "", nd == 1 ? prop.gcnArchName : "");
        return 2;
    }
    std::printf("device %s (%s)\n", prop.name, prop.gcnArchName);
    std::mt19937 rng(0x4879'3435u);
    std::vector<Weights> layers;
    layers.reserve(2);
    layers.emplace_back(rng, false, FMT_S4, FMT_S5);
    layers.emplace_back(rng, true, FMT_S4, FMT_S5);
    Model model(layers);
    Runner r(model.g, 7 * 16384, 2048);
    allocate(r);
    Conversation talk(r, layers);

    for (int T : {1, 3, 9, 255, 1024, 700, 8, 5, 40, 1, 1, 1, 1, 1}) talk.chunk(T);  // to 2,050: every path, then one by one into selection
    while (talk.pos + 2048 + 4 < 16384) talk.chunk(2048);
    talk.chunk(16384 - 4 - talk.pos);  // the engine keeps 16 positions spare, so this chunk already makes the cache grow
    for (int T : {8, 1, 17, 2}) talk.chunk(T);
    while (talk.pos < 98304) talk.chunk(2048);
    for (int T : {1, 1, 8, 9, 1}) talk.chunk(T);

    Runner small(model.g, 16384, 1024);  // a ring of 1,536 slots, and no FP16 copy of the projection weights
    allocate(small);
    Conversation again(small, layers);
    for (int fmt : {FMT_S2, FMT_S3, FMT_S4, FMT_S5, FMT_S6, FMT_S8}) {
        for (int il = 0; il < 2; ++il) {
            layers[il].kv_b.fill(rng, fmt, layers[il].kv_b.rows, LATENT, 1 / std::sqrt((double)NOPE));
            model.set_kv_b(il, layers[il].kv_b);
        }
        std::printf("     two conversations from position 0, kv_b_proj S%d\n", fmt);
        again.restart();  // decode chunks across 512 (full window), 1,536 (ring wraps) and 2,048 (selection starts)
        for (int T : {505, 8, 1, 1018, 8, 505, 6, 1, 2, 4, 33}) again.chunk(T);
        again.restart();  // a prefill chunk across 2,048
        for (int T : {1000, 1000, 100, 8, 1}) again.chunk(T);
    }
    std::printf("%d of %d checks passed\n", checks - failures, checks);
    return failures ? 1 : 0;
}
