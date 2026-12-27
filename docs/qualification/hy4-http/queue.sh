#!/usr/bin/env bash
# q in ENV calls run.py with the pinned run's adapter, exact pack, ROCr, device, deadline and scratch.
# E is that run's private evidence root. A stop file ends the queue after the current attempt.
set -u
# shellcheck source=/dev/null
. "${1:?environment script}"
here=$(cd "$(dirname "$0")" && pwd)
phase=${2:-core}
q_() {
    local mode=$1 flag=$2 label=$3 next=$3 attempt=0 path retries=0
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
    while :; do
        sleep 3 # let the driver's busy counter settle after the last scope exits
        q "$mode" "$flag" "$next" "$@" </dev/null || true
        path=$E/runs/$next.json
        # Give transient idle-counter admission at most two same-case retries, under distinct labels.
        if [[ -e $E/stop || $retries == 2 || ! -f $path ]] ||
            ! jq -e '.outcome == "refused" and .failure == "R9700 is busy" and ((.scored // []) | length) == 0' "$path" >/dev/null; then
            break
        fi
        attempt=$((attempt + 1))
        retries=$((retries + 1))
        next=$label-start-retry-$attempt
        sleep 7
        [[ ! -e $E/stop ]] || exit 0
    done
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
    : "${SUPPLEMENTAL_FINISH_BY:?epoch leaving time for review}"
    # #43 hard-queue used 33k–34k output tokens. At ~20 tokens/s this is ~30 min
    # before prefill/tools/judging; allow 75 min without changing protocol caps.
    if (( $(date +%s) + 4500 <= SUPPLEMENTAL_FINISH_BY )); then
        q_ coding --label hard-queue-7 --ctx 98304 --seed 7 --task hard-queue --image "$IMG" --expected-seconds 4500
    fi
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
