#pragma once
// strata-ik2's fatal errors. The includer provides the GPU and BLAS declarations CU and CB use.
#include <cstdio>
#include <cstdlib>
#include <string>

namespace ik2 {

// Not std::exit(): in --serve a thread sits in getline(std::cin) holding stdin's lock, and exit() waits for that lock
// forever, so the server in front never sees the engine go. (UnbiasedStrata 9bcb4ca)
[[noreturn]] inline void fatal_exit() {
    std::fflush(stdout);
    std::fflush(stderr);
    std::_Exit(1);
}

[[noreturn]] inline void die(const std::string& m) {
    std::fprintf(stderr, "strata-ik2: %s\n", m.c_str());
    fatal_exit();
}

}  // namespace ik2

#define CU(x)                                                                                              \
    do {                                                                                                   \
        cudaError_t e_ = (x);                                                                              \
        if (e_ != cudaSuccess) {                                                                           \
            std::fprintf(stderr, "strata-ik2: %s: %s (%s:%d)\n", #x, cudaGetErrorString(e_), __FILE__, __LINE__); \
            ik2::fatal_exit();                                                                             \
        }                                                                                                  \
    } while (0)
#define CB(x)                                                                                              \
    do {                                                                                                   \
        cublasStatus_t e_ = (x);                                                                           \
        if (e_ != CUBLAS_STATUS_SUCCESS) {                                                                 \
            std::fprintf(stderr, "strata-ik2: %s: cuBLAS status %d (line %d)\n", #x, (int) e_, __LINE__);    \
            ik2::fatal_exit();                                                                             \
        }                                                                                                  \
    } while (0)
