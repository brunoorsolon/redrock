// UnbiasedStrata: the engine adapter against the fake engine (frontend/tests/fake-engine.py). No GPU, no model.
//
//   c++ -std=c++20 -I frontend frontend/tests/engine_test.cpp -o engine_test && ./engine_test frontend/tests/fake-engine.py
//
// Cases, each the shape of a bug UnbiasedStrata 1 met:
//   1. READY parsed: context and the stop capability
//   2. a request: tokens come back, DONE carries the counts, the adapter is idle afterwards
//   3. cancel: STOP mid-request, the rest is drained to DONE finish=cancel, the next request is clean
//   4. backpressure: a 100k-token burst the caller abandons does not fill the pipe for ever (drain to DONE)
//   5. ERR: a refused request leaves the adapter usable
//   6. the engine dies mid-request: EOF is reported, reap_exit names the exit code
//   7. a DONE whose prompt size does not match is visible to the caller (the context refuses such a reply)
#include "engine.hpp"

#include <cstdio>
#include <cstdlib>
#include <string>
#include <tuple>
#include <vector>

using strata_frontend::BatchEvent;
using strata_frontend::BatchOwner;
using strata_frontend::BatchProtocol;
using strata_frontend::Engine;
using strata_frontend::EngineLine;

static int failures = 0;
#define CHECK(cond) do { if (!(cond)) { std::fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); ++failures; } } while (0)

struct Run {
    std::vector<int32_t> tokens;
    EngineLine done;
    bool got_done = false, got_err = false, got_eof = false;
    std::string err;
};

// read until DONE/ERR/EOF; `cancel_after` tokens -> send STOP; `abandon_after` tokens -> stop reading tokens into
// the vector (the caller is "gone") but keep draining
static Run run(Engine & e, int cancel_after = -1, int timeout_ms = 5000) {
    Run r;
    EngineLine line;
    const int64_t deadline = Engine::now_ms() + timeout_ms;
    while (Engine::now_ms() < deadline) {
        if (!e.next_line(line, 50)) continue;
        switch (line.kind) {
            case EngineLine::TOKEN:
                r.tokens.push_back(line.token);
                if (cancel_after >= 0 && (int) r.tokens.size() == cancel_after) e.stop();
                break;
            case EngineLine::DONE: r.done = line; r.got_done = true; return r;
            case EngineLine::ERR:  r.err = line.message; r.got_err = true; return r;
            case EngineLine::EOF_: r.got_eof = true; return r;
            default: break;
        }
    }
    std::fprintf(stderr, "FAIL: timed out waiting for DONE\n");
    ++failures;
    return r;
}

static bool start(Engine & e, const std::string & script, const std::vector<std::pair<std::string, std::string>> & env) {
    for (auto & kv : env) ::setenv(kv.first.c_str(), kv.second.c_str(), 1);
    std::string err;
    const bool ok = e.start(script, {script}, err) && e.wait_ready(err, 10);
    for (auto & kv : env) ::unsetenv(kv.first.c_str());
    if (!ok) std::fprintf(stderr, "start: %s\n", err.c_str());
    return ok;
}

