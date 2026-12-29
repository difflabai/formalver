# near-proofs

Submissions from formalver to [NEAR Proof Arena](https://github.com/ilblackdragon/near-proof-arena),
a judged arena for NEAR state-transition proof systems with a pinned Lean
semantics of nearcore. Nothing is submitted yet.

## Why this lives in formalver

The near-approval proofs (`projects/near-approval`) rest on assumptions about
NEAR itself: who `signer_account_pk` and `predecessor_account_id` are, what a
function-call key can do, per-receipt atomicity, finality. Today they are
cited to the Nomicon (`source` in `projects/near-approval/status.toml`) and are
to be checked by runtime tests, not by proof. The arena is the closest thing to
a machine-checked NEAR model, but the scope of `near-transfer-receipt-v1`
excludes exactly those areas, and the wider `near-chunk-v3` does not cover the
approval contract ([Reviews](#reviews)).
Each assumption's `arena_excludes` lists the exclusions that would have to be
lifted. Work here is meant to close that gap from the arena side. That can be a
candidate for an existing challenge, or a proof about a slice that an assumption
needs.

## Pin

| | |
|---|---|
| Arena commit read | `58fed3fa37cc1399c00e4f8f4121e90db72e08c6` (2026-12-27) |
| Submission contract | `arena-candidate-v1` (`docs/AGENT_CONTRACT.md` there) |
| Published challenge | `near-transfer-receipt-v1` (nearcore 2.13.4, PV86): Transfer receipts only |
| Signed, not registered | `near-chunk-v3` (`chl_497bbbf1a6a5abc5b3448e0bc1a56997`, 2026-10-14; same nearcore): chunk validation with ED25519 transactions, function calls and integer-only WASM |
| Drafts of interest | `near-chunk-v3-1` (unsigned successor of `near-chunk-v3`; adds resharding, still no floats) |

`tools/upstream-watch.toml` tracks the arena's `spec/`, `challenges/` and
contract docs. The weekly `upstream-watch` workflow opens an issue when they
change.

## Reviews

What each reviewed range of arena commits means for the assumptions and for
submissions. A review ends by moving `seen` in `tools/upstream-watch.toml`,
the pin above and `near_proof_arena` in `projects/near-approval/status.toml`.

**2026-12-27, `cb16c409` to `58fed3fa`** (issue #18)

- *Submission contract:* no change. `docs/AGENT_CONTRACT.md` is byte-identical.
  The `docs/CONTRACTS.md` changes specify the optional `succinct` badge and
  record which coverage tiers are proved to include each other; neither touches
  the package layout or `candidate.toml`. The Lean pin is still 4.34.1.
- *Challenges:* `near-chunk-v3` and `near-chunk-validation-d0-stark` are now
  signed. No existing signed challenge changed. The `excludes` of
  `near-chunk-v3` are the ones its draft had at `cb16c409`.
- *Assumptions:* none changes. `near-chunk-v3` does not exclude
  `transactions`, `signature_verification`, `function_calls_and_wasm`,
  `failure_paths_and_rollback`, `non_transfer_actions` or
  `delayed_receipt_queue`, but it rejects any contract with a float type or
  opcode (`e.wasm_alpha`). The pinned `approval_contract.wasm` (sha256
  `becafae6...`) has 33 float opcodes in 8 of its 483 functions, so a chunk
  that calls it is out of scope. `block_finality` (ASM-TIME, ASM-FINAL) and
  global contracts (ASM-CODE) are still excluded.
- *Look again when* a signed scope drops `float_wasm_and_curve_host_functions`.
  The arena's Lean spec already has a float extension
  (`ChallengeChunkV3Float.lean`), but no challenge or draft uses it yet.

## Layout

One directory per candidate, in the arena's package layout (contract v1, §1):

```
near-proofs/
  candidates/
    <name>/              # [a-z0-9-]{1,48}, also the manifest `name`
      candidate.toml     # manifest, schema "arena-candidate-v1"; unknown fields are rejected
      source/            # all source the build may use, vendored (cargo vendor)
      dependency-locks/  # Cargo.lock copies and vendored-dir digests
      formal/            # Lean 4 project with the certificate
      build-recipe/      # build.sh: offline, --locked, bit-reproducible
      README.md          # proof system, obligations, limits
```

Start a candidate with the arena CLI so the layout matches the pinned contract:

```bash
arena init-candidate near-proofs/candidates/<name> --challenge <chl_…>
arena check-local near-proofs/candidates/<name>    # before any submission
```

Rules the judge enforces, which also apply here:

- No `sorry`, `admit`, `native_decide` or new axioms.
- Two clean builds must produce bit-identical outputs.
- Every claim is restricted to the challenge's `semantic_scope` minus its
  `excludes`.

Candidates stay out of the root Cargo workspace (`exclude` in `Cargo.toml`).
