#!/usr/bin/env bash
# q in ENV calls run.py with the pinned run's adapter, exact pack, ROCr, device, deadline and scratch.
# E is that run's private evidence root. A stop file ends the queue after the current attempt.
set -u
# shellcheck source=/dev/null
. "${1:?environment script}"
here=$(cd "$(dirname "$0")" && pwd)
phase=${2:-core}
q_() {
    local mode=$1 flag=$2 label=$3 next=$3 attempt=0 path
    shift 3
    [[ ! -e $E/stop ]] || exit 0
    while [[ -f $E/runs/$next.json ]]; do
        path=$E/runs/$next.json
        # Never replace a first scored result or delete an admission/startup failure.
        if [[ $mode == retrieval || $mode == coding || $mode == scored ]]; then
            jq -e '(.scored // [] | length) == 0' "$path" >/dev/null || return 0
            # The first upper-rung pass used this label before the standard queue existed.
            if [[ $next == scored-262144-retrieval-10-7 && -f $E/runs/$next-v2.json ]]; then
                jq -e '(.scored // [] | length) == 0' "$E/runs/$next-v2.json" >/dev/null || return 0
            fi
            attempt=$((attempt + 1))
            next=$label-start-retry-$attempt
        else
            return 0
        fi
    done
    sleep 3 # let the driver's busy counter settle after the last scope exits
    q "$mode" "$flag" "$next" "$@" </dev/null
}

probes=(retrieval-10 retrieval-50 retrieval-90 retrieval-use)
tasks=(bugfix md-toc kvstore investigate trap long-session)
if [[ $phase == timing ]]; then
    for ctx in 262144 196608 131072 98304; do
        freeze=$E/greedy-$ctx.json
        if [[ ! -f $freeze ]]; then
            q_ fit --label "fit-greedy-$ctx" --ctx "$ctx" --greedy --freeze "$freeze"
        fi
        [[ -f $freeze ]] && q_ long --label "long-greedy-$ctx" --ctx "$ctx" --replay --freeze "$freeze"
    done
    exit 0
fi
if [[ $phase == supplemental ]]; then
    # #43 timings were 7–74 min; allow ≥2 h for a hard job on Hy4, ≥3 h for the open jobs.
    for seed in 7 8 9; do
        for task in hard-queue hard-stock hard-speed; do
            q_ coding --label "$task-$seed" --ctx 98304 --seed "$seed" --task "$task" --image "$IMG" --expected-seconds 7200
        done
    done
    for task in hard-pack hard-route; do
        q_ coding --label "$task-7" --ctx 98304 --seed 7 --task "$task" --image "$IMG" --expected-seconds 10800
    done
    exit 0
fi
[[ $phase == core ]] || exit 2
for ctx in 262144 196608 131072; do
    for probe in "${probes[@]}"; do
        q_ retrieval --label "scored-$ctx-$probe-7" --ctx "$ctx" --test "$probe" --seed 7 --freeze "$here/high-$ctx.json"
    done
done
q_ interface --label interface --ctx 98304
q_ warm --label restart-after-interface --ctx 98304 --no-reuse
q_ tool --label tool --ctx 98304 --no-reuse
q_ cold --label start-cold --ctx 98304 --no-reuse
q_ warm --label start-warm --ctx 98304 --no-reuse
q_ generate --label generate --ctx 98304 --no-reuse
for seed in 7 8 9; do
    for test in tool recovery; do
        q_ scored --label "scored-98304-$test-$seed" --ctx 98304 --only "$test" --seeds "$seed"
    done
    for probe in "${probes[@]}"; do
        q_ retrieval --label "scored-98304-$probe-$seed" --ctx 98304 --test "$probe" --seed "$seed" --freeze "$here/high-98304.json"
    done
    for task in "${tasks[@]}"; do
        q_ coding --label "coding-$task-$seed" --ctx 98304 --seed "$seed" --task "$task" --image "$IMG"
    done
done
