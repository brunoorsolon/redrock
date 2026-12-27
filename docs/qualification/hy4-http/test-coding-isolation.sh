#!/usr/bin/env bash
# Disposable no-GPU integration check for the exact grading-image transport and resource boundary.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=${1:?an existing external scratch directory}
work=$(mktemp -d "$root/coding-isolation.XXXXXX")
mkdir "$work/served"
printf '%s\n' redrock-local-only > "$work/served/sentinel"
export PATH="$here/docker-shim:/usr/bin:/bin"
export GRADING_IMAGE=b9923edc852c32779e1540e6347ef0da72d3d9460e64a5d4353fc1b78fbe9340
export GRADING_LOG="$work/containers.log" HY4_CODING_SLICE="redrock42isolation$$.slice" HY4_CODING_SOCKET="$work/model.sock"
HY4_CODING_PORT=$(/usr/bin/python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
export HY4_CODING_PORT
name="redrock42-isolation-$$"
busctl --user call org.freedesktop.systemd1 /org/freedesktop/systemd1 org.freedesktop.systemd1.Manager StartTransientUnit \
    'ssa(sv)a(sa(sv))' "$HY4_CODING_SLICE" fail 2 MemoryMax t 77309411328 MemorySwapMax t 0 0
trap 'podman rm -f "$name" >/dev/null 2>&1 || true; systemctl --user stop "$HY4_CODING_SLICE"' EXIT
scoped() { systemd-run --user --scope --quiet --slice="$HY4_CODING_SLICE" -p RuntimeMaxSec=45 "$@"; }
scoped /usr/bin/python3 -m http.server --directory "$work/served" --bind 127.0.0.1 "$HY4_CODING_PORT" > "$work/server.log" 2>&1 &
scoped socat "UNIX-LISTEN:$HY4_CODING_SOCKET,fork,mode=0600" "TCP:127.0.0.1:$HY4_CODING_PORT" > "$work/bridge.log" 2>&1 &
for _ in {1..50}; do
    [[ -S $HY4_CODING_SOCKET ]] && curl -fsS --max-time 1 "http://127.0.0.1:$HY4_CODING_PORT/sentinel" >/dev/null 2>&1 && break
    sleep .1
done
cat > "$work/probe.sh" <<'PROBE'
set -e
test "$(wc -l </proc/net/route)" = 1
test "$(curl -fsS --max-time 8 "http://host.docker.internal:$HY4_CODING_PORT/sentinel")" = redrock-local-only
grep -q '^CapEff:[[:space:]]*0000000000000000$' /proc/self/status
grep -q '^NoNewPrivs:[[:space:]]*1$' /proc/self/status
if touch /home/node/outside-scratch 2>/dev/null; then exit 1; fi
touch /tmp/inside-scratch
pi --version
echo agent-isolated
sleep 6
PROBE
id=$(docker run -d --name "$name" --add-host=host.docker.internal:host-gateway --network bridge --memory 2g --cpus 2 \
    -v "$work/probe.sh:/probe.sh:ro" --entrypoint /bin/bash us2-acceptance:0.85.1 -c 'bash /probe.sh')
pid=$(podman inspect -f '{{.State.Pid}}' "$id")
grep -F "$HY4_CODING_SLICE/" "/proc/$pid/cgroup"
group=$(systemctl --user show -P ControlGroup "$HY4_CODING_SLICE")
test "$(cat "/sys/fs/cgroup$group/memory.max")" = 77309411328
test "$(cat "/sys/fs/cgroup$group/memory.swap.max")" = 0
# Same watchdog command shape as the frozen harness, with a zero-second threshold.
sleep 2
relay=$(docker exec "$id" cat /tmp/hy4-relay.pid)
docker exec "$id" sh -c 'ps -eo pid=,etimes=,comm= | awk '\''$1>1 && $2>0 && $3!="ps" && $3!="sh" && $3!="awk" {print $1, $2, $3}'\''' > "$work/watchdog.txt"
if grep -Eq "^($relay|1) " "$work/watchdog.txt"; then exit 1; fi
grep -q ' sleep$' "$work/watchdog.txt"
test "$(timeout 15 docker wait "$id")" = 0
docker logs "$id"
test "$(find "$work" -name inside-scratch -type f | wc -l)" = 1
# shellcheck disable=SC2016 # Expanded inside the container.
docker run --rm --entrypoint /bin/bash us2-acceptance:0.85.1 -c 'set -e; test "$(wc -l </proc/net/route)" = 1;
    test ! -S /hy4.sock; grep -q "^CapEff:[[:space:]]*0000000000000000$" /proc/self/status;
    grep -q "^NoNewPrivs:[[:space:]]*1$" /proc/self/status; echo judge-isolated'
rc=0
GRADING_IMAGE=${GRADING_IMAGE:0:12} docker run --rm --entrypoint /bin/false us2-acceptance:0.85.1 \
    >"$work/unpinned.log" 2>&1 || rc=$?
test "$rc" = 125
grep -q 'not the full ID' "$work/unpinned.log"
printf 'Unpinned image refused. Evidence: %s\n' "$work"
