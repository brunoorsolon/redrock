// ram FILE GIB PASSES THREADS: sums each 16 KiB of the mapped file on the CPU alone, pass after pass, and compares with the first pass
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <fcntl.h>
#include <pthread.h>
#include <sys/mman.h>
#include <time.h>
static const uint32_t* f; static size_t blocks; static int T; static uint64_t *cur;
static void* work(void* a) { for (size_t b = (size_t) a; b < blocks; b += T) { const uint32_t* p = f + b * 4096; uint64_t s = 0; for (int i = 0; i < 4096; ++i) s += (uint64_t) p[i] * (2ull * i + 1); cur[b] = s; } return 0; }
int main(int c, char** v) {
    size_t n = (size_t) (atof(v[2]) * (1ull << 30)) >> 14 << 14; blocks = n >> 14; T = atoi(v[4]); f = mmap(0, n, PROT_READ, MAP_SHARED, open(v[1], O_RDONLY), 0); if (f == MAP_FAILED) return 2;
    uint64_t *a = malloc(blocks * 8), *h = malloc(blocks * 8); size_t bad = 0; pthread_t t[64]; struct timespec x, y; clock_gettime(CLOCK_MONOTONIC, &x);
    for (int p = 0; p < atoi(v[3]); ++p) { cur = p ? h : a; for (size_t k = 0; k < T; ++k) pthread_create(t + k, 0, work, (void*) k); for (int k = 0; k < T; ++k) pthread_join(t[k], 0);
        if (p) for (size_t b = 0; b < blocks; ++b) if (a[b] != h[b]) { ++bad; if (bad < 30) printf("pass %d block %zu differs\n", p, b); } }
    clock_gettime(CLOCK_MONOTONIC, &y); printf("ram: %s passes of %.1f GiB on the CPU, %d threads, %.0f s, %zu wrong blocks\n", v[3], n / 1073741824., T, (y.tv_sec - x.tv_sec) + 1e-9 * (y.tv_nsec - x.tv_nsec), bad); return bad != 0; }
