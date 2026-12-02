# egglog: can approval-core be simplified?

No. Not by 10%. Not without changing what it does.

Question: does equality saturation ([egglog](https://github.com/egraphs-good/egglog) `d89bc58`) find a version of the deployed approval core that is 10% smaller, and does the smaller version verify faster? The bar was set in advance. Below 10%, nothing is rewritten upstream and no new version is verified.

## Result

Cost is AST nodes of the 15 deployed core functions at pin `249f932`, signatures included (the cost egglog extracts against). Baseline: 969 nodes, 624 in bodies.

| Tier | Laws admitted | Saved | % |
|---|---|---:|---:|
| strict | valid on every store that meets the `Store` contract | 17 | 1.75 |
| strict + trade | also loop reshaping that CBMC can't afford | 33 | 3.41 |
| strict + inv | also rewrites valid only on reachable states | 75 | 7.74 |
| all | | 75 | 7.74 |

Tokens (erasure-check tokenizer, `fncount.py`, baseline 1,953 with signatures) tell the same story. The best strict hand result is −67 tokens (3.4%). Stacking every strict and invariant candidate the five lenses found gets to about −9%. Tokens pass 10% only if you add enum-variant glob imports (−63 tokens). That is spelling, not structure: `ApprovalError::NotOwner` is 3 tokens and 1 node. It doesn't count here.

What the tiers contain (`target/search/best-*.rs` after `run.sh`):

- **strict.** `Some(f(o?))` for a tail `o.map(|a| f(a))` (`proof`, `request_status`). Moving `approver.account_id` instead of cloning `caller.signer`, which `authenticate` proved equal. Inlining `decidable_request` at its two sites. That last one is most of the 1.75%, and it duplicates the four-guard sequence in `approve` and `reject`. Smaller is not simpler there. The duplication-free strict wins total about 0.6%.
- **trade.** The paging loop in `approvals` fused into one `for`. Strict, but it is the shape the upstream comment says ran CBMC out of memory.
- **inv.** INV-8 drops the role and account checks from the liveness filter (the F-14 mutants, equivalent only under INV-8). INV-9 turns `saturating_sub(1)` into `-= 1`. LEM-2 makes approve's `LogFull` guard dead. INV-3 flattens `approvals` to a loop that stops at the first gap. Each one changes behaviour on an unreachable state (a raw-state witness per rewrite fails, and the `LogFull` one also fails upstream's `full_logs_are_rejected_without_writes`). Each drops a defensive check that ROB-1 relies on, and the twin would need `full_inv` as a precondition instead of `inv`.

Helper abstraction proposes dozens of shared statement runs. After the optimistic-saving filter, six per elimination set go to egglog. The guard/classifier law finds the shared-decision shape on its own: `status_of` becomes a `match` on a `decidable(store, &request)` helper that also absorbs the pending decrement. That saves 15 nodes. Plain inlining of `decidable_request` saves 17, so it wins under AST cost. Under token cost the helper wins (−67 tokens).

## Would it have verified faster?

No, and it can't by much.

The deployed core functions are 4.3% of the Verus SMT effort (1.26 M of 29.17 M rlimit). The rest is lemmas over the spec machine: `runs` 36%, `hist` 35%, `props` 9%, MemStore and the rest 16%. Code shape doesn't reach them. Delete the whole core and the ceiling is about 4%.

Measured on the best strict rewrite by tokens (the classifier `decidable` helper, decrement absorbed). The twin gains `undecided_spec` in `abs.rs`. Every public function keeps its `ensures`. 94 items verify: two helpers became one.

| | rlimit | wall, `--num-threads 1`, 5 alternating runs |
|---|---:|---:|
| pin `249f932` twin | 29,173,557 | 17.34 s ± 0.68 |
| simplified twin | 29,315,396 (+0.49%) | 17.46 s ± 0.79 |

Slower, within noise. `approve` and `reject` cost more after the rewrite (+40 k and +61 k rlimit). Unchanged functions drift up to ±10% between the two runs, so per-function deltas under that are not signal.

Kani was not run. It checks the real core within bounds and is where code shape matters (CBMC memory), but the core is already shaped for it, and the tiers that shrink the most are the ones that trade that away.

## Method

1. `rs2egg` parses the core with `syn` and writes each function body as one term in a generic Rust IR (`ir.egg`). Cost = nodes. List spines are free. Signatures are counted by the same visitor.
2. `search.py` builds the rewrite system from the encoded source:
   - beta: inline `authenticate`, `decidable_request`, `live_agent_registration`, `proof_for` per site. Every subset of the three single-purpose helpers may also be inlined everywhere and deleted.
   - commutation: a statement that cannot exit and writes only locals swaps with an independent neighbour. Two statements that can each exit never swap, so error order is fixed.
   - library learning: every run of two or more statements shared by two functions, modulo `let` mutability, and every single-function guard chain becomes a candidate helper. Params are by value, or by reference when still live. Its signature is synthesised and costed by `rs2egg`. Each gives an outline rule.
   - strict laws: outline, guard-chain/classifier duality, `let x = r?; Ok(x)` → `r`, `Some(f(o?))`, clone → move, closure braces, while-counter → `for`.
   - `inv` and `trade` rulesets as above.
3. For each tier, elimination set (8) and helper subset (none, singles, pairs of the top 6): saturate, extract every root, total the public functions plus every private function and helper still called. 704 egglog runs, about 10 minutes on 4 cores.

The laws are written by hand and listed in `search.py`. egglog chose which to apply and where. The candidates came from five independent hand-search lenses (cross-function, local algebra, invariants, shell, loops), and each class they found became a law here.

Limits. Anti-unification is exact up to `let` mutability, not up to renaming. Helper bounds come from a small field-type table. The `for` law trusts that the loop body doesn't write the counter (true for `approvals`, the only match). The AST metric favours inlining two-use helpers, which is why "strict" is mostly duplication. The shell (833 nodes) was measured but not searched: Verus and Kani don't reach it, and the best hand result there is −4% of shell tokens.

## Run

```bash
git submodule update --init projects/near-approval/source-mirror
projects/near-approval/egglog/run.sh            # builds egglog d89bc58 into tools/.cache, then searches
SMOKE=1 projects/near-approval/egglog/run.sh    # 56 runs, about a minute
python3 -B projects/near-approval/egglog/fncount.py <lib.rs>   # tokens per fn
```

`results/` holds the run behind this page: `report.json`, `candidates.json`, the encoded core (`core-base.egg`), the baseline and the best program per tier as Rust (`baseline.rs`, `best-*.rs`, signatures elided), the Verus timings (`verus.tsv`) and the SMT effort per module and core function (`verus-share.tsv`). The simplified twin itself is not committed. It was a scratch copy.
