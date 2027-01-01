// UnbiasedStrata: the engine as a child process.
//
// The engines (`strata`, `strata-poly`) speak lines over stdin/stdout: `GEN <max_new> key=value... <id,id,...>` in,
// `T <id>` per token, `PP`, `RESUME`, `DONE ...`, `ERR ...` out, `STOP` to cancel, `QUIT` to end (docs/PROTOCOL.md).
// This class owns one such child. It never blocks longer than the caller allows: the server
// loop polls it between tasks so a cancel from a disconnected client is seen within the poll interval.
#pragma once

#include <algorithm>
#include <atomic>
#include <cerrno>
#include <charconv>
#include <cmath>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <map>
#include <optional>
#include <sstream>
#include <string>
#include <vector>

#include <fcntl.h>
#include <poll.h>
#include <sys/wait.h>
#include <unistd.h>

namespace strata_frontend {

// Reap a dead child: kill(pid, 0) would report a zombie as alive. The pid slot is shared with quit() on another
// thread (the supervisor polls this while a SIGTERM handler shuts down), so it is read once and cleared by
// compare-exchange. Nothing here or in quit() may pass a pid that is not > 0 to kill(): kill(-1, SIGKILL) kills every
// process the user owns (it took out two whole login sessions on 2026-10-17).
inline bool child_running(std::atomic<pid_t> & pid_slot, std::string & why) {
    pid_t pid = pid_slot.load();
    if (pid <= 0) {
        return false;
    }
    int status = 0;
    const pid_t result = ::waitpid(pid, &status, WNOHANG);
    if (result == 0 || (result < 0 && errno == EINTR)) {
        return true;
    }
    if (result < 0) {
        why = std::string("waitpid: ") + std::strerror(errno);
    } else if (WIFSIGNALED(status)) {
        why = "engine killed by signal " + std::to_string(WTERMSIG(status));
    } else if (WIFEXITED(status)) {
        why = "engine exited with code " + std::to_string(WEXITSTATUS(status));
    } else {
        why = "engine exited unexpectedly";
    }
    pid_slot.compare_exchange_strong(pid, -1);
    return false;
}

// One line from the engine, already classified.
struct EngineLine {
    enum Kind { NONE, TOKEN, PP, RESUME, REUSED, DONE, ERR, INFO, OTHER, EOF_ } kind = NONE;
    std::string raw;
    int32_t token = -1;
    // PP <done> <total> [<ms> <tok/s>]
    long long pp_done = 0, pp_total = 0;
    // RESUME <n> / REUSED <n>
    long long n = 0;
    // DONE <generated> <prompt> <prompt_ms> <decode_ms> <finish> [<drafts_accepted> <drafts_offered> <reused> ...]
    long long produced = 0, prompt_n = 0, draft_accepted = 0, draft_offered = 0, reused = 0;
    double prompt_ms = 0, decode_ms = 0;
    std::string finish;   // stop | length | cancel | nonfinite
    std::string message;  // ERR text
};

enum class BatchProtocol { strata_bgen_v1, poly_bgen_v1, poly_qwen4_bgen_v1 };

struct BatchCapacity {
    BatchProtocol protocol;
    int requested_slots;
    int effective_slots;
    long long context_per_sequence; // independent limit, not a shared token pool
};

// Scoped to one Engine; slot_use keeps its bindings distinct even across child restarts.
struct BatchOwner {
    uint64_t request_id;
    int slot;
    uint64_t slot_use;
    bool operator==(const BatchOwner &) const = default;
};

struct BatchTimeouts {
    int write_ms = 5000;
    int decode_ms = 30000;
    int admission_ms = 600000; // upstream BGEN quarantine; prompt pieces can take much longer than a decode step
};

struct BatchEvent {
    enum Kind { progress, token, admitted, done, rejected, lost_sync } kind;
    std::optional<BatchOwner> owner; // absent only for loss when no requests remain
    EngineLine line; // typed payload only; no untrusted raw records
};

class Engine {
public:
    explicit Engine(BatchTimeouts timeouts = {}) : batch_timeouts_(timeouts) {}
    Engine(const Engine &) = delete;
    Engine & operator=(const Engine &) = delete;
    ~Engine() { quit(); }

