// How the imported Qwen4 engine's --serve ends while its stdin stays open (#63): the real main.cpp over a stand-in
// engine, so no model and no GPU. The stand-in defines only what a request calls; CMakeLists.txt leaves the rest of
// Engine unresolved.
#define main strata_poly_main
#include "../third_party/polystrata-qwen4/src/poly/main.cpp"
#undef main

#include <sys/wait.h>
#include <unistd.h>

enum class Fault { none, eval, step, kernel, trim };
static Fault fault = Fault::none;

// Throws once; a fatal fault not before the reader thread waits on stdin and holds its lock.
static void fail_if(Fault f, const char* why) {
    if (fault != f) return;
    fault = Fault::none;
    while (f != Fault::eval && ftrylockfile(stdin) == 0) {
        funlockfile(stdin);
        std::this_thread::yield();
    }
    if (f == Fault::kernel) {   // as check() in src/kernels/cuda/*.cu does
        std::printf("half a line");
        std::fprintf(stderr, "%s\n", why);
        std::exit(1);
    }
    throw std::runtime_error(why);
}

namespace strata::poly {
class Shards {};
class ExpertCard {};
class Mmq {};
struct Engine::Swap {};

Engine::Engine() = default;
Engine::~Engine() { std::fprintf(stderr, "engine unloaded\n"); }

struct FakeEngine final : Engine {
    float scores[8] = {};
    explicit FakeEngine(const Options& o) {
        opt_ = o;
        n_vocab_ = 8;
        h_logits_ = scores;
        seqs_.resize((size_t) o.batch + 1);
    }
    void load_geometry() override {}
    void load_layer(int) override {}
    size_t recurrent_floats() const override { return 0; }
    void alloc_caches() override {}
    size_t card_row_bytes() const override { return 0; }
    void save_card_rows(int64_t, int64_t, uint8_t*) override {}
    void load_card_rows(const uint8_t*, int64_t, int64_t, int64_t, int64_t) override {}
    void assign_scratch() override {}
    int widest() const override { return 0; }
    int streams() const override { return 0; }
    void layer_head(Layer&, int, int) override {}
    void layer_tail(Layer&, int, int) override {}
    void output_rows(int, int, float*) override {}
    void route(int, const float*, int32_t, int*, float*, float*) const override {}
    void moe_shared(const Layer&, int, int) override {}
    void save_layer(int, int64_t, uint8_t*) override {}
};

std::unique_ptr<Engine> Engine::open(const Options& o) { return std::make_unique<FakeEngine>(o); }
template <size_t OptSize, uint32_t Rev>
void verify_poly_options_abi(const PolyOptionsAbiLayout&, const char*) {}
template void verify_poly_options_abi<sizeof(Options), kPolyEngineAbiRev>(const PolyOptionsAbiLayout&, const char*);

int64_t Engine::meta_u(const char*, int64_t fallback) const { return fallback; }
bool Engine::is_qwen4() const { return false; }
const Stats& Engine::stats() const { static const Stats none; return none; }
int64_t Engine::vram_free_mib() const { return 0; }
bool Engine::mind_vram() { return false; }
size_t Engine::trim_kv(int64_t) { return 0; }
void Engine::set_host_min_free_bytes(uint64_t) {}
void Engine::note_host_ram_ok() {}
size_t Engine::shrink_host_ram() { return 0; }
void Engine::save_profile() const { std::fprintf(stderr, "profile saved\n"); }
bool Engine::steps_guesses() const { return false; }
void Engine::images(const Image*, int) {}
void Engine::bind(int) {}
void Engine::reset() {}
void Engine::end_read() {}
void Engine::copy_seq(int, int) {}
void Engine::save_state(uint8_t*) {}
void Engine::load_state(const uint8_t*, int64_t) {}
int32_t Engine::picked(int) const { return 0; }
bool Engine::read(const int32_t*, int, const Mark*, int, const std::function<bool(int, int)>*, const CoRead*, int) {
    return true;
}
void Engine::eval(const int32_t*, int, bool) { fail_if(Fault::eval, "eval failed"); }
void Engine::step(const int*, const int32_t*, int) {
    fail_if(Fault::step, "step failed");
    fail_if(Fault::kernel, "kernel failed");
}
void Engine::trim() {
    static int calls = 0;   // the first is serve()'s, before READY
    if (calls++ > 0) fail_if(Fault::trim, "trim failed");
}
int most_likely(const float*, int) { return 0; }
}  // namespace strata::poly

