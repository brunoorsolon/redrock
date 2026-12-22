// strata-ik2's fatal paths (#61) must end the process while a reader thread holds stdin's lock, as in --serve. No GPU.
#include <sys/wait.h>
#include <unistd.h>

#include <cstdio>
#include <iostream>
#include <string>
#include <thread>

// what CU and CB need from the GPU headers
using cudaError_t = int;
using cublasStatus_t = int;
constexpr int cudaSuccess = 0, CUBLAS_STATUS_SUCCESS = 0;
static const char* cudaGetErrorString(cudaError_t) { return "out of memory"; }

#include "../src/ik2/ik2_fatal.hpp"

static std::string read_all(int fd) {
    std::string s;
    char b[256];
    for (ssize_t n; (n = read(fd, b, sizeof b)) > 0;) s.append(b, (size_t) n);
    close(fd);
    return s;
}

static bool ends(const char* name, void (*fatal)(), const std::string& message) {
    int in[2], out[2], err[2];
    if (pipe(in) || pipe(out) || pipe(err)) return false;
    const pid_t pid = fork();
    if (pid < 0) return false;
    if (pid == 0) {
        dup2(in[0], 0);
        dup2(out[1], 1);
        dup2(err[1], 2);
        alarm(10);   // a hang ends as SIGALRM, not as status 1
        std::thread([] {
            std::string l;
            std::getline(std::cin, l);
        }).detach();
        while (ftrylockfile(stdin) == 0) {   // until the reader holds it
            funlockfile(stdin);
            std::this_thread::yield();
        }
        std::printf("T 42");   // no newline: only the flush gets it out
        fatal();
        _exit(0);
    }
    close(in[0]);
    close(out[1]);
    close(err[1]);
    const std::string o = read_all(out[0]), e = read_all(err[0]);
    int status = 0;
    waitpid(pid, &status, 0);
    close(in[1]);   // open until here: the reader never saw end of input
    const bool ok = WIFEXITED(status) && WEXITSTATUS(status) == 1 && o == "T 42" && e.rfind(message, 0) == 0;
    std::printf("%s %s (wait status %d, stdout \"%s\", stderr \"%s\")\n", ok ? "ok" : "FAIL", name, status, o.c_str(), e.c_str());
    return ok;
}

int main() {
    std::setvbuf(stdout, nullptr, _IOLBF, 0);
    bool ok = ends("CU", [] { CU(2); }, "strata-ik2: 2: out of memory (");
    ok &= ends("CB", [] { CB(3); }, "strata-ik2: 3: cuBLAS status 3 (line ");
    ok &= ends("die", [] { ik2::die("no tensor x"); }, "strata-ik2: no tensor x\n");
    return ok ? 0 : 1;
}
