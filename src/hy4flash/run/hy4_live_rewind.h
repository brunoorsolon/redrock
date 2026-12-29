#pragma once

#include <algorithm>
#include <cstdint>
#include <vector>

namespace hy4 {

// Live selector adapted from Strata 464a7bde (MIT; see LICENSE.strata-rewind).
// Owned by one serve loop, with its one Runner, model, and forwarded token buffer.
class LiveRewind {
public:
    int start(const std::vector<int32_t>& tok, int fwd, const std::vector<int32_t>& ids,
              bool reuse, bool rewind, uint64_t kv_gen, int chunk, int ring, int window) const {
        if (!reuse || fwd <= 0 || fwd > (int)tok.size()) return 0;
        const int n = (int)ids.size();
        int common = 0;
        while (common < std::min(fwd, n) && tok[common] == ids[common]) ++common;
        if (common == fwd && fwd < n) return fwd;
        if (!rewind || kv_gen != kv_gen_ || full_end_ == 0 || chunk <= 0 || chunk % 4 != 0 ||
            window <= 0 || ring - window < chunk - 1 || write_end_ < fwd) return 0;

        // Round down to a witnessed full prompt chunk and an entire sparse pool.
        const int bound = std::min({common, full_end_, n - 1});
        const int s = bound / chunk * chunk;
        // Every position below fwd was written in this chain. An older ring row
        // below write_end_ - ring may have been overwritten, even after shortening.
        // Retain Strata's stricter 32-row margin as well as room for the first chunk.
        if (s <= 0 || write_end_ - s > ring - window - 32) return 0;
        return s;
    }

    void begin(int start, uint64_t kv_gen) {
        if (start == 0) {
            write_end_ = 0;
            kv_gen_ = kv_gen;
        }
        full_end_ = std::min(full_end_, start);
    }

    // Only call after a successful chronological forward and stream completion.
    void commit(int p0, int count, bool full_prompt_chunk) {
        write_end_ = std::max(write_end_, p0 + count);
        if (p0 == full_end_ && full_prompt_chunk) full_end_ += count;
    }

    void disallow_rewind() { full_end_ = 0; }
    void invalidate(int& fwd) {
        fwd = 0;
        disallow_rewind();
    }

private:
    uint64_t kv_gen_ = 0;
    int write_end_ = 0;
    int full_end_ = 0;
};

} // namespace hy4