    // fork+exec `executable` with `args` (args[0] is argv[0]). Must be called before any thread exists.
    bool start(const std::string & executable, std::vector<std::string> args, std::string & err, int requested_batch_slots = 0) {
        if ((requested_batch_slots || requested_batch_slots_) && (in_fd_ >= 0 || out_fd_ >= 0 || pid_ > 0)) {
            err = "quit the previous child before starting a new batch transport";
            return false;
        }
        ready_ = can_stop_ = busy_ = false;
        batch_failed_ = false;
        batch_slots_.clear();
        batch_events_.clear();
        admitting_slot_.reset();
        batch_admission_began_ = batch_admission_elapsed_ = 0;
        max_context_ = 0;
        info_.clear();
        buf_.clear();
        batch_capacity_.reset();
        invalid_batch_info_ = false;
        requested_batch_slots_ = requested_batch_slots;
        for (size_t i = 1; i < args.size(); ++i) {
            const auto & arg = args[i];
            const auto name = arg.substr(0, arg.find('='));
            if (name == "--batch" || name == "--slots" || name == "--parallel") {
                err = "child capacity conflicts with adapter --parallel; remove " + arg + " from the engine options";
                return false;
            }
            if (requested_batch_slots && (name == "--batch-mtp" || name == "--batch-groups")) {
                err = "adapter --parallel does not support " + arg;
                return false;
            }
        }
        if (requested_batch_slots != 0) {
            if (requested_batch_slots < 2 || requested_batch_slots > 8) {
                err = "BGEN launch requires 2 to 8 batch slots";
                return false;
            }
            const char * batch_mtp = std::getenv("STRATA_BATCH_MTP");
            if (batch_mtp && batch_mtp[0] && batch_mtp[0] != '0') {
                err = "adapter --parallel does not support STRATA_BATCH_MTP";
                return false;
            }
            args.insert(args.end(), {"--batch", std::to_string(requested_batch_slots)});
        }
        int to_child[2], from_child[2];
        if (::pipe(to_child) != 0) {
            err = std::string("pipe: ") + std::strerror(errno);
            return false;
        }
        if (::pipe(from_child) != 0) {
            err = std::string("pipe: ") + std::strerror(errno);
            ::close(to_child[0]); ::close(to_child[1]);
            return false;
        }
        if (requested_batch_slots_ && ::fcntl(to_child[1], F_SETFL, O_NONBLOCK) < 0) {
            err = std::string("batch pipe: ") + std::strerror(errno);
            ::close(to_child[0]); ::close(to_child[1]); ::close(from_child[0]); ::close(from_child[1]);
            return false;
        }
        const pid_t pid = ::fork();
        if (pid < 0) {
            err = std::string("fork: ") + std::strerror(errno);
            ::close(to_child[0]); ::close(to_child[1]); ::close(from_child[0]); ::close(from_child[1]);
            return false;
        }
        if (pid == 0) {
            ::dup2(to_child[0], STDIN_FILENO);
            ::dup2(from_child[1], STDOUT_FILENO);
            ::close(to_child[0]); ::close(to_child[1]); ::close(from_child[0]); ::close(from_child[1]);
            std::vector<char *> argv;
            for (const std::string & a : args) {
                argv.push_back(const_cast<char *>(a.c_str()));
            }
            argv.push_back(nullptr);
            ::execv(executable.c_str(), argv.data());
            std::fprintf(stderr, "unbiased-strata: could not start the engine %s: %s\n", executable.c_str(), std::strerror(errno));
            ::_exit(127);
        }
        pid_ = pid;
        ::close(to_child[0]);
        ::close(from_child[1]);
        in_fd_  = to_child[1];
        out_fd_ = from_child[0];
        alive_  = true;
        return true;
    }

    // Reads start-up lines until READY. Loading a model takes minutes; `timeout_s` bounds the wait (<= 0: forever).
    // `READY <max_context> [stop]`: the context the engine actually allocated (its VRAM plan may lower the request);
    // `stop` means it honours STOP mid-request. For BGEN opt-in, require the child's protocol marker
    // and a consistent INFO capacity before publishing readiness.
    bool wait_ready(std::string & err, int timeout_s = 0) {
        const int64_t deadline = timeout_s > 0 ? now_ms() + (int64_t) timeout_s * 1000 : 0;
        std::string line;
        while (true) {
            int wait_ms = 1000;
            if (deadline) {
                const int64_t left = deadline - now_ms();
                if (left <= 0) {
                    err = "the engine did not become ready within " + std::to_string(timeout_s) + " s";
                    return false;
                }
                wait_ms = (int) std::min<int64_t>(left, 1000);
            }
            const int rc = read_line(line, wait_ms, requested_batch_slots_ != 0);
            if (rc < 0) {
                err = "the engine exited before it was ready (its messages are above)";
                return false;
            }
            if (rc == 0) {
                continue;
            }
            if (line.rfind("READY", 0) == 0) {
                if (requested_batch_slots_ != 0) {
                    if (!negotiate_batch(line, err)) return false;
                } else {
                    char stop[16] = {0};
                    long long ctx = 0;
                    std::sscanf(line.c_str(), "READY %lld %15s", &ctx, stop);
                    max_context_ = ctx;
                    can_stop_ = std::strcmp(stop, "stop") == 0;
                }
                ready_ = true;
                return true;
            }
            if (line.rfind("INFO ", 0) == 0) {
                parse_info(line.substr(5));
                continue;
            }
            if (line.rfind("ERR", 0) == 0) {
                err = line.size() > 4 ? line.substr(4) : "the engine reported an error";
                return false;
            }
            if (line.rfind("FATAL", 0) == 0) {
                err = line;
                return false;
            }
            // anything else before READY is chatter on stdout; the engine's log is on stderr
        }
    }

