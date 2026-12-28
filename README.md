# formalver

The approval contract's core is proved. Nobody has signed the spec.

This repo holds those proofs, and room for the next ones. Three labels. We will use them as written.

| Label | Means |
|---|---|
| Production Ready | Pinned build, locked deployment, spec signed by someone who did not write the code. |
| Development Ready | Proofs pass on the pinned source. You can rerun them. Spec unsigned. Not a deployment attestation. |
| In-Progress | Not a result. A passing run may prove nothing. |

Nothing here is Production Ready.

| Project | Label | What it is |
|---|---|---|
| [near-approval](projects/near-approval/strategy.md) | Development Ready | Verification of [trust-framework](https://github.com/difflabai/trust-framework) `contracts/approval` |
| [shared-pool](projects/shared-pool/strategy.md) | In-Progress | Re-verification of [shared-pool-controls](https://github.com/difflabai/shared-pool-controls) v1.1.0, `pool-core` and its NEAR contract, at the pin `57b3f02` (the merge of PR #4): every layer re-run on this branch, Kani included. v1.0.0 was verified (Development Ready) in PR #31, to be tagged `shared-pool-v1.0.0` when it merges |
| [ironclaw](projects/ironclaw/strategy.md) safety modules | In-Progress | Scaffold of [nearai/ironclaw](https://github.com/nearai/ironclaw) `src/safety/` |
| [strategy](strategy/README.md) | In-Progress | A plan for deriving a verification strategy from a codebase. No extractor yet. |
| [near-proofs](near-proofs/README.md) | In-Progress | Submissions to [NEAR Proof Arena](https://github.com/ilblackdragon/near-proof-arena). None yet. |

[MIT](LICENSE), copyright Differential AI Lab, same notice as trust-framework. The Verus twin in `projects/near-approval/verus/` is a copy of `approval-core` plus annotations.

How the layers fit, and when to use Kani or Verus: [`docs/architecture.md`](docs/architecture.md).

Tool versions are pinned in [`tools/versions.env`](tools/versions.env), and GitHub Actions use full commit SHAs. [`near-approval`](.github/workflows/near-approval.yml) verifies only the layers affected by the complete PR or push diff; documentation-only changes run no verification jobs. Shared inputs select their dependent layers (for example, extracted Prolog facts also feed the plain and Lean checks).

[`near-approval-watch`](.github/workflows/near-approval-watch.yml) owns the schedule. It compares trust-framework's approval `core/` and `contract/` crates and workspace build inputs against `.github/approval-seen`; unrelated projects, upstream sandbox tests, and documentation do not trigger re-verification. A changed contract calls `near-approval` at that exact upstream tip. An open recording PR for equivalent contract code suppresses repeat verification even if unrelated upstream commits arrive. Only successful verification opens the baseline-update PR; the reviewed verification pin stays unchanged. Bot PR workflows may require **Approve workflows to run**. The Actions PR creation/approval setting must be enabled; only the watcher's recording job requests write access.

The sandbox checks lockfile compatibility before installing tools or building Wasm. Its diagnostic artifact contains both lockfiles, the selected source SHA, a structured mismatch report, and available test output. Scheduled upstream runs adapt only the expected artifact fingerprint; export-surface and behavioral observations stay strict. Pinned runs retain the independent reviewed Wasm hash.

## near-approval

Development Ready. Pin [`01d55a76e5199b940d7d01c04b54b0e7846a1de0`](https://github.com/difflabai/trust-framework/commit/01d55a76e5199b940d7d01c04b54b0e7846a1de0), trust-framework `main` (2026-12-08). `core/src/lib.rs` and `contract/src/lib.rs` match the previous pin `249f932`. Dependency updates from the weekly security review change `contract/Cargo.toml` (`near-sdk` 5.30.2), `sandbox/Cargo.toml` (`near-workspaces` 0.24) and the lockfile.

Reproducible wasm of this pin, from the sandbox job's `cargo near build reproducible-wasm` of that commit:

| | |
|---|---|
| sha256 | `de736498f64bc8969cbf48db7d9eaaff3ec2112ed6a6ce7f5cd5757ecc63825a` |
| NEAR code hash | `FyMZf191cGEKfD8MdVjBDuLyGp8H2Wb8mre1iG79cbGu` |

The build records the commit, so this hash is not the hash of `249f932` (`4vKbxYH8PY7w1vKVpXteRYKomwpK6Yx53gYfbPPetbfx`). Same logic. Different artifact.

`approvals.difflabai.testnet` is a demonstration, owned by `difflabai.testnet`, deployed from `081a3a6`. Its code hash is `5G334oPHzjDvPLXKUSstbaf3BzUPaj1sWZnDhy5Baauv`. The account still has a full-access key, so it can be redeployed. It is not this pin, and a matching code hash on one read is not a lock.

Kani, TLA+, Lean, Prolog and Verus pass. Every Kani and Verus property stays `in-progress`. [`status.toml`](projects/near-approval/status.toml) refuses `verified*` until `[review] spec_reviewer` names a person who did not write `approval-core`. That review happens after these repos are public, and it is an approval recorded by the contract itself. It is not in the log yet. A green check here is not a signature.

The property list is the status file. The plan is [`projects/near-approval/strategy.md`](projects/near-approval/strategy.md).

### Setup

All commands run from the repository root.

```bash
git submodule update --init projects/near-approval/source-mirror
./tools/scripts/check-pin.sh near-approval           # submodule = pinned_commit, file hashes match
```

Needs Rust (`RUST_TOOLCHAIN` in `tools/versions.env`), Python 3.11+, and Java 21+ for TLA+. Set `JAVA_HOME` to the JDK directory and put `$JAVA_HOME/bin` first on `PATH` so Apalache and TLC use the same JVM.

### Kani: the real core, bounded ([strategy §6](projects/near-approval/strategy.md))

The harnesses in `projects/near-approval/kani` run the real `approval-core`. The same harness bodies run in two modes.

```bash
# Plain mode: random tests, no Kani needed (not a proof)
(cd projects/near-approval/kani && cargo test --release)

# Kani: install the pinned version, then run every harness
cargo install --locked kani-verifier --version 0.68.0 && cargo kani setup
./tools/scripts/run-kani.sh near-approval            # or name harnesses: ... h_step_approve

# Loop bounds (U-1): every loop's bound comes from a constant
python3 tools/scripts/kani-loops.py projects/near-approval/kani --codegen

# Core mutants: each must be killed (two equivalent ones must survive)
./tools/scripts/run-mutants.sh near-approval         # plain mode
./tools/scripts/run-mutants.sh near-approval --kani  # plus each mutant's Kani harness
```

Harnesses are memory-bound: run them one at a time on a 16 GB machine. The full matrix takes about 2 hours on one Mac. Results and run times are in [`kani/RESULTS.md`](projects/near-approval/kani/RESULTS.md).

### TLA+: every call sequence ([strategy §17](projects/near-approval/strategy.md))

```bash
./tools/scripts/run-tla.sh near-approval             # fetches pinned TLC/Apalache; or name checks: safety liveness apalache trace mutants
./tools/scripts/run-mc3.sh near-approval             # MC-3: Prolog graph = TLC graph (~40 min; nightly in CI)
```

### Lean: the model at every size ([strategy §18](projects/near-approval/strategy.md))

```bash
export PATH="$(./tools/scripts/get-lean.sh):$PATH"   # pinned Lean release, sha256-checked, no elan
./tools/scripts/run-lean.sh near-approval            # build, audit, canary, guards, replay, graph, mutants
./tools/scripts/run-lean.sh near-approval build audit   # or name checks
```

`replay` (REF-5L) needs the submodule and Rust. `graph` (MC-4) needs Java.

### Prolog: the requirements oracle ([strategy §8](projects/near-approval/strategy.md))

```bash
cargo install --locked scryer-prolog --version 0.10.0

# Generated fact files are current
python3 tools/scripts/tla-facts.py projects/near-approval --check
(cd projects/near-approval/kani && cargo test --release --locked facts)

# Requirement checks C-1..C-10, C-2t, MC-1
./tools/scripts/run-prolog.sh near-approval

# MC-2: real-core traces on step/4, and step/4 traces on the core
(cd projects/near-approval/kani &&
  cargo test --release --locked mc2_core_traces &&
  (cd ../prolog/verification &&
    scryer-prolog mc2.pl -g "(replay('$PWD/../../kani/target/mc2/core.txt') -> halt(0) ; halt(1))" </dev/null &&
    scryer-prolog mc2.pl -g "(generate('$PWD/../../kani/target/mc2/prolog.txt', 60) -> halt(0) ; halt(1))" </dev/null) &&
  cargo test --release --locked mc2_prolog_traces -- --nocapture)
```

## shared-pool

In-Progress: re-verification of shared-pool-controls v1.1.0 on this branch. Pin [`57b3f02`](https://github.com/difflabai/shared-pool-controls/commit/57b3f02d18e85149db3c1035431368c4e07a4d8a), the merge commit of upstream [PR #4](https://github.com/difflabai/shared-pool-controls/pull/4) on `main`, which fixes the v1.0.0 findings below. `check-pin.sh` also checks that the PR's head `6fcbd56`, where the fixes were reviewed, holds the same code, byte for byte (`status.toml` `[project] identity`). The v1.1.0 property catalogue is [strategy §5](projects/shared-pool/strategy.md): 103 properties (20 new) and 15 assumptions (1 new). Kani, TLA+, Lean, Prolog, the conformance traces, near-tests and the sandbox have been re-run at the pin (below); Kani's large harnesses and mutants are a local record in `kani/local` at `2d33d33` ([`kani/RESULTS.md`](projects/shared-pool/kani/RESULTS.md)). In [`status.toml`](projects/shared-pool/status.toml) each property is rated from its primary layer's v1.1.0 result: 102 are `in-progress` (the 34 whose primary layer is Kani among them), and TLA-IND stays `unverified` (Apalache, not implemented). Of the 15 assumptions, 9 are `in-progress` and 6 `unverified`, ASM-TOOLS among them (canaries, covers and mutants are controls, not a check of soundness, as at v1.0.0).

**v1.0.0 (PR #31).** Development Ready. Verified: shared-pool-controls v1.0.0 (contract code byte-identical to the pin `a4bb5c3`). Pin [`a4bb5c3`](https://github.com/difflabai/shared-pool-controls/commit/a4bb5c3c9cef1ed03bcbe8f3350ab6e84200eae7), a head of shared-pool-controls PR #1. v1.0.0 is [`6f61616`](https://github.com/difflabai/shared-pool-controls/commit/6f616160303e0376fc5e032837fcd566a344f66a) ("Mark the contract as v1.0.0"). `crates/core/src/lib.rs`, `crates/contract` and `crates/executor` are byte-identical in the two commits; the version number is only in the root `Cargo.toml`. Its results are on PR #31's branch (the layers' `RESULTS.md` at `a072a2d`), to be tagged `shared-pool-v1.0.0` when #31 merges.

Every layer passes on the pin, Kani included. Every property stays at most `in-progress`. [`status.toml`](projects/shared-pool/status.toml) refuses `verified*` until `[review] spec_reviewer` names a person who did not write `pool-core`. Nobody has signed. The layers carry vacuity guards and fail without them: TLC witnesses must be violated, the Lean, Prolog and Kani canaries must fail, every Kani cover must be satisfied, and every checked-in mutant must be killed.

[`conformance/`](projects/shared-pool/conformance) runs the pinned `pool-core` and generates 216 traces (8,865 calls) from it, and the core's two reads at 1,300 states (39,627 requests). `coverage.py` checks that the traces reach each of the 47 required call classes (the window's prune and `Full`, calls on a pruned id, the refresh, a refused config, among others) and no forbidden one (`cancel` or `settle` failing `Bounds` or `Arithmetic`). TLA+, Lean and Prolog are separate models that replay its traces. The NEAR shell (near-tests) wraps the real core and replays them too. All four match every trace's results and post-states.

- TLA+: no error in 435,342 distinct views of a small universe (TLA-SAFE: 2 metrics, at most 2 records), from `Pool::new` 4 below the version cap (TLA-CAP, 64,644 states), and in the F-2b and recovery configurations. All 20 witnesses are reachable. LIVE-ALL and `NoWedge` hold in every reachable state. LIVE-2 holds on the completion path and now also with a disturbing observe (F-1) and with an executor fair only to `settle(false)` (F-2); without fairness it fails, as required. WIN-LIVE holds with windows of 1 and 2 records. TLA-EXEC: `Executor.tla` checks the executor's job window against the lock's record window at windows 2 and 3 (3,880,089 and 7,323,777 distinct views). 52 of 52 spec mutants killed (46 core, 6 executor). No Apalache inductive check (TLA-IND is open).
- Lean: `Inv` (now with INV-RES, INV-VERCAP and the window, WIN-1 and WIN-2), the step properties, LIVE-ALL and LIVE-1 proved for states of every size on the Lean transcription of the core (not the Rust code). LIVE-1 no longer needs v1.0.0's premises (B = 0, `version < u32::MAX`): the v1.0.0 canary `Live1NoPremise` now compiles (the F-5 regression). 65 of 65 headline theorems use only `propext`, `Classical.choice` and `Quot.sound` (189 theorems in all). REF-5L replays every conformance trace. 26 of 26 mutants killed; 10 of them each restore a v1.0.0 behaviour.
- Prolog: C-1 to C-6 pass; C-3 finds no divergence (v1.0.0's two are closed) and C-5 reproduces no finding (F-2, F-4 fixed). MC-1 explores seven universes (454 to 5,032 states) with no violation and no dead or release-blocked record (v1.0.0: 228 states with a dead in-flight record in `wedge`, 150 release-blocked states in `reliance`). MC-2: 0 divergences. COV-2: the core's preview and best_quantity equal the model's on 39,627 requests. 47 of 47 mutants killed (2 of them mutate the core's reads).
- near-tests: all 38 tests pass, on the host path and on the documented wasm build (upstream `scripts/build.sh`, `--cfg near`); the no-cfg build is now only the NT-F1 negative control. SH-8 alone makes 2,000 × 40 random host calls and 300 × 40 on the wasm, plus 4 host and 1 wasm sequences of 1,500 calls past the 256-record window. The wasm surface checks SURF-1 to SURF-3 pass: no forbidden import, and the imports equal `build.sh`'s allowlist (NT-F3 fixed). 41 of 41 shell mutants killed, the v1.0.0 contract and executor among them.
- Sandbox: on the documented build (one variant now: `build.sh` sets `--cfg near` itself), RT-PRED, RT-PRIVATE, RT-CALLBACK, RT-REVERT, RT-RACE, RT-WEDGE, RT-WINDOW, RT-D1 and RES-1 pass. RT-WEDGE: F-1's hedge is refused and nothing wedges; F-2's honest release is Ok. RT-WINDOW sends 300 records through the executor (final `first_id` 44); RT-D1 keeps the executor at 256 jobs or fewer. The worst pool receipt is 14.81 Tgas at 256 records; each least prepaid gas is at least 10 Tgas under its documented attach, and every `on_settled` is under 6 Tgas (largest 3.68). SB-1 (NT-F1) is fixed: every failure carries its message.
- Kani: on the real `pool-core`, 98 of 98 harnesses as required (`h_canary` must fail, and does), the covers pending in CI's `covers` job, and the 45 mutants (44 must-kill, 14 of them the fix-revert mutants N1-N14, and the equivalent mutant 20) as expected in plain mode; under Kani, the recorded large mutant 20 as expected (surviving, the equivalent mutant), mutant 31 killed by `h_ref_cancel` (W10, at `6b120fd`), the other 16 hosted ones left to CI's manual `kani-mutants` job, and 27 large mutants declared not run at v1.1.0 (`kani/local/not-run.tsv`; plain mode kills them). Within 1 metric, 1 term and 2 recipes, values anchored at 0 and ±10^6 and deltas −3..3, every call from a 2-record INV state returns exactly the executable spec's result and post-state and refines the TLA+ model (REF-1..3), and INV (with INV-RES, INV-VERCAP and WIN-1) holds in every reachable state of at most 3 records; the version cap is checked at and above `VERSION_CAP`, and the window at 255 and 256 records with the prune. Nothing is shown outside those bounds ([`kani/RESULTS.md`](projects/shared-pool/kani/RESULTS.md)). CI reruns the 50 harnesses that fit its hosted runner. The other 48, and 1 mutant, come from a local record that CI checks (below).

**Findings.** v1.0.0 had six core findings, F-1 and F-2 high; four in the shell, NT-F1 to NT-F4 (NT-F1 is SB-1); and two divergences between the docs and the code. v1.1.0 fixes all of them ([strategy §4](projects/shared-pool/strategy.md)); C-3 finds no divergence now. Each finding is closed by a property that fails on v1.0.0's code and passes on v1.1.0's: a fix-revert mutant (FR-1 to FR-14, FR-6b) puts one v1.0.0 behaviour back into v1.1.0 and the property's layer kills it, and v1.0.0's results show the same failure on the original code. F-1 (after a disturbing `observe`, a dispatched hedge could be neither settled nor cancelled, trace 0) and F-2 (in the `risk` fixture the executor's honest `settle(false)` failed `Bounds`, trace 209; F-2b failed `Arithmetic`, trace 208) are closed by INV-RES and LIVE-ALL: those hedges are now refused at submit, and every open record can be resolved in every reachable state. F-3 (after 256 records every submit failed `Full`) is closed by the window, WIN-1, WIN-2, WIN-ESC and WIN-LIVE (trace 207, RT-WINDOW), with the executor's window as EX-6 to EX-8 (TLA-EXEC, RT-D1); F-4 by CFG-2 (trace 210's config is refused); F-5 by VER-CAP and INV-VERCAP; F-6 by OBS-2 and REFRESH-1 (trace 211). No layer, Kani included, reports a new finding. Documented limits, not findings: `Full` while the oldest record is in flight, until its executor reports; the executor's job cap, reachable through refused confirmations; the owner may be a recipe's executor (trace 213).

[`shared-pool`](.github/workflows/shared-pool.yml) CI runs the pin check (with the v1.1.0 identity, and its self-test `test-check-pin.sh`), status-lint, the trace `--check` and `coverage.py`, the runners of TLA+ (the executor model included), Lean, Prolog and near-tests, and Kani's plain mode and plain-mode mutants. Kani itself is split by memory, from measurements on a 64 GB Apple M1 Max (`kani/local/run-local.py --all`; a harness they did not measure is sized by an earlier peak). When a change reaches the Kani layer, `kani` runs the 50 harnesses whose peak is 13 GB or less, in 7 groups, on GitHub's 16 GB hosted runner. The peaks are resident memory, which macOS's page compression can make much smaller than a job's footprint ([strategy §6](projects/shared-pool/strategy.md)), so that job, not the measurement, shows that each of those harnesses fits the runner. The other 48 harnesses (`h_bmc_from_init_s_submit` peaked at 39.6 GB; `h_full_256` filled the hosted runner's memory and swap) and 1 Kani mutant sized by them were recorded from those measurements in [`kani/local`](projects/shared-pool/kani/local), at `2d33d33`, with a fingerprint of the Kani inputs; 27 more large mutants are declared not run under Kani at v1.1.0 (`kani/local/not-run.tsv`; plain mode checks them on every run). On every run, `kani-record` checks that record: its fingerprint must be the commit's, and its results must be as required, so a change to the Kani inputs needs a new record. `covers` then checks the groups' covers and the record's together. CI runs the large groups itself only when the `KANI_RUNNER` variable names a runner with at least 50 GB ([strategy §14](projects/shared-pool/strategy.md)). The sandbox job and the Kani mutants run only on manual dispatch.

```bash
git submodule update --init projects/shared-pool/source-mirror
./tools/scripts/check-pin.sh shared-pool
(cd projects/shared-pool/conformance && cargo run --release --locked -- --check traces/core.txt --reads-check traces/reads.txt && python3 coverage.py traces/core.txt)
projects/shared-pool/tla/run.sh safety liveness trace executor mutants   # Java 17+
projects/shared-pool/lean/run.sh                                # fetches Lean via get-lean.sh
projects/shared-pool/prolog/run.sh                              # scryer-prolog 0.10.0
projects/shared-pool/near-tests/run.sh all                      # Rust 1.98, wasm32 target
projects/shared-pool/sandbox/run.sh                             # fetches near-sandbox 2.13.4
projects/shared-pool/kani/run.sh plain                          # random tests, seconds; not proof
cargo install --locked kani-verifier --version 0.68.0 && cargo kani setup
projects/shared-pool/kani/run.sh kani                           # 98 harnesses, one at a time: hours, up to 39.6 GB resident
projects/shared-pool/kani/local/run-local.py --record           # the 48 large harnesses and 28 mutants, recorded for CI (64 GB)
projects/shared-pool/kani/run.sh mutants                        # plain mode; --kani adds each mutant's harness
```

## ironclaw

In-Progress. The Verus layer models ironclaw's sanitizer. It does not check the source. `assume(false)` still stands in for proof steps, so a passing run proves nothing. The submodule gitlink is `d313f44`. [`status.toml`](projects/ironclaw/status.toml) still records `34550add`. That drift is known, and unfixed on purpose until the proofs are real.

### Plain Rust (no Verus)

```bash
cargo build   # the model crate as plain Rust types, no proofs
cargo test    # 8 unit tests for the sanitizer model
```

### Verus

Install a Verus release (zip with `verus` and Z3) from [verus-lang/verus releases](https://github.com/verus-lang/verus/releases) and put it on `PATH`. No version is pinned yet (`VERUS=` in `tools/versions.env`). To build from source instead: clone the repo, then in `verus/source` run `./tools/get-z3.sh`, `source ../tools/activate` and `vargo build --release`.

```bash
verus projects/ironclaw/verus/src/lib.rs --crate-type=lib --cfg 'feature="verus"'
```

The `--cfg` matters. The spec and proof modules are behind `cfg(feature = "verus")`, and without it Verus checks only the plain types.

To make progress, replace `assume(false)` one proof at a time, rerun `verus` after each, and update `projects/ironclaw/status.toml`. Do that before you tell anyone this proved something.

### Prolog

```bash
cargo install --locked scryer-prolog --version 0.10.0
./tools/scripts/run-prolog.sh ironclaw                     # all test files
./tools/scripts/run-prolog.sh ironclaw test_sanitizer.pl   # one file
```
