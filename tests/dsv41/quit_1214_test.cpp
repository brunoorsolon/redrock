// Exercise the real 1214 stdin reader and serial error framing without a GPU or a model.
#include "../../third_party/strata-dsv41-1214/engine/src/dsv41/ds4_lines.hpp"
#include <unistd.h>

int main() {
    int in[2];
    if (pipe(in) != 0 || dup2(in[0], STDIN_FILENO) < 0) return 1;
    close(in[0]);
    alarm(3);
    Lines lines;
    auto reader = lines.start();
    auto send = [&](const std::string& s) {
        if (write(in[1], s.data(), s.size()) != (ssize_t)s.size()) std::_Exit(1);
    };
    send("GEN 1 1\nSTOP\n");
    {
        std::unique_lock<std::mutex> lk(lines.mu);
        lines.cv.wait(lk, [&] { return lines.stop.load(); });
    }
    std::string command;
    if (!lines.next(command) || command != "GEN 1 1" || !lines.stop.load()) std::_Exit(2);
    send("GEN 1 2\n");
    if (!lines.next(command) || command != "GEN 1 2" || lines.stop.load()) std::_Exit(3);

    FILE* reply = std::tmpfile();
    if (!reply) std::_Exit(4);
    prompt_error(reply, "", "bad prompt", 1);
    send("GEN 1 3\n");
    if (!lines.next(command) || command != "GEN 1 3") std::_Exit(5);
    std::fputs("T 42\n", reply);
    std::rewind(reply);
    char buf[64];
    if (!std::fgets(buf, sizeof buf, reply) || std::string(buf) != "ERR bad prompt\n" ||
        !std::fgets(buf, sizeof buf, reply) || std::string(buf) != "T 42\n") std::_Exit(6);
    std::fclose(reply);

    send("QUIT\r\nGEN 1 4\n");
    reader.join();  // the adapter keeps the writer open during shutdown
    close(in[1]);
    return lines.next(command) && command == "QUIT" && lines.stop.load() && !lines.next(command) ? 0 : 7;
}