static void check_batch_startup(const std::string & script) {
    Engine e;
    std::string err;
    const auto launch = [&](int requested, const std::string & startup) {
        ::setenv("FAKE_STARTUP", startup.c_str(), 1);
        ::setenv("FAKE_BATCH_ARG", requested ? std::to_string(requested).c_str() : "", 1);
        err.clear();
        const bool ok = e.start(script, {script}, err, requested) && e.wait_ready(err, 2);
        ::unsetenv("FAKE_STARTUP");
        ::unsetenv("FAKE_BATCH_ARG");
        return ok;
    };
    const std::string info = "INFO context=3072 batch_slots=4\n";
    const std::string ready = "READY 3072 stop batch=strata-bgen-v1\n";
    CHECK(launch(0, info + ready)); // unsolicited advertisement does not change a serial launch
    CHECK(e.ready() && e.can_stop() && e.max_context() == 3072 && !e.batch_capacity());
    CHECK(e.send_request("GEN 1", {33}));
    CHECK(run(e).tokens == std::vector<int32_t>{33});
    e.quit();

    for (const auto & [tag, protocol, requested] : {
            std::tuple{"strata-bgen-v1", BatchProtocol::strata_bgen_v1, 4},
            std::tuple{"poly-bgen-v1", BatchProtocol::poly_bgen_v1, 6},
            std::tuple{"poly-qwen4-bgen-v1", BatchProtocol::poly_qwen4_bgen_v1, 8}}) {
        CHECK(launch(requested, info + "READY 3072 stop batch=" + tag + "\n"));
        const auto batch = e.batch_capacity();
        CHECK(e.ready() && e.can_stop() && e.max_context() == 3072);
        CHECK(batch && batch->protocol == protocol && batch->requested_slots == requested &&
              batch->effective_slots == 4 && batch->context_per_sequence == 3072);
        e.quit();
        CHECK(!e.batch_capacity());
    }

    const auto reject = [&](const std::string & startup, const std::string & why) {
        CHECK(!launch(4, startup));
        CHECK(!e.ready() && !e.batch_capacity() && e.max_context() == 0);
        CHECK(err.find(why) != std::string::npos);
        e.quit();
    };
    reject("INFO context=3072 batch_slots=0\n" + ready, "0 of 4");
    reject("INFO context=3072 batch_slots=1\n" + ready, "1 of 4");
    reject(info + "READY 3072 stop\n", "explicit BGEN READY"); // legacy, even if it reports slots
    reject(info + "READY 3072 stop multi=4\n", "unsupported child batch protocol");
    reject(info + "READY 3072 stop batch=unknown\n", "unsupported child batch protocol");
    reject(info + "READY 3072 stop batch=strata-bgen-v1 multi=4\n", "explicit BGEN READY");
    reject(info + "READY 3072oops stop batch=strata-bgen-v1\n", "malformed or contradictory");
    reject(info + "READY 3012 stop batch=strata-bgen-v1\n", "malformed or contradictory");
    reject("INFO context=2147483648 batch_slots=4\nREADY 2147483648 stop batch=strata-bgen-v1\n", "malformed or contradictory");
    reject(info + "INFO batch_slots=3\n" + ready, "malformed or contradictory");
    reject("INFO context=3072 batch_slots=5\n" + ready, "malformed or contradictory");
    reject("INFO context=3072 batch_slots=99999999999999999999\n" + ready, "malformed or contradictory");
    reject("INFO context=3072 batch_slots\n" + ready, "malformed or contradictory");
    reject(ready, "malformed or contradictory");
    reject(info + "ERR allocation failed\n" + ready, "allocation failed");
    reject(info + "FATAL startup broke\n", "FATAL startup broke");
    reject(info + "READY 3072 stop batch=strata-bgen-v1", "exited before it was ready");
    CHECK(!e.start(script, {script}, err, 1) && err.find("2 to 8") != std::string::npos);
    CHECK(!e.start(script, {script, "--slots", "3"}, err, 4) && err.find("conflicts") != std::string::npos);
    CHECK(launch(4, info + ready)); // a fresh child can negotiate after failed startup
}

static bool start_batch_replay(Engine & e, const std::string & script, const std::string & protocol,
                               const std::string & replay) {
    const std::string startup = "INFO context=3072 batch_slots=2\nREADY 3072 stop batch=" + protocol + "\n";
    ::setenv("FAKE_STARTUP", startup.c_str(), 1);
    ::setenv("FAKE_BATCH_ARG", "2", 1);
    ::setenv("FAKE_BATCH_REPLAY", replay.c_str(), 1);
    std::string err;
    const bool ok = e.start(script, {script}, err, 2) && e.wait_ready(err, 2);
    ::unsetenv("FAKE_STARTUP");
    ::unsetenv("FAKE_BATCH_ARG");
    ::unsetenv("FAKE_BATCH_REPLAY");
    if (!ok) std::fprintf(stderr, "start batch replay: %s\n", err.c_str());
    return ok;
}

static EngineLine expect_batch(Engine & e, const std::optional<BatchOwner> & owner, BatchEvent::Kind kind) {
    const auto event = e.next_batch_event(1000);
    CHECK(event && event->kind == kind && event->owner == owner);
    return event ? event->line : EngineLine{};
}

