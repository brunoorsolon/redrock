// The real 1017 protocol reader must join after QUIT without waiting for the adapter to close stdin.
#include "../../src/dsv41/ds4_lines.hpp"

#include <sys/wait.h>
#include <unistd.h>

int main() {
    int in[2];
    if (pipe(in) != 0) return 1;
    const pid_t child = fork();
    if (child < 0) return 1;
    if (child == 0) {
        close(in[1]);
        if (dup2(in[0], STDIN_FILENO) < 0) return 1;
        close(in[0]);
        alarm(3);
        strata::ds4::Lines lines;
        auto reader = lines.start();
        std::string command;
        const bool quit = lines.next(command) && command == "QUIT";
        reader.join();
        return quit && lines.stop.load() && !lines.next(command) ? 0 : 1;
    }
    close(in[0]);
    constexpr char commands[] = "QUIT\r\nGEN 1 1\n";
    const bool sent = write(in[1], commands, sizeof(commands) - 1) == sizeof(commands) - 1;
    int status = 0;
    const bool exited = waitpid(child, &status, 0) == child;
    close(in[1]);
    return sent && exited && WIFEXITED(status) && WEXITSTATUS(status) == 0 ? 0 : 1;
}
