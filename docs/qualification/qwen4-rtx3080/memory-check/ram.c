// ram FILE GIB PASSES THREADS: sums each 16 KiB of the file's first GIB on the CPU alone, pass after pass, and compares with the first pass.
// Exit 0: every comparison was made and none differed. 1: some differed. 2: the check was not complete, so it says nothing.
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <fcntl.h>
#include <pthread.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
static const uint32_t* f; static size_t blocks; static int T; static uint64_t *cur;
static void* work(void* a) { for (size_t b = (size_t) a; b < blocks; b += T) { const uint32_t* p = f + b * 4096; uint64_t s = 0; for (int i = 0; i < 4096; ++i) s += (uint64_t) p[i] * (2ull * i + 1); cur[b] = s; } return 0; }
static int incomplete(const char* why) { fprintf(stderr, "ram: NOT CHECKED: %s\n", why); return 2; }
int main(int c, char** v) {
    if (c != 5) return incomplete("usage: ram FILE GIB PASSES THREADS");
    const double gib = atof(v[2]); const int passes = atoi(v[3]); T = atoi(v[4]);
    if (!(gib > 0 && gib < 1 << 20)) return incomplete("GIB must be above 0");
    if (passes < 2) return incomplete("PASSES must be at least 2: the first pass is only what the others are compared with");
    if (T < 1 || T > 64) return incomplete("THREADS must be from 1 to 64");
    size_t n = (size_t) (gib * (1ull << 30)) >> 14 << 14; blocks = n >> 14; if (!blocks) return incomplete("GIB is less than one 16 KiB block");
    const int fd = open(v[1], O_RDONLY); struct stat st; if (fd < 0 || fstat(fd, &st)) return incomplete("cannot open FILE");
    if ((uint64_t) st.st_size < n) return incomplete("FILE is smaller than GIB");
    f = mmap(0, n, PROT_READ, MAP_SHARED, fd, 0); if (f == MAP_FAILED) return incomplete("cannot map FILE");
    uint64_t *a = malloc(blocks * 8), *h = malloc(blocks * 8); if (!a || !h) return incomplete("out of memory");
    size_t bad = 0; pthread_t t[64]; struct timespec x, y; clock_gettime(CLOCK_MONOTONIC, &x);
    for (int p = 0; p < passes; ++p) {
        cur = p ? h : a;
        for (int k = 0; k < T; ++k) if (pthread_create(t + k, 0, work, (void*) (size_t) k)) return incomplete("cannot start a thread");
        for (int k = 0; k < T; ++k) if (pthread_join(t[k], 0)) return incomplete("cannot join a thread");
        if (p) for (size_t b = 0; b < blocks; ++b) if (a[b] != h[b]) { ++bad; if (bad < 30) printf("pass %d block %zu differs\n", p, b); }
    }
    clock_gettime(CLOCK_MONOTONIC, &y);
    printf("ram: %d passes of %.1f GiB on the CPU, %d threads, %.0f s, %zu wrong blocks\n", passes, n / 1073741824., T, (y.tv_sec - x.tv_sec) + 1e-9 * (y.tv_nsec - x.tv_nsec), bad);
    return bad != 0;
}