static void check_batch_interleave(const std::string & script, const std::string & protocol) {
    Engine e;
    const bool strata = protocol == "strata-bgen-v1";
    const bool qwen4 = protocol == "poly-qwen4-bgen-v1";
    const std::string first_done = "DONE 1 2 3.0 0.5 length 0 0 1 4 4 0 0 0.0 1 0" +
        std::string(strata ? " 0 0 0 0 1 chunk=1 experts_streamed=0\n" : "\n");
    CHECK(start_batch_replay(e, script, protocol,
        std::string(">BGEN 0 4 temperature=0.6 15,16\nRESUME 1\nPP 2 2 1 1000.0\n") +
        (strata ? "REUSED 1\n" : "") + "T 101\n" + first_done + "BADM 0 1\n" +
        ">BGEN 1 1 25\nRESUME 0\nBT 0 102\nPP 1 1 1 1000.0\nT 201\n"
        "DONE 1 1 1.0 0.5 length 0 0 0 4 4 0 0 0.0 1 0" +
        (strata ? " chunk=1 experts_streamed=0\n" : "\n") + "BT 0 103\n" +
        (qwen4 ? "TTRACE {\"kind\":\"request_done\"}\n" : "") + "BADM 1 0\n" +
        ">BGEN 1 3 35\nERR BGEN: no such free slot (--batch 2) or a bad max_new\n" +
        ">BGEN 1 3 45\nRESUME 0\nBDONE 0 3 " + (strata ? "nonfinite" : "stop") + " 2.5\n" +
        (qwen4 ? "T 401\nDONE 1 1 1.0 0.5 length 0 0 0 4 4 0 0 0.0 1 0\nBADM 1 1\nBDONE 1 1 length 0.0\n" :
                 "T 401\nDONE 1 1 1.0 0.5 stop 0 0 0 4 4 0 0 0.0 1 0" +
                     std::string(strata ? " chunk=1 experts_streamed=0\n" : "\n") + "BADM 1 0\n")));
    CHECK(!e.send_request("GEN 1", {33}) && !e.stop());
    EngineLine serial;
    CHECK(!e.next_line(serial, 0));
    std::string reply, err;
    CHECK(!e.command("VRAM", "VRAM", reply, err));
    CHECK(!e.send_batch_request(11, 2, 1, "", {15})); // actual negotiated capacity, not a filename/guess
    CHECK(!e.send_batch_request(11, 0, 1, "\nBGEN 1 1", {15}));

    const auto a = e.send_batch_request(11, 0, 4, "temperature=0.6", {15, 16});
    CHECK(a && a->request_id == 11 && a->slot == 0 && e.busy());
    CHECK(!e.send_batch_request(22, 1, 1, "", {25})); // until BADM, the control stream still belongs to A
    auto line = expect_batch(e, a, BatchEvent::progress);
    CHECK(line.kind == EngineLine::RESUME && line.n == 1);
    line = expect_batch(e, a, BatchEvent::progress);
    CHECK(line.kind == EngineLine::PP && line.pp_done == 2 && line.pp_total == 2);
    if (strata) {
        line = expect_batch(e, a, BatchEvent::progress);
        CHECK(line.kind == EngineLine::REUSED && line.n == 1);
    }
    CHECK(expect_batch(e, a, BatchEvent::token).token == 101);
    expect_batch(e, a, BatchEvent::admitted);
    CHECK(e.busy() && !e.send_batch_request(11, 1, 1, "", {25}) && !e.send_batch_request(22, 0, 1, "", {25}));

    const auto b = e.send_batch_request(22, 1, 1, "", {25});
    CHECK(b && b->request_id == 22 && b->slot == 1);
    CHECK(expect_batch(e, b, BatchEvent::progress).kind == EngineLine::RESUME);
    CHECK(expect_batch(e, a, BatchEvent::token).token == 102);
    CHECK(expect_batch(e, b, BatchEvent::progress).pp_done == 1);
    CHECK(expect_batch(e, a, BatchEvent::token).token == 103);
    CHECK(expect_batch(e, b, BatchEvent::token).token == 201);
    CHECK(!e.send_batch_request(33, 1, 3, "", {35})); // consume the preceding owner's queued terminal first
    line = expect_batch(e, b, BatchEvent::done);
    CHECK(line.produced == 1 && line.prompt_n == 1 && line.decode_ms == 0.5 && line.finish == "length");
    CHECK(e.busy());

    const auto refused = e.send_batch_request(33, 1, 3, "", {35});
    CHECK(refused && b && refused->slot == b->slot && refused->slot_use != b->slot_use);
    CHECK(expect_batch(e, refused, BatchEvent::rejected).message == "batch admission refused");
    CHECK(e.busy() && e.batch_capacity());
    const auto c = e.send_batch_request(44, 1, 3, "", {45});
    CHECK(c && c->slot == 1 && c->request_id == 44);
    CHECK(expect_batch(e, c, BatchEvent::progress).kind == EngineLine::RESUME);
    line = expect_batch(e, a, BatchEvent::done);
    CHECK(line.produced == 3 && line.prompt_n == 2 && line.reused == 1 && line.prompt_ms == 3.0 &&
          line.decode_ms == 3.0 && line.finish == (strata ? "nonfinite" : "stop"));
    CHECK(expect_batch(e, c, BatchEvent::token).token == 401);
    if (qwen4) expect_batch(e, c, BatchEvent::admitted);
    line = expect_batch(e, c, BatchEvent::done);
    CHECK(line.produced == 1 && line.prompt_n == 1 && line.finish == (qwen4 ? "length" : "stop"));
    CHECK(!e.busy() && !e.next_batch_event(0));
    e.quit();

    if (!qwen4) return;
    CHECK(start_batch_replay(e, script, protocol, ">BGEN 0 3 15\nRESUME 0\nT 501\n"
          "DONE 1 1 1.0 0.5 length 0 0 0 1 1 0 0 0.0 1 0\nBADM 0 1\n"
          ">BGEN 1 1 25\nRESUME 0\nBDONE 0 1 length 0.0\nT 601\n"
          "DONE 1 1 1.0 0.5 length 0 0 0 1 1 0 0 0.0 1 0\nBADM 1 0\n"));
    const auto growing = e.send_batch_request(55, 0, 3, "", {15});
    CHECK(growing && expect_batch(e, growing, BatchEvent::progress).kind == EngineLine::RESUME);
    CHECK(expect_batch(e, growing, BatchEvent::token).token == 501);
    expect_batch(e, growing, BatchEvent::admitted);
    const auto short_request = e.send_batch_request(66, 1, 1, "", {25});
    CHECK(short_request && expect_batch(e, short_request, BatchEvent::progress).kind == EngineLine::RESUME);
    CHECK(expect_batch(e, growing, BatchEvent::done).produced == 1);
    CHECK(expect_batch(e, short_request, BatchEvent::token).token == 601);
    CHECK(expect_batch(e, short_request, BatchEvent::done).produced == 1);
    CHECK(!e.busy() && !e.next_batch_event(0));
}

