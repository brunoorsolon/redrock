// The real Hy4 reader must not keep a fatal child alive while its stdin pipe remains open.
#include "../src/hy4flash/run/hy4_line_input.h"

#include <sys/wait.h>
#include <unistd.h>

int main() {
    if (hy4::LineInput::exit_if_reading(4) != 4) return 1;
    int in[2], out[2];
    if (pipe(in) || pipe(out)) return 1;
    const pid_t child = fork();
    if (child < 0) return 1;
    if (child == 0) {
        close(in[1]);
        close(out[0]);
        if (dup2(in[0], STDIN_FILENO) < 0 || dup2(out[1], STDOUT_FILENO) < 0) _exit(1);
        close(in[0]);
        close(out[1]);
        alarm(5);
        auto input = hy4::LineInput::start();
        while (ftrylockfile(stdin) == 0) {
            funlockfile(stdin);
            std::this_thread::yield();
        }
        std::fputs("ERR", stdout);
        std::exit(input->exit_if_reading(3));
    }
    close(in[0]);
    close(out[1]);
    int status = 0;
    bool exited = waitpid(child, &status, 0) == child;
    close(in[1]);
    char msg[4]{};
    const auto size = read(out[0], msg, sizeof msg);
    close(out[0]);
    return exited && WIFEXITED(status) && WEXITSTATUS(status) == 3 && size == 3 && std::string(msg) == "ERR" ? 0 : 1;
}