    // Writes one request line. `header` is `GEN <max_new> key=value...` or `GENI <max_new> key=value... <file>`.
    bool send_request(const std::string & header, const std::vector<int32_t> & ids) {
        if (requested_batch_slots_ != 0) return false;
        busy_ = true;
        return send(request_line(header, ids));
    }

    // One transport loop owns submissions and reads. Only one BGEN can own the untagged admission stream.
    // nullopt means not submitted. A write failure after reserving an owner is reported through lost_sync.
    std::optional<BatchOwner> send_batch_request(uint64_t request_id, int slot, int32_t max_new,
                                                 const std::string & options, const std::vector<int32_t> & ids) {
        if (!batch_capacity() || admitting_slot_ || !batch_events_.empty() || slot < 0 ||
            static_cast<size_t>(slot) >= batch_slots_.size() ||
            batch_slots_[slot] || max_new < 1 || ids.empty() || options.find_first_of("\r\n\0", 0, 3) != std::string::npos ||
            std::any_of(batch_slots_.begin(), batch_slots_.end(), [request_id](const auto & active) {
                return active && active->owner.request_id == request_id;
            })) return std::nullopt;
        const BatchOwner owner{request_id, slot, ++batch_slot_use_};
        batch_admission_began_ = now_ms();
        batch_slots_[slot] = BatchSlot{owner, max_new, static_cast<long long>(ids.size()), batch_admission_began_};
        admitting_slot_ = slot;
        std::string header = "BGEN " + std::to_string(slot) + ' ' + std::to_string(max_new);
        if (!options.empty()) header += ' ' + options;
        if (!send(request_line(header, ids))) lose_batch_sync("could not write BGEN (child input blocked or closed)");
        else batch_slots_[slot]->last_progress = now_ms();
        return owner;
    }

    // Only the transport loop can stop a matching owner, never a bare slot or a replacement child.
    bool stop_batch_request(const BatchOwner & owner) {
        if (!batch_capacity() || owner.slot < 0 || static_cast<size_t>(owner.slot) >= batch_slots_.size()) return false;
        auto & slot = batch_slots_[owner.slot];
        if (!slot || slot->owner != owner) return false;
        if (!slot->stop_requested_at) slot->stop_requested_at = now_ms();
        return true;
    }

    // Timeout returns nullopt. After loss, emits one terminal failure for each outstanding owner (or an
    // ownerless failure if idle), then emits nothing further. The caller must retire the child.
    std::optional<BatchEvent> next_batch_event(int timeout_ms) {
        if (!batch_capacity_) return std::nullopt;
        const int64_t deadline = now_ms() + timeout_ms;
        while (!batch_failed_ && batch_events_.empty()) {
            if (!batch_control()) break;
            std::string line;
            const int rc = read_line(line, static_cast<int>(std::max<int64_t>(0, deadline - now_ms())), true);
            if (rc == 0) return std::nullopt;
            if (rc < 0) {
                lose_batch_sync("engine output closed or was truncated");
                break;
            }
            if (line.rfind("TTRACE ", 0) == 0 && batch_capacity_->protocol == BatchProtocol::poly_qwen4_bgen_v1) {
                if (now_ms() >= deadline) return std::nullopt;
                continue; // optional Qwen4 diagnostics, not request payloads
            }
            if (auto event = route_batch_line(line)) return event;
        }
        if (batch_events_.empty()) return std::nullopt;
        auto event = std::move(batch_events_.front());
        batch_events_.pop_front();
        return event;
    }

    // Asks the engine to end the current request. Its output continues until a DONE with finish=cancel.
    bool stop() {
        return requested_batch_slots_ == 0 && send("STOP\n");
    }

    // One classified line, waiting at most `timeout_ms` (0: only what is buffered). Returns false on timeout.
    // kind == EOF_ when the engine closed its stdout (it exited).
    bool next_line(EngineLine & out, int timeout_ms) {
        if (requested_batch_slots_ != 0) return false;
        std::string line;
        const int rc = read_line(line, timeout_ms);
        if (rc == 0) {
            return false;
        }
        out = EngineLine{};
        out.raw = line;
        if (rc < 0) {
            out.kind = EngineLine::EOF_;
            return true;
        }
        classify(line, out);
        if (out.kind == EngineLine::DONE || out.kind == EngineLine::ERR) {
            busy_ = false;
        }
        return true;
    }