static void check_batch_stop_owner(const std::string & script, const std::string & protocol) {
    Engine e;
    const std::string done = "DONE 1 1 1 1 length 0 0 0 0 0 0 0 0 1 0" +
        std::string(protocol == "strata-bgen-v1" ? " chunk=1 experts_streamed=0\n" : "\n");
    const std::string request = ">BGEN 0 3 15\nRESUME 0\n";
    CHECK(start_batch_replay(e, script, protocol, request + ">STOP\nT 101\n" + done + "BADM 0 1\n"
        ">BSTOP 0\nBT 0 102\nBDONE 0 2 length 1\n" + request + "T 201\n" + done + "BADM 0 0\n"));
    const auto old = e.send_batch_request(11, 0, 3, "", {15});
    if (!old) { CHECK(old); return; }
    CHECK(e.stop_batch_request(*old));
    CHECK(expect_batch(e, old, BatchEvent::progress).kind == EngineLine::RESUME);
    CHECK(expect_batch(e, old, BatchEvent::token).token == 101);
    expect_batch(e, old, BatchEvent::admitted);
    CHECK(e.stop_batch_request(*old));
    CHECK(expect_batch(e, old, BatchEvent::token).token == 102);
    CHECK(expect_batch(e, old, BatchEvent::done).produced == 2);
    const auto same_slot = e.send_batch_request(22, 0, 3, "", {15});
    CHECK(same_slot && !e.stop_batch_request(*old));
    expect_batch(e, same_slot, BatchEvent::progress);
    CHECK(expect_batch(e, same_slot, BatchEvent::token).token == 201);
    expect_batch(e, same_slot, BatchEvent::done);
    e.quit();

    // The producer can already have finished when it receives the queued stop. The stop must precede reuse on stdin.
    CHECK(start_batch_replay(e, script, protocol, request + "T 301\n" + done + "BADM 0 1\nBDONE 0 1 stop 1\n"
        ">BSTOP 0\n" + request + "T 401\n" + done + "BADM 0 0\n"));
    const auto replacement = e.send_batch_request(11, 0, 3, "", {15});
    if (!replacement) { CHECK(replacement); return; }
    CHECK(replacement != old && !e.stop_batch_request(*old));
    expect_batch(e, replacement, BatchEvent::progress);
    CHECK(expect_batch(e, replacement, BatchEvent::token).token == 301);
    expect_batch(e, replacement, BatchEvent::admitted);
    CHECK(e.stop_batch_request(*replacement));
    expect_batch(e, replacement, BatchEvent::done);
    const auto next = e.send_batch_request(33, 0, 3, "", {15});
    CHECK(next && !e.stop_batch_request(*replacement));
    expect_batch(e, next, BatchEvent::progress);
    CHECK(expect_batch(e, next, BatchEvent::token).token == 401);
    expect_batch(e, next, BatchEvent::done);
}

