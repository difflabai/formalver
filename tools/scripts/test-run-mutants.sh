#!/usr/bin/env bash
# Self-test for run-mutants.sh's verdicts: stand-in cargo and Kani commands
# that are missing, fail to build, fail a check, stop short of a full
# search (unwind bound, unsupported construct), or pass. A setup failure
# must never read as a kill or a survival.
#
# usage: tools/scripts/test-run-mutants.sh   (needs the near-approval submodule)
set -uo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
fail=0
proj="$root/projects/near-approval"

# Detect drift against the selected source on ordinary PRs, before the
# weekly run spends time rebuilding each mutant. No checkout is modified.
for suite in kani near-tests; do
  for p in "$proj"/"$suite"/mutants/*.patch; do
    if ! git -C "$proj/source-mirror" apply --check --directory=contracts/approval "$p"; then
      echo "FAIL  $p no longer applies to the selected source" >&2
      fail=1
    fi
  done
done

# fake <dir> <name> <exit code> <output>: writes an executable stand-in.
fake() {
  mkdir -p "$1"
  {
    echo '#!/bin/sh'
    # Let each fixture exercise its intended mutant verdict after the
    # control succeeds, also checking the temporary tree has its facts.
    if [ "$2" = cargo ]; then
      cat <<'CONTROL'
test -s ../prolog/extracted/code_facts.pl || exit 2
if cmp -s "$CLEAN_CORE" ../source-mirror/contracts/approval/core/src/lib.rs; then
  echo 'test result: ok. 31 passed; 0 failed'
  exit 0
fi
CONTROL
    fi
    printf "cat <<'OUT'\n%s\nOUT\nexit %s\n" "$4" "$3"
  } >"$1/$2"
  chmod +x "$1/$2"
}
base_path=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
# run-mutants.sh needs timeout(1), which macOS only has from GNU coreutils
# (e.g. /opt/homebrew/bin, not on base_path); link it in on its own so no
# real cargo becomes visible.
mkdir -p "$t/tools"
tmo=$(command -v timeout) || { echo "timeout(1) not found" >&2; exit 2; }
ln -s "$tmo" "$t/tools/timeout"

# check <case> <expected "plain kani"> <dir with stand-ins> [kani command]
check() {
  local out got
  out=$(PATH="$3:$t/tools:$base_path" KANI="${4:-false}" \
        "$root/tools/scripts/run-mutants.sh" near-approval --kani '01-*' 2>&1)
  got=$(printf '%s\n' "$out" | awk '$1 ~ /^01-/ {print $3, $4}')
  if [ "$got" = "$2" ]; then echo "ok    $1: $got"; else echo "FAIL  $1: got '$got', want '$2'"; fail=1; fi
}

export CLEAN_CORE="$proj/source-mirror/contracts/approval/core/src/lib.rs"
# Even a genuine failing test in a broken control must stop the run before
# the mutant verdicts. The same applies when the tool itself is missing.
for rc in 101 127; do
  mkdir -p "$t/control"
  printf '#!/bin/sh\n' > "$t/control/cargo"
  if [ "$rc" = 101 ]; then
    echo 'echo "test result: FAILED. 0 passed; 1 failed"' >> "$t/control/cargo"
  fi
  echo "exit $rc" >> "$t/control/cargo"
  chmod +x "$t/control/cargo"
  out=$(PATH="$t/control:$base_path" "$root/tools/scripts/run-mutants.sh" near-approval '01-*' 2>&1)
  if [ "$?" -ne 2 ] || [[ "$out" != *"unpatched plain suite failed"* || "$out" == *"01-"* ]]; then
    echo "FAIL  broken control ($rc) did not stop the run"
    fail=1
  else
    echo "ok    broken control ($rc) stopped the run"
  fi
done
fake "$t/none" cargo 127 ''
check "cargo and kani missing" "ERROR ERROR" "$t/none" "$t/none/kani"

fake "$t/build" cargo 101 'error: could not compile `approval-core`'
fake "$t/build" kani 1 'error: unsupported option'
check "build and backend failures" "ERROR ERROR" "$t/build" "$t/build/kani"

fake "$t/oom" cargo 101 'test result: FAILED. 0 passed; 1 failed'
fake "$t/oom" kani 1 'CBMC appears to have run out of memory. VERIFICATION:- FAILED'
check "kani out of memory" "killed ERROR" "$t/oom" "$t/oom/kani"

fake "$t/kill" cargo 101 'test result: FAILED. 11 passed; 1 failed'
fake "$t/kill" kani 1 "$(printf 'Failed Checks: "TX exact result"\nVERIFICATION:- FAILED')"
check "real kills" "killed killed" "$t/kill" "$t/kill/kani"

fake "$t/kill2" cargo 101 'test result: FAILED. 11 passed; 1 failed'
fake "$t/kill2" kani 1 "$(printf 'Check 73: rt_error.unsupported_construct.1\n\t - Status: SUCCESS\n\t - Description: "call to foreign "Rust" function is not currently supported by Kani"\nFailed Checks: "TX exact result"\nVERIFICATION:- FAILED')"
check "kill next to a passing unsupported-construct check" "killed killed" "$t/kill2" "$t/kill2/kani"

fake "$t/unwind" cargo 101 'test result: FAILED. 11 passed; 1 failed'
fake "$t/unwind" kani 1 "$(printf 'Failed Checks: unwinding assertion loop 0\n File: "src/lib.rs", line 12, in approval_core::find_slot\nVERIFICATION:- FAILED')"
check "unwind bound too low" "killed ERROR" "$t/unwind" "$t/unwind/kani"

fake "$t/unsup" cargo 101 'test result: FAILED. 11 passed; 1 failed'
fake "$t/unsup" kani 1 "$(printf 'Failed Checks: call to foreign C function is not currently supported by Kani\nVERIFICATION:- FAILED')"
check "unsupported construct" "killed ERROR" "$t/unsup" "$t/unsup/kani"

fake "$t/pass" cargo 0 'test result: ok. 12 passed; 0 failed'
fake "$t/pass" kani 0 'VERIFICATION:- SUCCESSFUL'
check "real survival" "survived survived" "$t/pass" "$t/pass/kani"

exit $fail
