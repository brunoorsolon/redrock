// Strata #12174: exercise the shared HIP/CUDA selector with host-backed SWA rows.
#include "hy4_convcache_3tier.h"
#include <cassert>

struct Runner {
    struct { int n_layers = 1, window = 512; bool is_swa[1] = {true}; } c;
    int ring = 4608;
    bool kv_q8 = false;
    int rows[4608]{};
    int* kcache[1] = {rows};
    size_t sparse_kv_row_bytes() const { return sizeof(int); }
};

int main() {
    Runner r;
    hy4::ConvCache3Tier cc;
    assert(cc.init(r, "off", 0, 0, 0));
    assert(cc.rewind_on && !cc.on);
    for (int i = 0; i < 8192; ++i) r.rows[i % r.ring] = i;
    cc.note_written(8192);
    assert(cc.start_for(4300, 8192, 4300, cc.live_ring_min) == 4299);

    // Rewriting the last prompt token cannot recover the overwritten prefix.
    r.rows[4299] = 4299;
    cc.note_written(4300);
    cc.checkpoint(r, 4300);
    assert(r.rows[1] == 4609);
    assert(cc.start_for(512, 4300, 8192, cc.live_ring_min) == -1);
    assert(cc.start_for(512, cc.ck_pos, 8192, cc.ck_ring_min) == -1);
    assert(cc.start_for(4095, 4300, 8192, cc.live_ring_min) == -1);
    assert(cc.start_for(4096, 4300, 8192, cc.live_ring_min) == 4096);

    cc.note_written(9000);
    cc.restore_checkpoint(r);
    assert(cc.start_for(4096, 4300, 8192, cc.live_ring_min) == 4096);
    assert(cc.start_for(512, 4300, 8192, cc.live_ring_min) == -1);
    cc.reset_live();
    assert(cc.ck_pos == -1);
    assert(cc.start_for(512, 4300, 8192, cc.live_ring_min) == 512);
}
