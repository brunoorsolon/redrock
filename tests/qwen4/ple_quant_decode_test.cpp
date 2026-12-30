// Exercise the exact conversion used by Qwen4::gather_ple for synthetic blocks.
#include "gguf_types.hpp"
#include "strata/ngram/ple_reader.hpp"
#include <cassert>
#include <cstdint>
#include <iostream>
#include <cstring>
#include <unistd.h>

int main() {
    using namespace strata::poly;
    // The pinned BF16 table has 128 values per row. Exercise all four quant blocks.
    float out[128];
    uint8_t q8[136] = {}, iq4[72] = {};
    for (int b = 0; b < 4; ++b) {
        q8[34*b + 1] = iq4[18*b + 1] = 0x3c; // FP16 1.0
        for (int i = 0; i < 32; ++i) q8[34*b + 2+i] = static_cast<uint8_t>(32*b+i-64);
        std::memset(iq4 + 18*b + 2, 0xf0, 16);
    }
    assert(type_converts(8) && type_block_values(8) == 32 && type_block_bytes(8) == 34);
    type_to_floats(8, q8, out, 128);
    for (int i = 0; i < 128; ++i) assert(out[i] == i - 64);
    assert(type_converts(20) && type_block_values(20) == 32 && type_block_bytes(20) == 18);
    type_to_floats(20, iq4, out, 128);
    for (int i = 0; i < 128; ++i) assert(out[i] == (i % 32 < 16 ? -127 : 113));
    for (auto item : {std::pair<const uint8_t*, unsigned>{q8, sizeof q8}, {iq4, sizeof iq4}}) {
        char path[] = "/tmp/redrock-ple-XXXXXX";
        int fd = mkstemp(path);
        assert(fd >= 0);
        uint8_t zero[192] = {};
        assert(write(fd, zero, sizeof zero) == sizeof zero);
        assert(write(fd, zero, item.second) == item.second);
        assert(write(fd, item.first, item.second) == item.second);
        close(fd);
        strata::ngram::PleReader reader;
        std::string err;
        bool opened = reader.open(path, 192, 2, 8, 0, err, false, item.second);
        if (!opened) { std::cerr << err << "\n"; unlink(path); return 1; }
        uint8_t got[2 * sizeof q8] = {};
        uint32_t rows[] = {1, 0};
        auto ticket = reader.issue(rows, 2, got);
        assert(reader.collect(ticket, err));
        assert(!std::memcmp(got, item.first, item.second));
        assert(!std::memcmp(got + item.second, zero, item.second));
        reader.close();
        unlink(path);
    }
    std::cout << "Q8_0 and IQ4_NL PLE row decode and direct read passed\n";
}
