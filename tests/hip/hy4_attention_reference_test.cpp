// Self-test of the limits in hy4_attention_reference.h; needs no GPU.
// 1. The rounding the engine cannot avoid (FP16 storage, FP32 angles) stays at least 2x below every limit.
// 2. Each deliberate mistake exceeds the output limit on at least one of the queries.
#include "hy4_attention_reference.h"

#include <cstdio>

using namespace hy4ref;

int main() {
    int failures = 0;
    std::mt19937 rng(35);
    std::normal_distribution<float> normal;
    const auto line = [&](bool ok, const char* layer, const char* what, double got, const char* rule, double limit) {
        failures += !ok;
        std::printf("%s %-7s %-34s %.2e (%s %.0e)\n", ok ? "ok  " : "FAIL", layer, what, got, rule, limit);
    };
    for (bool sparse : {false, true}) {
        const char* layer = sparse ? "sparse" : "window";
        const Weights w(rng, sparse, 4, 5);
        const int N = 3200;
        std::vector<float> cur((size_t)N * HIDDEN);
        for (float& x : cur) x = (float)(_Float16)normal(rng);
        Reference exact(w), device(w);
        device.rounding = Rounding::device;
        exact.append(cur.data(), N);
        device.append(cur.data(), N);

        std::vector<int> positions = {0, 3, 510, 511, 512, 513, 1500, 2047, 2048, 2051, 2600, 2999, 3000, 3197, 3198, 3199};
        const int nq = (int)positions.size();
        const auto at = [&](int i) { return &cur[(size_t)positions[i] * HIDDEN]; };
        std::vector<std::vector<double>> want(nq);
        std::vector<double> err(nq);
        parallel_for(nq, [&](int i) { want[i] = exact.output(at(i), positions[i], exact.select(at(i), positions[i])); });

        double row = 0, pool = 0;
        for (int t = 0; t < N; ++t) row = std::max(row, rel_l2(&device.rows[(size_t)t * ROW], &exact.rows[(size_t)t * ROW], ROW));
        for (int g = 0; g < N / POOL && sparse; ++g) pool = std::max(pool, rel_l2(&device.pools[(size_t)g * IDX], &exact.pools[(size_t)g * IDX], IDX));
        line(row <= TOL_ROW / 2, layer, "rounding: cache rows", row, "at most", TOL_ROW / 2);
        if (sparse) line(pool <= TOL_ROW / 2, layer, "rounding: pooled keys", pool, "at most", TOL_ROW / 2);

        std::vector<std::string> judged(nq);
        parallel_for(nq, [&](int i) {
            const std::vector<int> keys = device.select(at(i), positions[i]);
            judged[i] = exact.judge_selection(at(i), positions[i], keys);
            err[i] = rel_l2(device.output(at(i), positions[i], keys).data(), exact.output(at(i), positions[i], keys).data(), HIDDEN);
        });
        for (int i = 0; i < nq; ++i)
            if (!judged[i].empty()) ++failures, std::printf("FAIL %s rounding: selection at %d %s\n", layer, positions[i], judged[i].c_str());
        const double out = *std::max_element(err.begin(), err.end());
        line(out <= TOL_OUT / 2, layer, "rounding: layer output", out, "at most", TOL_OUT / 2);

        // The rounding of the angle grows with the position, so check it where long contexts end.
        double far = 0;
        for (int pos : {98305, 131071}) {
            std::vector<double> a(ROPE), b(ROPE);
            for (int i = 0; i < ROPE; ++i) a[i] = b[i] = normal(rng);
            exact.rope(a.data(), pos);
            device.rope(b.data(), pos);
            far = std::max(far, rel_l2(b.data(), a.data(), ROPE));
        }
        line(far <= TOL_ROW * 5, layer, "rounding: position part at 131071", far, "at most", TOL_ROW * 5);

        struct Case { const char* name; Mistake m; bool sparse_only, window_only; };
        std::vector<Case> cases(12);
        cases[0] = {"mistake: window one longer", {}, false, true}, cases[0].m.window = 1;
        cases[1] = {"mistake: window one shorter", {}, false, true}, cases[1].m.window = -1;
        cases[2] = {"mistake: one pool too few", {}, true, false}, cases[2].m.top_pools = -1;
        cases[3] = {"mistake: query position off by one", {}, false, false}, cases[3].m.query_pos = 1;
        cases[4] = {"mistake: pool position off by one", {}, true, false}, cases[4].m.pool_pos = 1;
        cases[5] = {"mistake: first 2700 rows lost", {}, false, false}, cases[5].m.lost_below = 2700;
        cases[6] = {"mistake: no sink", {}, false, false}, cases[6].m.no_sink = true;
        cases[7] = {"mistake: own pool dropped", {}, true, false}, cases[7].m.no_own_pool = true;
        cases[8] = {"mistake: no pool position bias", {}, true, false}, cases[8].m.no_ape = true;
        cases[9] = {"mistake: no output gate", {}, false, false}, cases[9].m.no_gate = true;
        cases[10] = {"mistake: scores over sqrt(576)", {}, false, false}, cases[10].m.wrong_scale = true;
        cases[11] = {"no mistake", {}, false, false};
        for (const Case& c : cases) {
            if (sparse ? c.window_only : c.sparse_only) continue;
            Reference wrong(w);
            wrong.bad = c.m;
            wrong.append(cur.data(), N);
            parallel_for(nq, [&](int i) { err[i] = rel_l2(wrong.output(at(i), positions[i], wrong.select(at(i), positions[i])).data(), want[i].data(), HIDDEN); });
            const double worst = *std::max_element(err.begin(), err.end());
            const bool none = !std::strcmp(c.name, "no mistake");
            line(none ? worst == 0 : worst > TOL_OUT, layer, c.name, worst, none ? "exactly" : "above", none ? 0.0 : TOL_OUT);
        }
    }
    std::printf(failures ? "%d failed\n" : "all passed\n", failures);
    return failures ? 1 : 0;
}