    // One command between requests with a one-line reply whose first word is `reply_prefix` (`STATS`, `VRAM`).
    bool command(const std::string & line, const char * reply_prefix, std::string & reply, std::string & err, int timeout_ms = 5000) {
        if (requested_batch_slots_ != 0) { err = "serial command unavailable on the batch transport"; return false; }
        if (!alive_) { err = "the engine is not running"; return false; }
        if (!send(line + "\n")) { err = "the engine is not running"; return false; }
        std::string got;
        const int64_t deadline = now_ms() + timeout_ms;
        while (true) {
            const int64_t left = deadline - now_ms();
            if (left <= 0) { err = "no reply from the engine"; return false; }
            const int rc = read_line(got, (int) left);
            if (rc < 0) { err = "the engine exited"; return false; }
            if (rc == 0) { continue; }
            if (got.rfind(reply_prefix, 0) == 0) { reply = got; return true; }
            if (got.rfind("ERR", 0) == 0) { err = got.size() > 4 ? got.substr(4) : "the engine reported an error"; return false; }
        }
    }

    // Only the batch loop reaps its child; the supervisor can notice death even if another process holds the pipe.
    bool batch_child_exited() const {
        const pid_t pid = pid_.load();
        siginfo_t info{};
        if (pid <= 0) return true;
        return ::waitid(P_PID, pid, &info, WEXITED | WNOHANG | WNOWAIT) == 0 ? info.si_pid != 0 : errno == ECHILD;
    }

    // Serial shutdown keeps the existing QUIT grace period.
    void quit(bool lost_batch = false) {
        if (requested_batch_slots_) {
            quit_batch(lost_batch);
            return;
        }
        // Take the pid out of the shared slot first: from here only this call owns the child, and kill() below
        // targets this positive local copy, never the slot (which reads -1 once the supervisor has reaped it).
        const pid_t pid = pid_.exchange(-1);
        if (pid > 0) {
            send("QUIT\n");
            int status = 0;
            pid_t reaped = 0;
            for (int i = 0; i < 100 && (reaped = ::waitpid(pid, &status, WNOHANG)) == 0; ++i) {
                ::usleep(100 * 1000);
            }
            if (reaped == 0) {   // still running; -1 means another thread already reaped it
                ::kill(pid, SIGKILL);
                ::waitpid(pid, &status, 0);
            }
        }
        if (in_fd_  >= 0) { ::close(in_fd_);  in_fd_  = -1; }
        if (out_fd_ >= 0) { ::close(out_fd_); out_fd_ = -1; }
        alive_ = false;
    }

    // Non-blocking: has the child exited? `why` names the signal or code.
    bool reap_exit(std::string & why) {
        if (child_running(pid_, why)) {
            return false;
        }
        alive_ = false;
        return true;
    }

    bool alive() const { return alive_; }
    bool busy()  const {
        return busy_ || std::any_of(batch_slots_.begin(), batch_slots_.end(), [](const auto & slot) { return slot.has_value(); });
    }
    bool ready() const { return ready_; }
    bool can_stop() const { return can_stop_; }
    long long max_context() const { return max_context_; }
    std::optional<BatchCapacity> batch_capacity() const { return alive_ && !batch_failed_ ? batch_capacity_ : std::nullopt; }
    const std::map<std::string, std::string> & info() const { return info_; }
    pid_t pid() const { return pid_; }

    static int64_t now_ms() {
        struct timespec ts;
        ::clock_gettime(CLOCK_MONOTONIC, &ts);
        return (int64_t) ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
    }

private:
    struct BatchSlot {
        BatchOwner owner;
        int32_t max_new;
        long long prompt_n;
        int64_t last_progress;
        long long pp_done = -1;
        long long produced = 0;
        bool saw_resume = false;
        bool saw_reused = false;
        int64_t stop_requested_at = 0;
        bool admission_stop_sent = false;
        int64_t decode_stopped_at = 0;
        int32_t first_token = -1;
        std::optional<EngineLine> admission_done{};
    };

    static std::string request_line(std::string req, const std::vector<int32_t> & ids) {
        req.reserve(req.size() + ids.size() * 7 + 2);
        req += ' ';
        for (size_t i = 0; i < ids.size(); ++i) {
            if (i) req += ',';
            req += std::to_string(ids[i]);
        }
        return req + '\n';
    }

    template <typename Int>
    static bool parse_decimal(const std::string & text, Int & value) {
        const auto end = text.data() + text.size();
        const auto result = std::from_chars(text.data(), end, value);
        return result.ec == std::errc{} && result.ptr == end && value >= 0;
    }

    static bool parse_batch_time(const std::string & text, double & value) {
        return parse_decimal(text, value) && std::isfinite(value);
    }

    bool batch_finish(const std::string & finish) const {
        return finish == "stop" || finish == "length" || finish == "cancel" ||
               (finish == "nonfinite" && batch_capacity_->protocol == BatchProtocol::strata_bgen_v1);
    }

    int64_t batch_decode_clock(int64_t now) const {
        return (admitting_slot_ ? batch_admission_began_ : now) - batch_admission_elapsed_;
    }

    void end_batch_admission() {
        batch_admission_elapsed_ += now_ms() - batch_admission_began_;
        admitting_slot_.reset();
    }