static void check_batch_cancel_deadline(const std::string & script) {
    Engine e({400, 2000, 900});
    const auto * gate_dir = std::getenv("TMPDIR");
    ::setenv("FAKE_BATCH_GATE_DIR", gate_dir ? gate_dir : "/tmp", 1);
    ::setenv("FAKE_BATCH_REPLAY_DELAY_MS", "200", 1);
    const bool started = start_batch_replay(e, script, "poly-bgen-v1", ">BGEN 0 3 15,16,17,18,19,20\nRESUME 0\n"
        ">STOP\nPP 1 6 1 1\nPP 2 6 2 1\nPP 3 6 3 1\nPP 4 6 4 1\nPP 5 6 5 1\nPP 6 6 6 1\n");
    ::unsetenv("FAKE_BATCH_GATE_DIR");
    ::unsetenv("FAKE_BATCH_REPLAY_DELAY_MS");
    CHECK(started);
    const auto owner = e.send_batch_request(11, 0, 3, "", {15, 16, 17, 18, 19, 20});
    if (!owner) { CHECK(owner); return; }
    expect_batch(e, owner, BatchEvent::progress);
    CHECK(e.stop_batch_request(*owner));
    const auto until = Engine::now_ms() + 2000;
    int progress = 0;
    while (Engine::now_ms() < until) {
        const auto event = e.next_batch_event(25);
        if (!event) continue;
        if (event->kind == BatchEvent::progress) {
            ++progress;
            continue;
        }
        CHECK(event->owner == owner && event->kind == BatchEvent::lost_sync && progress > 1 && progress < 6);
        CHECK(event->line.message.find("cancelled batch request did not reach a terminal record") != std::string::npos);
        return;
    }
    CHECK(false);
}

