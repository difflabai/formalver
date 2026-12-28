#!/usr/bin/env bash
# Test the runner's verdicts with a single real patch and fixture TLC output.
# The workflow runs the full baseline and all patches separately with TLC.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
dir="$tmp/projects/shared-pool/tla"
mkdir -p "$dir/mutants" "$tmp/tools/scripts" "$tmp/bin"
cp "$here"/{run.sh,Executor.tla,MC_Executor_W2.cfg,MC_Executor_W3.cfg} "$dir/"
cp "$here"/mutants/49-*.patch "$dir/mutants/"
printf 'TLA2TOOLS=test\n' > "$tmp/tools/versions.env"
printf '#!/usr/bin/env bash\npwd\n' > "$tmp/tools/scripts/get-tla-tools.sh"
printf 'import sys\nopen(sys.argv[2], "w").close()\n' > "$dir/trace2tla.py"
cat > "$tmp/bin/java" <<'FIXTURE'
#!/usr/bin/env bash
case "$*" in
  *MC_Executor_W2_noview.cfg*)
    echo mutant >> "$CALLS"
    echo "$MUTANT_RESULT"
    exit 1 ;;
  *MC_Executor_W[23].cfg*)
    echo baseline >> "$CALLS"
    [ "$BASELINE" = pass ] || { echo "Invariant InvJobWindow is violated"; exit 1; }
    echo "Model checking completed. No error has been found." ;;
  *build/cfg/*.cfg*)
    args=$*
    witness=${args#*build/cfg/}
    echo "Invariant ${witness%%.cfg*} is violated"
    exit 1 ;;
  *) exit 2 ;;
esac
FIXTURE
chmod +x "$tmp/tools/scripts/get-tla-tools.sh" "$tmp/bin/java"
export PATH="$tmp/bin:$PATH" CALLS="$tmp/calls" TLA_CACHE="$tmp" TLA_LOG_DIR="$tmp/logs"
export BASELINE=pass MUTANT_RESULT="Invariant InvJobWindow is violated"

run_case() {
  local expected=$1 calls=$2 code=0
  shift 2
  : > "$CALLS"
  "$dir/run.sh" "$@" > "$tmp/out" 2>&1 || code=$?
  if [ "$code" != "$expected" ] || [ "$(paste -sd' ' "$CALLS")" != "$calls" ]; then
    echo "unexpected verdict for $* ($BASELINE, $MUTANT_RESULT), exit $code"
    cat "$tmp/out" "$CALLS"
    exit 1
  fi
}
run_case 0 "baseline baseline mutant" mutants
MUTANT_RESULT="Action property SettleVouch is violated" run_case 0 "baseline baseline mutant" executor mutants
BASELINE=fail run_case 1 "baseline baseline" mutants
MUTANT_RESULT="Parsing or semantic analysis failed" run_case 1 "baseline baseline mutant" mutants
MUTANT_RESULT="OutOfMemoryError" run_case 1 "baseline baseline mutant" mutants
MUTANT_RESULT="Model checking completed. No error has been found." run_case 1 "baseline baseline mutant" mutants
echo "executor baseline and mutation verdicts ok"
