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
    float out[32];
    uint8_t q8[34] = {0, 0x3c}; // FP16 1.0
    for (int i = 0; i < 32; ++i) q8[i + 2] = static_cast<uint8_t>(i - 16);
    assert(type_converts(8) && type_block_values(8) == 32 && type_block_bytes(8) == 34);
    type_to_floats(8, q8, out, 32);
    for (int i = 0; i < 32; ++i) assert(out[i] == i - 16);

    uint8_t iq4[18] = {0, 0x3c};
    for (int i = 0; i < 16; ++i) iq4[i + 2] = 0xf0;
    assert(type_converts(20) && type_block_values(20) == 32 && type_block_bytes(20) == 18);
    type_to_floats(20, iq4, out, 32);
    for (int i = 0; i < 16; ++i) { assert(out[i] == -127); assert(out[i + 16] == 113); }
    // The Qwen4 direct reader takes the GGUF's payload offset and row width.
    for (auto item : {std::pair<const uint8_t*, unsigned>{q8, 34}, {iq4, 18}}) {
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
        uint8_t got[68] = {};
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