static void check_batch_loss(const std::string & script) {
    const std::string protocol = "poly-bgen-v1";
    const std::string done = "DONE 1 1 1.0 0.5 length 0 0 0 1 1 0 0 0.0 1 0\n";
    Engine e;
    std::optional<BatchOwner> previous;
    for (const auto & bad : {"BT 2 888\n", "BT 0 888tail\n", "BDONE 0 2 stop 1.0\n", "BADM 0 0\n",
                             "ERR batch step failed with private payload\n",
                             "RESUME 0\nT 202\nDONE 1 1 1.0 0.5 length 0 0 0 1 1 0 0 0.0 1 0\nBADM 1 0",
                             "RESUME 0\nT 202\nDONE 1 1 1.0 0.5 length 0 0 0 1 1 0 0 0.0 1 0 garbage\nBADM 1 0\n",
                             "RESUME 0\nT 999\nT 202\n"}) {
        CHECK(start_batch_replay(e, script, protocol, ">BGEN 0 4 15\nRESUME 0\nT 101\n" + done + "BADM 0 1\n" +
              ">BGEN 1 1 25\n" + bad));
        const auto a = e.send_batch_request(11, 0, 4, "", {15});
        CHECK(a && a != previous); // same request and slot on a different child still has a new binding
        previous = a;
        CHECK(expect_batch(e, a, BatchEvent::progress).kind == EngineLine::RESUME);
        CHECK(expect_batch(e, a, BatchEvent::token).token == 101);
        expect_batch(e, a, BatchEvent::admitted);
        const auto b = e.send_batch_request(22, 1, 1, "", {25});
        CHECK(b);
        if (bad[0] == 'R') {
            CHECK(expect_batch(e, b, BatchEvent::progress).kind == EngineLine::RESUME);
        }
        for (const auto & owner : {a, b}) {
            auto line = expect_batch(e, owner, BatchEvent::lost_sync);
            CHECK(line.kind == EngineLine::ERR && line.raw.empty() && line.token == -1 &&
                  line.message.starts_with("lost synchronization") && line.message.find("private payload") == std::string::npos);
        }
        CHECK(!e.batch_capacity() && !e.busy() && !e.next_batch_event(0) && !e.send_batch_request(33, 0, 1, "", {35}));
        e.quit();
    }

    // Delay the old slot's token until a new BGEN is reading that same slot. A reservation is not a live decode owner.
    CHECK(start_batch_replay(e, script, protocol, ">BGEN 0 1 15\nRESUME 0\nT 101\n" + done + "BADM 0 0\n" +
          ">BGEN 0 2 25\nBT 0 999\nT 202\n"));
    const auto old = e.send_batch_request(11, 0, 1, "", {15});
    CHECK(old && expect_batch(e, old, BatchEvent::progress).kind == EngineLine::RESUME);
    CHECK(expect_batch(e, old, BatchEvent::token).token == 101);
    CHECK(expect_batch(e, old, BatchEvent::done).produced == 1);
    const auto fresh = e.send_batch_request(22, 0, 2, "", {25});
    CHECK(fresh && old && fresh->slot_use != old->slot_use);
    CHECK(expect_batch(e, fresh, BatchEvent::lost_sync).token == -1);
    CHECK(!e.next_batch_event(0));
    e.quit();

    CHECK(start_batch_replay(e, script, "strata-bgen-v1", ">BGEN 0 3 15\nRESUME 0\n"
          "DONE 0 1 1.0 0.0 nonfinite 0 0 0 1 1 0 0 0.0 1 0 chunk=1 experts_streamed=0\nBADM 0 0\nBT 0 999\n"));
    const auto zero = e.send_batch_request(11, 0, 3, "", {15});
    CHECK(zero && expect_batch(e, zero, BatchEvent::progress).kind == EngineLine::RESUME);
    const auto ended = expect_batch(e, zero, BatchEvent::done);
    CHECK(ended.produced == 0 && ended.finish == "nonfinite");
    CHECK(expect_batch(e, std::nullopt, BatchEvent::lost_sync).token == -1);
    CHECK(!e.next_batch_event(0));
}

