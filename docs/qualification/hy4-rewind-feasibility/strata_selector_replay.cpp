#include "strata_selector.hpp"

#include <cassert>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>

using IDs = std::vector<int32_t>;

constexpr int window = 512, chunk = 4096, ring = 4608;

struct Owner {
    int pos = -1;
    int id = -1;
};

// Track physical writes independently of the selector's logical extent.
struct Replay {
    ConvCache cache{ring, window};
    int fwd = 0;
    IDs tok;
    std::vector<Owner> slots = std::vector<Owner>(ring), checkpoint;

    Selection select(const IDs& ids, bool reuse = true) const {
        return select_resident(cache, tok, fwd, ids, reuse);
    }

    void write(const IDs& ids, int begin, int end) {
        assert(end - begin <= chunk);
        for (int p = begin; p < end; ++p) slots[p % ring] = {p, ids[p]};
    }

    void complete(const IDs& ids, Selection choice, int32_t emitted) {
        if (choice.from_ck) slots = checkpoint;
        for (int p = choice.start; p < (int)ids.size(); p += chunk)
            write(ids, p, std::min(p + chunk, (int)ids.size()));
        cache.ck_pos = fwd = (int)ids.size();
        checkpoint = slots;
        tok = ids;
        tok.push_back(emitted); // One output only: present in tok, not in fwd or the ring.
    }
};

int first_missing(const std::vector<Owner>& slots, const IDs& ids, int p) {
    for (int i = std::max(0, p - window + 1); i < p; ++i) {
        const Owner& seen = slots.at(i % ring);
        if (seen.pos != i || seen.id != ids.at(i)) return i;
    }
    return -1;
}

IDs load(const std::string& path, int count) {
    std::ifstream in(path);
    IDs ids;
    for (int i = 0; i < count; ++i) {
        int id = -1;
        char comma = 0;
        if ((i && (!(in >> comma) || comma != ',')) || !(in >> id) || id < 0 || id >= 120832)
            throw std::runtime_error("invalid fixture: " + path);
        ids.push_back(id);
    }
    return ids;
}

IDs edit(IDs ids, int p) {
    const int32_t before = ids.at(p);
    const auto replacement = std::find_if(ids.begin(), ids.end(), [&](int id) { return id != before; });
    if (replacement == ids.end()) throw std::runtime_error("all fixture IDs are identical");
    ids[p] = *replacement;
    return ids;
}

int main(int argc, char** argv) {
    if (argc != 2) throw std::runtime_error("usage: replay REFERENCE_IDS_DIRECTORY");
    const std::string dir = argv[1];
    const auto a = load(dir + "/text-16k.prompt.ids", 8192);
    const auto early = edit(a, 512), late = edit(a, 8191);
    const IDs shorter(a.begin(), a.begin() + 4300);
    Replay r;
    const auto seed = r.select(a);
    assert(seed.start == 0);
    r.complete(a, seed, 9707);
    assert(r.tok.size() == 8193 && r.fwd == 8192 && r.slots[0].pos == 4608);
    const auto direct = r.select(early), tail = r.select(late);
    assert(r.cache.rewind_limit() == 4064);
    assert(direct.start == 0 && tail.start == 8191 && !tail.from_ck);
    assert(first_missing(r.slots, late, tail.start) == -1);
    assert(r.select(late, false).start == 0);

    const auto short_pick = r.select(shorter);
    assert(short_pick.start == 4299 && !short_pick.from_ck);
    assert(first_missing(r.slots, shorter, short_pick.start) == -1);
    r.complete(shorter, short_pick, 9707);
    const auto stale = r.select(early);
    assert(stale.start == 512 && !stale.from_ck);
    assert(r.cache.start_for(512, r.cache.ck_pos, (int)early.size()) == stale.start);
    assert(first_missing(r.checkpoint, early, stale.start) == 1);
    r.write(early, stale.start, stale.start + chunk);
    const int missing = first_missing(r.slots, early, stale.start);
    assert(missing == 1 && r.slots[missing].pos == 4609);

    const auto code = load(dir + "/chat-code.prompt.ids", 50);
    const auto answer = load(dir + "/chat-code.answer.ids", 8);
    IDs prefix = code, extension = code;
    prefix.insert(prefix.end(), answer.begin(), answer.end() - 1);
    extension.insert(extension.end(), answer.begin(), answer.end());
    Replay ext;
    ext.cache.on = false; // Exact extension takes precedence, with rewind disabled.
    ext.complete(prefix, ext.select(prefix), answer.back());
    const auto append = ext.select(extension);
    assert(append.start == 57 && first_missing(ext.slots, extension, append.start) == -1);

    const IDs boundary_seed(a.begin(), a.begin() + 4300);
    const auto boundary_edit = edit(boundary_seed, chunk);
    Replay boundary;
    boundary.complete(boundary_seed, boundary.select(boundary_seed), 9707);
    const auto grid = boundary.select(boundary_edit);
    assert(grid.start == chunk && first_missing(boundary.slots, boundary_edit, grid.start) == -1);
    boundary.write(boundary_edit, grid.start, (int)boundary_edit.size());
    assert(first_missing(boundary.slots, boundary_edit, grid.start) == -1);
    auto unwitnessed = boundary.slots;
    unwitnessed[grid.start - 1] = Owner{};
    assert(first_missing(unwitnessed, boundary_edit, grid.start) == grid.start - 1);

    std::cout << "extension=" << append.start << " direct-early=" << direct.start
              << " late=" << tail.start << " short=" << short_pick.start << " then-edit=" << stale.start
              << " first-missing=" << missing << " slot-owner=" << r.slots[missing].pos
              << " grid=" << grid.start << " missing-witness=4095\n";
}
