#!/bin/bash
# Every run of docs/qualification/qwen4-http.md that counts, one at a time. Nothing is retried, a failure does not end
# the queue, and an attempt that already has a record is skipped. `touch stop` in this folder ends it after the current one.
# env.sh sets W (the checkout), E (the evidence folder), IMG (the grading image) and q(), which runs run.py with the --gpu, --bin,
# --model, --table and --out shown in ../qwen4-http.md.
. "$(dirname "$0")/env.sh"; HERE=$E/session
[ -z "$(git -C $W status --porcelain)" ] || { echo "the worktree has uncommitted changes"; exit 1; }
do_() { [ -e $HERE/stop ] && { echo "stopped before $3"; exit 0; }; [ -e $E/runs/$3.json ] || q "$@" < /dev/null; }
Q="retrieval-10 retrieval-50 retrieval-90 retrieval-use"
do_ start --label start-cold --ctx 98304 --cold
do_ start --label start-warm --ctx 98304
do_ generate --label generate --ctx 98304
do_ interface --label interface --ctx 98304
do_ tool --label tool --ctx 98304
do_ scored --label scored-98304 --ctx 98304
for s in 7 8 9; do for t in bugfix md-toc kvstore investigate trap long-session; do
  do_ coding --label coding-$t-$s --ctx 98304 --task $t --seed $s --image $IMG; done; done
for c in 131072 196608 262144; do do_ scored --label scored-$c --ctx $c --only $Q; done
for c in 98304 131072 196608 262144; do do_ long --label long-$c --ctx $c --replay; done
for s in 7 8 9; do for t in hard-queue hard-stock hard-speed; do
  do_ coding --label $t-$s --ctx 98304 --task $t --seed $s --image $IMG; done; done
for t in hard-pack hard-route; do do_ coding --label $t-7 --ctx 98304 --task $t --seed 7 --image $IMG; done
echo "queue ended"