    bool batch_control() {
        for (auto & slot : batch_slots_) {
            if (!slot) continue;
            const auto now = now_ms();
            if (slot->stop_requested_at && now - slot->stop_requested_at >= batch_timeouts_.admission_ms) {
                lose_batch_sync("cancelled batch request did not reach a terminal record before its deadline");
                return false;
            }
            if (admitting_slot_ == slot->owner.slot) {
                if (now - slot->last_progress >= batch_timeouts_.admission_ms) {
                    lose_batch_sync("batch admission made no progress before its deadline");
                    return false;
                }
                // The reader sets STOP asynchronously; RESUME proves this producer has cleared the previous STOP.
                if (slot->stop_requested_at && slot->saw_resume && !slot->produced &&
                    !slot->admission_done && !slot->admission_stop_sent) {
                    if (!send("STOP\n")) {
                        lose_batch_sync("could not write admission STOP");
                        return false;
                    }
                    slot->admission_stop_sent = true;
                    slot->last_progress = now_ms();
                }
            } else {
                // A prefill may not step its peers until a prompt boundary. Only its admission clock runs then.
                const auto since = slot->decode_stopped_at ? slot->decode_stopped_at : slot->last_progress;
                if (batch_decode_clock(now) - since >= batch_timeouts_.decode_ms) {
                    lose_batch_sync(slot->decode_stopped_at ? "BSTOP did not reach BDONE before its deadline"
                                                           : "batch decode made no progress before its deadline");
                    return false;
                }
                if (slot->stop_requested_at && !slot->decode_stopped_at) {
                    // BSTOP and the next BGEN are FIFO on stdin even if BDONE is already in flight.
                    if (!send("BSTOP " + std::to_string(slot->owner.slot) + '\n')) {
                        lose_batch_sync("could not write BSTOP");
                        return false;
                    }
                    slot->decode_stopped_at = batch_decode_clock(now_ms());
                }
            }
        }
        return true;
    }

    void lose_batch_sync(const char * reason) {
        batch_failed_ = true;
        EngineLine line;
        line.kind = EngineLine::ERR;
        line.message = std::string("lost synchronization with batch child: ") + reason;
        for (auto & slot : batch_slots_) {
            if (slot) batch_events_.push_back({BatchEvent::lost_sync, slot->owner, line});
            slot.reset();
        }
        if (batch_events_.empty()) batch_events_.push_back({BatchEvent::lost_sync, std::nullopt, line});
        admitting_slot_.reset();
    }