static std::string read_all(int fd) {
    std::string s;
    char b[4096];
    for (ssize_t n; (n = read(fd, b, sizeof b)) > 0;) s.append(b, (size_t) n);
    close(fd);
    return s;
}

// The engine with `input` on its stdin, which stays open until it ended unless `eof`. It must exit with `code`, having
// said every one of `said` on stdout or stderr.
static bool ends(const char* name, Fault f, const std::string& input, bool eof, int code,
                 std::initializer_list<const char*> said, std::initializer_list<const char*> absent = {}) {
    int in[2], out[2];
    if (pipe(in) || pipe(out)) return false;
    const pid_t pid = fork();
    if (pid < 0) return false;
    if (pid == 0) {
        dup2(in[0], 0);
        dup2(out[1], 1);
        dup2(out[1], 2);
        close(in[1]);
        alarm(10);   // a hang ends as SIGALRM
        fault = f;
        std::string a[] = {"strata-poly", "--model", "none", "--serve", "--batch", "1"};
        char* argv[] = {a[0].data(), a[1].data(), a[2].data(), a[3].data(), a[4].data(), a[5].data(), nullptr};
        std::exit(strata_poly_main(6, argv));   // what returning from main does
    }
    close(in[0]);
    close(out[1]);
    bool ok = write(in[1], input.data(), input.size()) == (ssize_t) input.size();
    if (eof) close(in[1]);
    const std::string got = read_all(out[0]);
    int status = 0;
    waitpid(pid, &status, 0);
    if (!eof) close(in[1]);
    ok = ok && WIFEXITED(status) && WEXITSTATUS(status) == code;
    for (const char* s : said) ok = ok && got.find(s) != std::string::npos;
    for (const char* s : absent) ok = ok && got.find(s) == std::string::npos;
    std::printf("%s %s (wait status %d)\n", ok ? "ok" : "FAIL", name, status);
    if (!ok) std::printf("%s\n", got.c_str());
    return ok;
}

int main() {
    std::setvbuf(stdout, nullptr, _IOLBF, 0);
    bool ok = ends("serve() fails", Fault::step, "BGEN 0 4 1,2,3\n", false, 1,
                   {"BADM 0 1\n", "ERR step failed\n", "the engine ends (exit code 1)\n"});
    ok &= ends("a kernel exits", Fault::kernel, "BGEN 0 4 1,2,3\n", false, 1, {"kernel failed\n", "half a line"});
    ok &= ends("an exception leaves serve()", Fault::trim, "GEN 1 1,2,3\n", false, 1,
               {"DONE 1 3 ", "strata-poly: trim failed\n", "ERR trim failed\n"});
    ok &= ends("a frame too large to follow", Fault::none, "GEN 1 bin=9999999\n", false, 1,
               {"binary token frame too large", "the engine ends (exit code 1)\n"});
    ok &= ends("a failed request, then QUIT", Fault::eval, "GEN 1 1,2,3\nGEN 1 1,2,3\nQUIT\n", false, 0,
               {"ERR eval failed\n", "DONE 1 3 ", "profile saved\nstrata-poly: the engine ends (exit code 0)\n",
                "engine unloaded\n"});
    ok &= ends("end of input", Fault::none, "GEN 1 1,2,3\n", true, 0,
               {"DONE 1 3 ", "profile saved\nstrata-poly: the engine ends (exit code 0)\n", "engine unloaded\n"});
    ok &= ends("cache_prompt=0 reads again, then true reuses it", Fault::none,
               "GEN 1 1,2,3\nGEN 1 cache_prompt=0 1,2,3,4\nGEN 1 cache_prompt=1 1,2,3,4,5\nGEN 1 1,2,3,4,5,6\n", true, 0,
               {"DONE 1 4 0.0 0.0 length 0 0 0 0 0 0 0 0.0 4 0\n",
                "DONE 1 5 0.0 0.0 length 0 0 4 0 0 0 0 0.0 1 0\n",
                "DONE 1 6 0.0 0.0 length 0 0 5 0 0 0 0 0.0 1 0\n"},
               {"DONE 1 4 0.0 0.0 length 0 0 0 2 "});
    return ok ? 0 : 1;
}
