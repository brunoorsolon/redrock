// Run against synthetic five-shard files made by direct_iq1_reader_test.py.
#include "ds4_direct_gguf.hpp"
#include <cassert>
#include <iostream>
#include <string>

int main(int argc, char **argv) {
    assert(argc == 3);
    strata::ds4::DirectLoadRequest req;
    req.model_path = argv[1];
    req.load_dspark = false;
    req.load_vision = false;
    strata::ds4::DirectPackData out;
    std::string err;
    if (!strata::ds4::load_direct_gguf(req, out, err)) {
        std::cerr << err << '\n';
        return 1;
    }
    assert(out.files.size() == 5);
    auto t = out.tensors.at("layers.0.ffn.experts.1.w1.weight");
    assert(t.dtype == argv[2]);
    assert(t.bytes == (t.dtype == "IQ1_S" ? 50u : 56u));
    assert(t.shape == std::vector<int64_t>({1, 256}));
    const auto & down = out.tensors.at("layers.0.ffn.experts.1.w2.weight");
    assert(down.dtype == (t.dtype == "IQ1_S" ? "Q1_0" : "IQ2_S"));
    assert(down.bytes == (t.dtype == "IQ1_S" ? 36u : 82u));
    std::cout << t.dtype << " five-shard reader passed\n";
}
