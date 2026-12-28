#pragma once

#include <algorithm>
#include <cstdint>
#include <vector>

// Strata 464a7bde8c67caf98a65a971fa8bc9856720941c, MIT (STRATA-LICENSE).
// Unmodified selector bodies from engine/src/hy4flash/run/hy4_convcache.h
// and the resident branch in hy4_serve.hip.h. No device or disk paths.
struct ConvCache {
    int ring_, window_;
    bool on = true;
    int ck_pos = -1;
    int rewind_limit() const { return ring_ - window_ - 32; }

    int start_for(int n, int P, int T0) const {
        if (P <= 0) return -1;
        int s = std::min(std::min(n, P), T0 - 1);
        if (s <= 0 || P - s > rewind_limit()) return -1;
        return s;
    }
    static int common(const int32_t* a, int na, const std::vector<int32_t>& b) {
        int n = std::min(na, (int)b.size()), i = 0;
        while (i < n && a[i] == b[i]) ++i;
        return i;
    }
};

struct Selection {
    int start;
    bool from_ck;
};

inline Selection select_resident(const ConvCache& cc, const std::vector<int32_t>& tok,
                                 int fwd, const std::vector<int32_t>& ids, bool reuse = true) {
    const struct { const std::vector<int32_t>& ids; } q{ids};
    const int T0 = (int)q.ids.size();
    const bool has_images = false;
    // KV reuse: pure extension, resident rewind (live or prompt-end ring copy), or parked SSD sequence
    int start = 0;
    bool from_ck = false;
    if (!has_images && reuse && fwd > 0 && (int)tok.size() >= fwd) {
        const int n = ConvCache::common(tok.data(), fwd, q.ids);
        if (n == fwd && fwd < T0) start = fwd;
        else if (cc.on && n > 0) {
            const int s_live = cc.start_for(n, fwd, T0);
            const int s_ck = (cc.ck_pos > 0 && cc.ck_pos <= fwd) ? cc.start_for(n, cc.ck_pos, T0) : -1;
            if (s_live > 0 && s_live >= s_ck) start = s_live;
            else if (s_ck > 0) {
                start = s_ck;
                from_ck = true;
            }
        }
    }
    return {start, from_ck};
}
