#!/usr/bin/env bash
# Equality-saturation search for simplifications of approval-core (egglog).
# Encodes the pinned core's deployed functions with rs2egg, then runs
# search.py: 704 egglog runs (elimination x helper subsets x rule tiers).
# Writes core-base.egg, per-tier best programs and report.json under OUT.
#
# usage: projects/near-approval/egglog/run.sh [workers]
# env:   OUT (default projects/near-approval/egglog/target), EGGLOG (a built
#        egglog binary; default: build the pinned commit into tools/.cache),
#        SMOKE=1 (2 elimination subsets, no helper pairs: a quick check)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
EGGLOG_REV=d89bc58adc9b9a87a8f571c5b9ad75d686d226e6   # egraphs-good/egglog main, 2026-11-11

if [ -z "${EGGLOG:-}" ]; then
  src="$root/tools/.cache/egglog-$EGGLOG_REV"
  if [ ! -x "$src/target/release/egglog" ]; then
    rm -rf "$src.tmp" && mkdir -p "$src.tmp"
    git -C "$src.tmp" init -q
    git -C "$src.tmp" fetch -q --depth 1 https://github.com/egraphs-good/egglog.git "$EGGLOG_REV"
    git -C "$src.tmp" checkout -q FETCH_HEAD
    rm -rf "$src" && mv "$src.tmp" "$src"
    cargo build --release --locked --bin egglog --manifest-path "$src/Cargo.toml" >&2
  fi
  EGGLOG="$src/target/release/egglog"
fi

core="$root/projects/near-approval/source-mirror/contracts/approval/core/src/lib.rs"
[ -f "$core" ] || { echo "no source mirror: git submodule update --init projects/near-approval/source-mirror" >&2; exit 2; }
cargo build --release --locked -q --manifest-path "$here/rs2egg/Cargo.toml"
rs2egg="$here/rs2egg/target/release/rs2egg"
out=${OUT:-$here/target}
mkdir -p "$out"

# The deployed core: every fn the contract reaches (MemStore and the
# error-message table are excluded).
fns="proof proof_for add_principal revoke_key authenticate live_agent_registration
     request_action approve reject decidable_request request_status status_of
     proof_revocations approval approvals"
# shellcheck disable=SC2086
"$rs2egg" "$core" $fns > "$out/core-base.egg"
rm -rf "$out/search"
python3 -I -B "$here/search.py" "$out/core-base.egg" "$core" "$here/ir.egg" "$EGGLOG" "$rs2egg" "$out/search" "${1:-2}"
for t in strict strict+inv strict+trade strict+inv+trade; do
  python3 -I -B "$here/egg2rs.py" "$out/search/best-$t.txt" > "$out/search/best-$t.rs"
done
