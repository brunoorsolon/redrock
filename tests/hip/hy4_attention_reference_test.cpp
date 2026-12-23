// Self-test of the limits in hy4_attention_reference.h; needs no GPU.
// 1. The rounding the engine cannot avoid (FP16 storage, FP32 angles) stays at least 2x below every limit.
// 2. Each deliberate mistake exceeds the output limit on at least one of the queries. The output is what the layer adds to a token's
//    state, from that state on, as in the GPU check.
#include "hy4_attention_reference.h"

#include <cstdio>

using namespace hy4ref;

int main() {
    int failures = 0;
    std::mt19937 rng(35);
    std::normal_distribution<float> normal;
    const auto line = [&](bool ok, const char* layer, const char* what, double got, const char* rule, double limit) {
        failures += !ok;
        std::printf("%s %-7s %-36s %.2e (%s %.0e)\n", ok ? "ok  " : "FAIL", layer, what, got, rule, limit);
    };
    for (bool sparse : {false, true}) {
        const char* layer = sparse ? "sparse" : "window";
        const Weights w(rng, sparse, 4, 5);
        const int N = 3200;
        std::vector<float> state((size_t)N * STATE), cur((size_t)N * HIDDEN), near((size_t)N * HIDDEN);
        for (float& x : state) x = normal(rng);
        Reference exact(w), half(w);
        half.rounding = Rounding::device;
        parallel_for(N, [&](int t) {
            const std::vector<double> a = exact.input(&state[(size_t)t * STATE]).cur, b = half.input(&state[(size_t)t * STATE]).cur;
            std::copy(a.begin(), a.end(), &near[(size_t)t * HIDDEN]);
            std::copy(b.begin(), b.end(), &cur[(size_t)t * HIDDEN]);
        });
        double input = 0;
        for (int t = 0; t < N; ++t) input = std::max(input, rel_l2(&cur[(size_t)t * HIDDEN], &near[(size_t)t * HIDDEN], HIDDEN));
        line(input <= TOL_ROW / 2, layer, "rounding: layer input", input, "at most", TOL_ROW / 2);
        exact.append(cur.data(), N);

        std::vector<int> positions = {0, 3, 510, 511, 512, 513, 1500, 2047, 2048, 2051, 2600, 2999, 3000, 3197, 3198, 3199};
        const int nq = (int)positions.size();
        const auto at = [&](int i) { return &cur[(size_t)positions[i] * HIDDEN]; };
        std::vector<std::vector<double>> want(nq);
        std::vector<double> err(nq), added_err(nq);
        const auto added = [&](const Reference& r, int i, const std::vector<int>& keys) {
            return r.update(r.output(at(i), positions[i], keys), r.input(&state[(size_t)positions[i] * STATE]).post);
        };
        parallel_for(nq, [&](int i) { want[i] = added(exact, i, exact.select(at(i), positions[i])); });

        // Near the start, and with every angle as large as beyond 98,304 tokens: the window layer moved there, the sparse layer spread over it.
        for (bool far : {false, true}) {
            Reference e(w), d(w);
            e.origin = d.origin = far && !sparse ? 98304 : 0;
            e.spread = d.spread = far && sparse ? 32 : 1;
            d.rounding = Rounding::device;
            e.append(cur.data(), N);
            d.append(cur.data(), N);
            const auto worst = [&](const std::vector<float>& a, const std::vector<float>& b, int width, int from, int len) {
                double m = 0;
                for (size_t i = 0; i < a.size(); i += width) m = std::max(m, rel_l2(&a[i + from], &b[i + from], len));
                return m;
            };
            const char* where = far ? "far " : "near";
            const auto rounding = [&](const char* what, double got, double limit) {
                char name[64];
                std::snprintf(name, sizeof name, "rounding, %s: %s", where, what);
                line(got <= limit / 2, layer, name, got, "at most", limit / 2);
            };
            rounding("cache rows", worst(d.rows, e.rows, ROW, 0, LATENT), TOL_ROW);
            rounding("cache positions", worst(d.rows, e.rows, ROW, LATENT, ROPE), TOL_PLACE);
            if (sparse) {
                rounding("pooled keys", worst(d.pools, e.pools, IDX, 0, IDX - ROPE), TOL_ROW);
                rounding("pool positions", worst(d.pools, e.pools, IDX, IDX - ROPE, ROPE), TOL_PLACE);
            }
            std::vector<std::string> judged(nq);
            std::vector<double> gap(nq);
            parallel_for(nq, [&](int i) {
                const std::vector<int> keys = d.select(at(i), positions[i]);
                judged[i] = e.judge_selection(at(i), positions[i], keys, &gap[i]);
                err[i] = rel_l2(d.output(at(i), positions[i], keys).data(), e.output(at(i), positions[i], keys).data(), HIDDEN);
                added_err[i] = rel_l2(added(d, i, keys).data(), added(e, i, keys).data(), STATE);
            });
            for (int i = 0; i < nq; ++i)
                if (!judged[i].empty()) ++failures, std::printf("FAIL %s rounding, %s: selection at %d %s\n", layer, where, positions[i], judged[i].c_str());
            if (sparse) rounding("swapped pools", *std::max_element(gap.begin(), gap.end()), TOL_SCORE);
            rounding("layer output", *std::max_element(err.begin(), err.end()), TOL_OUT);
            rounding("added to the state", *std::max_element(added_err.begin(), added_err.end()), TOL_OUT);
        }

        struct Case { const char* name; Mistake m; bool sparse_only, window_only; };
        std::vector<Case> cases(14);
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
        cases[11] = {"mistake: no norm after o_proj", {}, false, false}, cases[11].m.no_post_norm = true;
        cases[12] = {"mistake: read gates used to write", {}, false, false}, cases[12].m.swapped_gates = true;
        cases[13] = {"no mistake", {}, false, false};
        for (const Case& c : cases) {
            if (sparse ? c.window_only : c.sparse_only) continue;
            Reference wrong(w);
            wrong.bad = c.m;
            wrong.append(cur.data(), N);
            parallel_for(nq, [&](int i) { err[i] = rel_l2(added(wrong, i, wrong.select(at(i), positions[i])).data(), want[i].data(), STATE); });
            const double worst = *std::max_element(err.begin(), err.end());
            const bool none = !std::strcmp(c.name, "no mistake");
            line(none ? worst == 0 : worst > TOL_OUT, layer, c.name, worst, none ? "exactly" : "above", none ? 0.0 : TOL_OUT);
        }
    }
    std::printf(failures ? "%d failed\n" : "all passed\n", failures);
    return failures ? 1 : 0;
}
