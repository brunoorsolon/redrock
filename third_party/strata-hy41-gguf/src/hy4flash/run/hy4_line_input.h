#pragma once
#include <atomic>
#include <cerrno>
#include <condition_variable>
#include <deque>
#include <mutex>
#include <poll.h>
#include <string>
#include <thread>
#include <unistd.h>

namespace hy4 {
class LineInput {
    std::mutex mutex_;
    std::condition_variable ready_;
    std::deque<std::string> lines_;
    std::atomic<bool> closing_{false};
    bool eof_ = false;
    std::thread thread_;
    int fd_;

    bool push(std::string line) {
        while (!line.empty() && line.back() == '\r') line.pop_back();
        if (line == "STOP") { stop.store(true); return false; }
        const bool quit = line == "QUIT";
        // Only the reader can reset cancellation: STOP may already follow GEN in this read.
        if (quit || line.rfind("GEN ", 0) == 0) stop.store(quit);
        std::lock_guard<std::mutex> lock(mutex_);
        lines_.push_back(std::move(line));
        ready_.notify_one();
        return quit;
    }
public:
    std::atomic<bool> stop{false};
    explicit LineInput(int fd = STDIN_FILENO) : fd_(fd) {}
    ~LineInput() { closing_.store(true); if (thread_.joinable()) thread_.join(); }
    void start() {
        thread_ = std::thread([this] {
            std::string pending;
            while (!closing_.load()) {
                pollfd p{fd_, POLLIN, 0};
                int result = poll(&p, 1, 100);
                if (result < 0 && errno == EINTR) continue;
                if (result < 0) break;
                if (!result) continue;
                char buf[4096];
                ssize_t n = read(fd_, buf, sizeof(buf));
                if (n < 0 && errno == EINTR) continue;
                if (n <= 0) { if (!pending.empty()) push(std::move(pending)); break; }
                bool quit = false;
                for (ssize_t i = 0; i < n; ++i) {
                    if (buf[i] == '\n') { quit = push(std::move(pending)); pending.clear(); if (quit) break; }
                    else pending += buf[i];
                }
                if (quit) break;
            }
            std::lock_guard<std::mutex> lock(mutex_);
            eof_ = true;
            ready_.notify_all();
        });
    }
    bool next(std::string& out) {
        std::unique_lock<std::mutex> lock(mutex_);
        ready_.wait(lock, [this] { return !lines_.empty() || eof_; });
        if (lines_.empty()) return false;
        out = std::move(lines_.front());
        lines_.pop_front();
        return true;
    }
};
}