    std::optional<BatchEvent> route_batch_line(const std::string & wire) {
        std::istringstream input(wire);
        std::string tag, extra;
        input >> tag;
        const auto number = [&](auto & value) {
            std::string text;
            return (input >> text) && parse_decimal(text, value);
        };
        const auto time = [&](double & value) {
            std::string text;
            return (input >> text) && parse_batch_time(text, value);
        };
        const auto end = [&] { return !(input >> extra); };
        const auto lost = [&](const char * reason) -> std::optional<BatchEvent> {
            lose_batch_sync(reason);
            return std::nullopt;
        };
        EngineLine line;
        if (tag == "BT" || tag == "BDONE") {
            int slot = -1;
            if (!number(slot) || static_cast<size_t>(slot) >= batch_slots_.size() || !batch_slots_[slot] ||
                admitting_slot_ == slot) return lost("unowned slot record");
            auto & active = *batch_slots_[slot];
            const auto owner = active.owner;
            if (tag == "BT") {
                if (!number(line.token) || !end() || active.produced >= active.max_new) return lost("invalid BT");
                ++active.produced;
                active.last_progress = batch_decode_clock(now_ms());
                line.kind = EngineLine::TOKEN;
                return BatchEvent{BatchEvent::token, owner, std::move(line)};
            }
            double slot_ms = 0;
            if (!number(line.produced) || !(input >> line.finish) || !batch_finish(line.finish) ||
                !time(slot_ms) || !end() || line.produced != active.produced) return lost("invalid BDONE");
            if (line.finish == "cancel" && !active.decode_stopped_at) return lost("unexpected slot cancellation");
            // BDONE counts the first token but times only the slot. Keep admission prompt/cache accounting.
            EngineLine done = std::move(*active.admission_done);
            done.produced = line.produced;
            done.finish = std::move(line.finish);
            done.decode_ms += slot_ms;
            if (!std::isfinite(done.decode_ms)) return lost("invalid combined decode time");
            batch_slots_[slot].reset();
            return BatchEvent{BatchEvent::done, owner, std::move(done)};
        }

        if (!admitting_slot_) return lost("unowned control record");
        auto & admission = *batch_slots_[*admitting_slot_];
        const auto owner = admission.owner;
        if (tag == "BADM") {
            int slot = -1, continues = -1;
            if (!number(slot) || slot != owner.slot || !number(continues) || continues > 1 || !end() ||
                !admission.admission_done || (continues && (admission.produced != 1 || admission.max_new <= 1 ||
                                                           admission.admission_done->finish != "length"))) {
                return lost("invalid BADM");
            }
            end_batch_admission();
            admission.last_progress = batch_decode_clock(now_ms());
            BatchEvent outcome{BatchEvent::admitted, owner, {}};
            const int32_t first_token = admission.first_token;
            if (!continues) {
                outcome.kind = BatchEvent::done;
                outcome.line = std::move(*admission.admission_done);
                batch_slots_[slot].reset();
            }
            // Validate the untagged T against DONE and the slot-tagged BADM before publishing it.
            if (first_token < 0) return outcome;
            batch_events_.push_back(std::move(outcome));
            line.kind = EngineLine::TOKEN;
            line.token = first_token;
            return BatchEvent{BatchEvent::token, owner, std::move(line)};
        }
        if (admission.admission_done) return lost("expected BADM after admission DONE");
        if (tag == "ERR") {
            // Only explicit admission refusals are owned. A bare step/engine failure can arrive during prefill.
            const auto no_slot = "ERR BGEN: no such free slot (--batch " +
                std::to_string(batch_capacity_->effective_slots) + ") or a bad max_new";
            const auto context_full = "ERR prompt (" + std::to_string(admission.prompt_n) +
                " tokens) + max_new (1) exceeds the context (" + std::to_string(max_context_) + ')';
            if (admission.saw_resume || !(wire == no_slot || wire == context_full || wire == "ERR bad request" ||
                wire.rfind("ERR bad request: ", 0) == 0 || wire == "ERR a token id is outside the vocabulary")) {
                return lost("ambiguous engine error");
            }
            line.kind = EngineLine::ERR;
            line.message = "batch admission refused";
            batch_slots_[owner.slot].reset();
            end_batch_admission();
            return BatchEvent{BatchEvent::rejected, owner, std::move(line)};
        }
        if (tag == "RESUME") {
            if (admission.saw_resume || !number(line.n) || line.n > admission.prompt_n || !end()) {
                return lost("invalid RESUME");
            }
            admission.saw_resume = true;
            admission.last_progress = now_ms();
            line.kind = EngineLine::RESUME;
            return BatchEvent{BatchEvent::progress, owner, std::move(line)};
        }
        if (!admission.saw_resume) return lost("expected RESUME to start admission");
        if (tag == "DONE") {
            if (!number(line.produced) || line.produced != admission.produced || !number(line.prompt_n) ||
                line.prompt_n != admission.prompt_n || !time(line.prompt_ms) || !time(line.decode_ms) ||
                !(input >> line.finish) || !batch_finish(line.finish)) return lost("invalid admission DONE");
            if (line.finish == "cancel" && !admission.admission_stop_sent) return lost("unexpected admission cancellation");
            // All retained loops send these positional counters. Strata adds optional lookup stats and two keys.
            long long stats = 0;
            double file_mb = 0;
            if (!number(line.draft_accepted) || !number(line.draft_offered) || !number(line.reused) ||
                line.draft_accepted > line.draft_offered || line.reused > line.prompt_n ||
                !number(stats) || !number(stats) || !number(stats) || !number(stats) || !time(file_mb) ||
                !number(stats) || !number(stats)) return lost("invalid DONE counters");
            if (batch_capacity_->protocol == BatchProtocol::strata_bgen_v1) {
                const auto key = [&](const std::string & prefix) {
                    return extra.starts_with(prefix) && parse_decimal(extra.substr(prefix.size()), stats);
                };
                input >> extra;
                if (!extra.starts_with("chunk=")) {
                    if (!parse_decimal(extra, stats) || !number(stats) || !number(stats) || !number(stats) ||
                        !number(stats) || !(input >> extra)) return lost("invalid DONE lookup counters");
                }
                if (!key("chunk=") || !(input >> extra) || !key("experts_streamed=")) return lost("invalid DONE telemetry");
            }
            if (!end()) return lost("unexpected DONE suffix");
            line.kind = EngineLine::DONE;
            admission.admission_done = std::move(line);
            admission.last_progress = now_ms();
            return std::nullopt;
        }
        if (tag == "T") {
            if (admission.produced != 0 || !number(line.token) || !end()) return lost("invalid admission T");
            ++admission.produced;
            admission.first_token = line.token;
            admission.last_progress = now_ms();
            return std::nullopt;
        }
        if (admission.produced) return lost("unexpected control record after admission token");
        if (tag == "PP") {
            double ms = 0, rate = 0;
            if (!number(line.pp_done) || !number(line.pp_total) || line.pp_done > line.pp_total ||
                line.pp_total != admission.prompt_n || !time(ms) || !time(rate) || !end()) return lost("invalid PP");
            line.kind = EngineLine::PP;
            if (line.pp_done > admission.pp_done) {
                admission.pp_done = line.pp_done;
                admission.last_progress = now_ms();
            }
        } else if (tag == "REUSED" && batch_capacity_->protocol == BatchProtocol::strata_bgen_v1) {
            if (admission.saw_reused || !number(line.n) || line.n > admission.prompt_n || !end()) return lost("invalid REUSED");
            admission.saw_reused = true;
            admission.last_progress = now_ms();
            line.kind = EngineLine::REUSED;
        } else {
            return lost("unexpected batch record");
        }
        return BatchEvent{BatchEvent::progress, owner, std::move(line)};
    }

