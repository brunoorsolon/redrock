#include "../src/hy4flash/run/hy4_live_rewind.h"

#undef NDEBUG
#include <cassert>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>

namespace {
using IDs = std::vector<int32_t>;
constexpr int chunk = 4096, window = 512, ring = 4608;

IDs load(const std::string& path, int count) {
    std::ifstream in(path);
    IDs ids;
    for (int i = 0; i < count; ++i) {
        char comma;
        int id;
        if ((i && (!(in >> comma) || comma != ',')) || !(in >> id) || id < 0 || id >= 120832)
            throw std::runtime_error("invalid fixture: " + path);
        ids.push_back(id);
    }
    return ids;
}

IDs edit(IDs ids, int pos) {
    const int old = ids.at(pos);
    const auto replacement = std::find_if(ids.begin(), ids.end(), [old](int id) { return id != old; });
    assert(replacement != ids.end());
    ids[pos] = *replacement;
    return ids;
}

struct Replay {
    hy4::LiveRewind live;
    uint64_t gen = 1;
    IDs tok, positions = IDs(ring, -1), written_ids = IDs(ring, -1);
    int fwd = 0;

    int select(const IDs& ids, bool reuse = true, bool rewind = true) const {
        return live.start(tok, fwd, ids, reuse, rewind, gen, chunk, ring, window);
    }

    void commit(const IDs& ids, int begin, int count, bool prefill) {
        for (int p = begin; p < begin + count; ++p) {
            positions[p % ring] = p;
            written_ids[p % ring] = ids.at(p);
        }
        live.commit(begin, count, prefill && count == chunk);
        fwd = begin + count;
    }

    void run(const IDs& ids, int expected, const char* trace = nullptr) {
        const int start = select(ids);
        assert(start == expected && start < (int)ids.size());
        live.begin(start, gen);
        tok = ids;
        for (int p = start; p < (int)ids.size(); p += chunk) {
            commit(ids, p, std::min(chunk, (int)ids.size() - p), true);
            // MLA writes the entire chunk before consuming the first query's halo.
            for (int q = std::max(0, p - window + 1); q < p; ++q) {
                assert(positions[q % ring] == q);
                assert(written_ids[q % ring] == ids[q]);
            }
        }
        tok.push_back(9707);  // emitted at cap, not forwarded
        if (trace) {
            std::cout << trace << ' ' << start << ' ';
            for (size_t i = 0; i < ids.size(); ++i) std::cout << (i ? "," : "") << ids[i];
            std::cout << '\n';
        }
    }
};
} // namespace

int main(int argc, char** argv) {
    if (argc != 2 && !(argc == 3 && std::string(argv[2]) == "--adapter-cases"))
        throw std::runtime_error("usage: hy4_live_rewind_test REFERENCE_IDS_DIRECTORY [--adapter-cases]");
    const std::string dir = argv[1];
    const auto a = load(dir + "/text-16k.prompt.ids", 8192);
    const IDs shorter(a.begin(), a.begin() + 4300);
    const auto early = edit(a, 512), late = edit(shorter, chunk);
    const auto trace = [argc](const char* name) { return argc == 3 ? name : nullptr; };
    Replay r;
    r.run(a, 0, trace("A"));
    assert(r.select(early) == 0 && r.select(shorter) == 0 && r.select(edit(a, 8191)) == 0);
    // Feed the actual unsafe upstream write history to the corrected selector too.
    auto upstream_history = r;
    upstream_history.live.begin(4299, upstream_history.gen);
    upstream_history.tok = shorter;
    upstream_history.commit(shorter, 4299, 1, true);
    assert(upstream_history.positions[1] == 4609 && upstream_history.select(early) == 0);
    // Same 4300 forwarded IDs as the positive seed, but the prior writes
    // reach beyond Strata's conservative halo margin at the 4096 boundary.
    assert(upstream_history.select(late) == 0);
    r.run(shorter, 0, trace("short"));
    r.run(early, 0, trace("early-after-short"));
    r.run(shorter, 0, trace("late-seed"));
    assert(r.select(late, false) == 0 && r.select(late, true, false) == 0);
    assert(r.select(edit(shorter, chunk - 1)) == 0);
    assert(r.select(edit(shorter, chunk + 1)) == chunk);
    assert(r.select(shorter) == chunk);
    auto short_extension = shorter;
    short_extension.push_back(9707);
    assert(r.select(short_extension) == 4300);
    assert(r.select(IDs(shorter.begin(), shorter.begin() + chunk)) == 0);
    ++r.gen;
    assert(r.select(late) == 0);
    --r.gen;
    assert(r.live.start(r.tok, r.fwd + 2, late, true, true, r.gen, chunk, ring, window) == 0);
    r.run(late, chunk, trace("late-edit"));
    assert(r.fwd == 4300 && r.positions[4095] == 4095 && r.tok.size() == 4301);
    assert(r.written_ids[4096] == late[4096] && r.written_ids[4096] != shorter[4096]);
    assert(r.select(early) == 0);
    auto nonfinite = r;
    auto late_extension = late;
    late_extension.push_back(9707);
    assert(nonfinite.select(late_extension) == 4300);
    nonfinite.live.invalidate(nonfinite.fwd);
    assert(nonfinite.select(late_extension) == 0 && nonfinite.select(shorter) == 0);

    Replay shortened;
    shortened.run(shorter, 0);
    shortened.run(IDs(shorter.begin(), shorter.begin() + 4200), chunk);
    assert(shortened.select(late) == chunk && shortened.select(early) == 0);
    shortened.run(late, chunk);

    Replay margin, over_margin;
    margin.run(IDs(a.begin(), a.begin() + 8160), 0);
    over_margin.run(IDs(a.begin(), a.begin() + 8161), 0);
    assert(margin.select(late) == chunk && over_margin.select(late) == 0);

    const auto b = load(dir + "/chat-tool.prompt.ids", 77);
    Replay ownership;
    ownership.run(a, 0);
    ownership.run(b, 0);
    ownership.run(a, 0);
    auto extension = a;
    extension.push_back(9707);
    assert(ownership.select(extension) == 8192);

    Replay ext;
    auto code = load(dir + "/chat-code.prompt.ids", 50);
    auto answer = load(dir + "/chat-code.answer.ids", 8);
    code.insert(code.end(), answer.begin(), answer.end() - 1);
    ext.run(code, 0);
    code.push_back(answer.back());
    assert(ext.select(code, true, false) == 57 && ext.select(code, false) == 0);

    // B2 cancel boundaries: prefill invalidates fwd; decode commits the first output only.
    Replay prefill;
    prefill.run(IDs(a.begin(), a.begin() + 203), 0);
    assert(prefill.select(a) == 203);
    prefill.live.begin(203, prefill.gen);
    prefill.tok = a;
    prefill.commit(a, 203, chunk, true);
    prefill.live.invalidate(prefill.fwd);
    prefill.run(shorter, 0);
    assert(prefill.select(late) == chunk);

    Replay decode;
    decode.run(IDs(a.begin(), a.begin() + 205), 0);
    decode.run(IDs(a.begin(), a.begin() + 208), 205);
    decode.commit(decode.tok, 208, 1, false);
    decode.tok.push_back(1234);  // emitted when STOP wins, never forwarded
    decode.live.disallow_rewind();
    assert(decode.select(decode.tok) == 209);
    decode.run({3681, 26, 13}, 0);

    if (argc == 2)
        std::cout << "extension=57 direct-early=0 short=0 then-edit=0 late=4096 reread=204 prefill-follow-up=0 decode-follow-up=0\n";
}
