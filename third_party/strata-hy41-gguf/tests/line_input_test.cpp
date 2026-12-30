#include "hy4_line_input.h"
#include <cassert>
#include <chrono>
#include <cstring>
#include <thread>

int main() {
    int p[2]; assert(pipe(p) == 0);
    {
        hy4::LineInput input(p[0]); input.start();
        const char* data = "GEN 1 4\r\nSTOP\nQUIT\n";
        assert(write(p[1], data, strlen(data)) == (ssize_t)strlen(data));
        std::string line;
        assert(input.next(line) && line == "GEN 1 4");
        assert(input.next(line) && line == "QUIT");
        assert(input.stop.load());
        assert(!input.next(line));
    }
    close(p[0]); close(p[1]);
    assert(pipe(p) == 0);
    {
        hy4::LineInput input(p[0]); input.start();
        const char* data = "GEN 1 4\nSTOP\n";
        assert(write(p[1], data, strlen(data)) == (ssize_t)strlen(data));
        std::string line;
        assert(input.next(line) && line == "GEN 1 4");
        const auto limit = std::chrono::steady_clock::now() + std::chrono::seconds(2);
        while (!input.stop.load() && std::chrono::steady_clock::now() < limit) std::this_thread::yield();
        assert(input.stop.load());
        assert(write(p[1], "GEN 1 5\n", 8) == 8);
        assert(input.next(line) && line == "GEN 1 5" && !input.stop.load());
    }
    close(p[0]); close(p[1]);
    assert(pipe(p) == 0);
    { hy4::LineInput input(p[0]); input.start(); }
    close(p[0]); close(p[1]);
    assert(pipe(p) == 0);
    {
        hy4::LineInput input(p[0]); input.start();
        assert(write(p[1], "last", 4) == 4); close(p[1]);
        std::string line; assert(input.next(line) && line == "last"); assert(!input.next(line));
    }
    close(p[0]);
}