    bool negotiate_batch(const std::string & line, std::string & err) {
        std::istringstream ready(line);
        std::string tag, context, stop, marker, extra;
        if (!(ready >> tag >> context >> stop >> marker) || tag != "READY" || stop != "stop" || ready >> extra) {
            err = "batch opt-in refused: expected an explicit BGEN READY record";
            return false;
        }
        BatchProtocol protocol;
        if (marker == "batch=strata-bgen-v1") protocol = BatchProtocol::strata_bgen_v1;
        else if (marker == "batch=poly-bgen-v1") protocol = BatchProtocol::poly_bgen_v1;
        else if (marker == "batch=poly-qwen4-bgen-v1") protocol = BatchProtocol::poly_qwen4_bgen_v1;
        else {
            err = "batch opt-in refused: unsupported child batch protocol";
            return false;
        }
        const auto ctx_info = info_.find("context");
        const auto slots_info = info_.find("batch_slots");
        long long ctx = 0, info_ctx = 0;
        int slots = 0;
        if (invalid_batch_info_ || ctx_info == info_.end() || slots_info == info_.end() ||
            !parse_decimal(context, ctx) || ctx <= 0 || ctx > INT32_MAX ||
            !parse_decimal(ctx_info->second, info_ctx) || ctx != info_ctx ||
            !parse_decimal(slots_info->second, slots) || slots > requested_batch_slots_) {
            err = "batch opt-in refused: malformed or contradictory startup capacity";
            return false;
        }
        if (slots < 2) {
            err = "batch opt-in refused: engine admitted " + std::to_string(slots) + " of " +
                  std::to_string(requested_batch_slots_) + " requested slots (at least two required)";
            return false;
        }
        max_context_ = ctx;
        can_stop_ = true;
        batch_capacity_ = BatchCapacity{protocol, requested_batch_slots_, slots, ctx};
        batch_slots_.resize(slots);
        return true;
    }

    void quit_batch(bool lost_batch) {
        const pid_t pid = pid_.exchange(-1);
        if (pid > 0 && !lost_batch) send("QUIT\n");
        if (in_fd_ >= 0) { ::close(in_fd_); in_fd_ = -1; }
        if (out_fd_ >= 0) { ::close(out_fd_); out_fd_ = -1; }
        alive_ = false;
        if (pid <= 0) return;
        const auto reap = [pid] {
            const auto deadline = now_ms() + 1000;
            do {
                const auto rc = ::waitpid(pid, nullptr, WNOHANG);
                if (rc == pid || (rc < 0 && errno == ECHILD)) return true;
                ::usleep(10000);
            } while (now_ms() < deadline);
            return false;
        };
        if (!lost_batch && reap()) return;
        ::kill(pid, SIGKILL);
        if (!reap()) {
            // A kernel-blocked child may not become waitable yet. Keep ownership and forbid replacement.
            pid_ = pid;
            std::fprintf(stderr, "unbiased-strata: batch child %ld was not reaped after SIGKILL\n", static_cast<long>(pid));
        }
    }

    bool send(const std::string & s) {
        if (in_fd_ < 0) {
            return false;
        }
        const auto deadline = requested_batch_slots_ ? now_ms() + batch_timeouts_.write_ms : 0;
        size_t off = 0;
        while (off < s.size()) {
            if (deadline && now_ms() >= deadline) break;
            const ssize_t n = ::write(in_fd_, s.data() + off, s.size() - off);
            if (n < 0 && deadline && (errno == EAGAIN || errno == EWOULDBLOCK)) {
                struct pollfd pfd = { in_fd_, POLLOUT, 0 };
                const auto rc = ::poll(&pfd, 1, static_cast<int>(std::max<int64_t>(0, deadline - now_ms())));
                if (rc > 0 && (pfd.revents & POLLOUT)) continue;
                if (rc < 0 && errno == EINTR) continue;
                break;
            }
            if (n < 0 && errno == EINTR) {
                continue;
            }
            if (n <= 0) break;
            off += (size_t) n;
        }
        if (off == s.size()) return true;
        alive_ = false;
        return false;
    }