int main(int argc, char ** argv) {
    if (argc < 2) { std::fprintf(stderr, "usage: engine_test <fake-engine.py>\n"); return 2; }
    const std::string script = argv[1];

    // 1 + 2: READY, one request echoing the prompt
    {
        Engine e;
        CHECK(start(e, script, {{"FAKE_CONTEXT", "2048"}}));
        CHECK(e.ready());
        CHECK(e.max_context() == 2048);
        CHECK(e.can_stop());
        CHECK(e.info().count("engine") && e.info().at("engine") == "fake");
        CHECK(e.send_request("GEN 10 temperature=0.6", {5, 6, 7}));
        CHECK(e.busy());
        Run r = run(e);
        CHECK(r.got_done);
        CHECK((r.tokens == std::vector<int32_t>{5, 6, 7}));
        CHECK(r.done.produced == 3 && r.done.prompt_n == 3 && r.done.finish == "stop");
        CHECK(!e.busy());
        // max_new caps it
        CHECK(e.send_request("GEN 2", {1, 2, 3, 4}));
        r = run(e);
        CHECK(r.got_done && r.tokens.size() == 2 && r.done.finish == "length");
        e.quit();
        CHECK(!e.alive());
    }

    // 3: cancel mid-request, then a clean next request
    {
        Engine e;
        CHECK(start(e, script, {{"FAKE_N_TOKENS", "1000"}, {"FAKE_DELAY_MS", "2"}}));
        CHECK(e.send_request("GEN 1000", {1}));
        Run r = run(e, /* cancel_after */ 5);
        CHECK(r.got_done);
        CHECK(r.done.finish == "cancel");
        CHECK(r.tokens.size() < 1000);
        CHECK(e.send_request("GEN 3", {9}));
        r = run(e);
        CHECK(r.got_done && r.done.finish == "length" && r.tokens.size() == 3);
        e.quit();
    }

    // 4: a burst the caller abandons; the pipe would hold ~64 KB, the burst is ~700 KB
    {
        Engine e;
        CHECK(start(e, script, {{"FAKE_N_TOKENS", "100000"}}));
        CHECK(e.send_request("GEN 100000", {1}));
        Run r = run(e, /* cancel_after */ 1, /* timeout */ 30000);
        CHECK(r.got_done);
        // FAKE_N_TOKENS still applies, so the reply is one token of id 100 cut by max_new; what matters is
        // that nothing of the abandoned burst leaks into it
        CHECK(e.send_request("GEN 1", {2}));
        r = run(e);
        CHECK(r.got_done && r.tokens.size() == 1 && r.done.finish == "length");
        e.quit();
    }

    // 5: ERR leaves the adapter usable
    {
        Engine e;
        CHECK(start(e, script, {{"FAKE_ERR", "prompt too long"}}));
        CHECK(e.send_request("GEN 1", {1}));
        Run r = run(e);
        CHECK(r.got_err && r.err == "prompt too long");
        CHECK(!e.busy());
        CHECK(e.alive());
        e.quit();
    }

    // 6: the engine dies mid-request
    {
        Engine e;
        CHECK(start(e, script, {{"FAKE_N_TOKENS", "50"}, {"FAKE_DIE_AFTER", "3"}}));
        CHECK(e.send_request("GEN 50", {1}));
        Run r = run(e);
        CHECK(r.got_eof);
        CHECK(r.tokens.size() == 3);
        std::string why;
        for (int i = 0; i < 50 && !e.reap_exit(why); ++i) ::usleep(10 * 1000);
        CHECK(why == "engine exited with code 3");
        CHECK(!e.alive());
    }

    // 7: prompt size mismatch is visible
    {
        Engine e;
        CHECK(start(e, script, {{"FAKE_PROMPT_N", "99"}}));
        CHECK(e.send_request("GEN 5", {1, 2}));
        Run r = run(e);
        CHECK(r.got_done && r.done.prompt_n == 99);
        e.quit();
    }

    // The adapter ignores SIGPIPE globally; startup failure also exercises writing QUIT to a dead child.
    std::signal(SIGPIPE, SIG_IGN);
    check_batch_startup(script);
    for (const auto * protocol : {"strata-bgen-v1", "poly-bgen-v1", "poly-qwen4-bgen-v1"}) {
        check_batch_interleave(script, protocol);
        check_batch_stop_owner(script, protocol);
    }
    check_batch_cancel_deadline(script);
    check_batch_loss(script);
    if (failures) { std::fprintf(stderr, "%d failure(s)\n", failures); return 1; }
    std::printf("engine_test: serial lifecycle, batch startup and BGEN ownership cases passed\n");
    return 0;
}
