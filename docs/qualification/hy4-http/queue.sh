#!/usr/bin/env bash
# q in ENV calls run.py with the pinned run's adapter, exact pack, ROCr, device, deadline and scratch.
# E is that run's private evidence root. A stop file ends the queue after the current attempt.
set -u
# shellcheck source=/dev/null
. "${1:?environment script}"
here=$(cd "$(dirname "$0")" && pwd)
q_() {
    local label=$3
    [[ ! -e $E/stop ]] || exit 0
    [[ ! -e $E/runs/$label.json ]] || return 0
    sleep 3 # let the driver's busy counter settle after the last scope exits
    q "$@" </dev/null
}

probes=(retrieval-10 retrieval-50 retrieval-90 retrieval-use)
tasks=(bugfix md-toc kvstore investigate trap long-session)
for ctx in 262144 196608 131072; do
    for probe in "${probes[@]}"; do
        q_ retrieval --label "scored-$ctx-$probe-7" --ctx "$ctx" --test "$probe" --seed 7 --freeze "$here/high-$ctx.json"
    done
done
q_ interface --label interface --ctx 98304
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
EOF