    // 1: a line; 0: timeout; -1: EOF/error
    int read_line(std::string & line, int timeout_ms, bool require_newline = false) {
        const int64_t deadline = now_ms() + timeout_ms;
        while (true) {
            const size_t nl = buf_.find('\n');
            if (require_newline && std::min(nl, buf_.size()) > 65536) return -1;
            if (nl != std::string::npos) {
                line.assign(buf_, 0, nl);
                buf_.erase(0, nl + 1);
                while (!line.empty() && line.back() == '\r') {
                    line.pop_back();
                }
                return 1;
            }
            if (out_fd_ < 0) {
                return -1;
            }
            int wait = timeout_ms <= 0 ? 0 : (int) std::max<int64_t>(0, deadline - now_ms());
            struct pollfd pfd = { out_fd_, POLLIN, 0 };
            const int pr = ::poll(&pfd, 1, wait);
            if (pr < 0) {
                if (errno == EINTR) {
                    continue;
                }
                alive_ = false;
                return -1;
            }
            if (pr == 0) {
                return 0;
            }
            char chunk[65536];
            const ssize_t n = ::read(out_fd_, chunk, sizeof chunk);
            if (n < 0 && errno == EINTR) {
                continue;
            }
            if (n <= 0) {
                // EOF: the engine closed stdout. Hand out what is buffered without a newline, then -1.
                if (!require_newline && !buf_.empty()) {
                    line.swap(buf_);
                    buf_.clear();
                    return 1;
                }
                alive_ = false;
                return -1;
            }
            buf_.append(chunk, (size_t) n);
        }
    }

    void parse_info(const std::string & kv) {
        size_t i = 0;
        while (i < kv.size()) {
            while (i < kv.size() && kv[i] == ' ') ++i;
            const size_t j = kv.find(' ', i);
            const std::string tok = kv.substr(i, j == std::string::npos ? std::string::npos : j - i);
            const size_t eq = tok.find('=');
            const std::string key = tok.substr(0, eq);
            if (requested_batch_slots_ != 0 && (key == "context" || key == "batch_slots") &&
                (eq == std::string::npos || info_.count(key) != 0)) {
                invalid_batch_info_ = true;
            }
            if (eq != std::string::npos) {
                info_[key] = tok.substr(eq + 1);
            }
            if (j == std::string::npos) break;
            i = j + 1;
        }
    }

    static void classify(const std::string & line, EngineLine & out) {
        if (line.size() > 2 && line[0] == 'T' && line[1] == ' ') {
            out.kind  = EngineLine::TOKEN;
            out.token = (int32_t) std::atoi(line.c_str() + 2);
        } else if (line.rfind("DONE ", 0) == 0) {
            char finish[32] = {0};
            // DONE <generated> <prompt> <prompt_ms> <decode_ms> <finish> <drafts_accepted> <drafts_offered> <reused> ...
            const int got = std::sscanf(line.c_str(), "DONE %lld %lld %lf %lf %31s %lld %lld %lld", &out.produced, &out.prompt_n,
                                        &out.prompt_ms, &out.decode_ms, finish, &out.draft_accepted, &out.draft_offered, &out.reused);
            out.kind   = EngineLine::DONE;
            out.finish = got >= 5 ? finish : "stop";
        } else if (line.rfind("PP ", 0) == 0) {
            out.kind = EngineLine::PP;
            std::sscanf(line.c_str(), "PP %lld %lld", &out.pp_done, &out.pp_total);
        } else if (line.rfind("RESUME ", 0) == 0) {
            out.kind = EngineLine::RESUME;
            out.n = std::atoll(line.c_str() + 7);
        } else if (line.rfind("REUSED ", 0) == 0) {
            out.kind = EngineLine::REUSED;
            out.n = std::atoll(line.c_str() + 7);
        } else if (line.rfind("ERR", 0) == 0) {
            out.kind    = EngineLine::ERR;
            out.message = line.size() > 4 ? line.substr(4) : "the engine reported an error";
        } else if (line.rfind("FATAL", 0) == 0) {
            out.kind    = EngineLine::ERR;
            out.message = line;
        } else if (line.rfind("INFO ", 0) == 0 || line.rfind("WARN ", 0) == 0) {
            out.kind = EngineLine::INFO;
        } else {
            out.kind = EngineLine::OTHER;
        }
    }

    std::atomic<pid_t> pid_{-1};
    int in_fd_   = -1;
    int out_fd_  = -1;
    std::string buf_;
    std::atomic<bool> alive_{false};
    bool busy_      = false;
    bool ready_     = false;
    bool can_stop_  = false;
    long long max_context_ = 0;
    std::map<std::string, std::string> info_;
    BatchTimeouts batch_timeouts_;
    int64_t batch_admission_began_ = 0;
    int64_t batch_admission_elapsed_ = 0;
    int requested_batch_slots_ = 0;
    bool invalid_batch_info_ = false;
    std::optional<BatchCapacity> batch_capacity_;
    std::vector<std::optional<BatchSlot>> batch_slots_;
    std::optional<int> admitting_slot_;
    uint64_t batch_slot_use_ = 0;
    bool batch_failed_ = false;
    std::deque<BatchEvent> batch_events_;
};

} // namespace strata_frontend
