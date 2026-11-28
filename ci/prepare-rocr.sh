#!/usr/bin/env bash
# Explicit network preparation; build_release.py itself is offline.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
destination=${1:?usage: ci/prepare-rocr.sh NEW_DIRECTORY}
mapfile -t pin < <(python3 - "$root/redrock.lock.json" <<'PY'
import json, sys
x = json.load(open(sys.argv[1]))['rocr_r9700']
for key in ('url', 'base', 'tree', 'patch'):
    print(x[key])
PY
)
test ! -e "$destination"
git init "$destination"
git -C "$destination" remote add origin "${pin[0]}"
git -C "$destination" fetch --depth=1 origin "${pin[1]}"
git -C "$destination" checkout --detach FETCH_HEAD
git -C "$destination" apply --check "$root/${pin[3]}"
git -C "$destination" apply --index "$root/${pin[3]}"
test "$(git -C "$destination" write-tree)" = "${pin[2]}"
python3 -B "$root/releases/check_rocr_policy.py" "$destination"
git -C "$destination" -c user.name='Redrock build' -c user.email='build@invalid' commit -m 'Prepare the locked ROCr repair'
