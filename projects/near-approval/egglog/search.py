"""Equality-saturation simplification of approval-core with egglog (v2).

Mechanical pipeline from the encoded source (core-base.egg, made by rs2egg):

  elimination  every subset of single-purpose private fns (decidable_request,
               live_agent_registration, proof_for) may be inlined at all its
               sites and deleted (beta reduction);
  variants     statement-level beta of authenticate/decidable_request, and
               commutation of a non-exiting, store-free local update with an
               independent neighbour;
  learning     anti-unification: every run of >= 2 statements shared by two
               functions (modulo let-mutability), and every single-function
               guard chain, becomes a candidate helper (params by value, or by
               reference when still live after the run; results = bindings
               live after it); its signature is synthesised and costed by rs2egg;
  laws         strict: outline (run => call), classifier/guard duality
               (if-chain over a guard chain's conditions == match on the
               helper's Result), `let x = r?; Ok(x)` => `r`, tail
               `o.map(|a| f(a))` => `Some(f(o?))` in Option fns, clone => move
               of a field an earlier guard proved equal, closure braces;
               inv: INV-8, INV-9, dead approve LogFull;
               trade: find-next loop fusion, while-counter => for-range;
  extraction   egglog tree extraction of every root (fns and helpers); total =
               public fns + private fns still called + helpers still called,
               signatures included; outer search over elimination x helper
               subsets per tier.

usage: search.py <core-base.egg> <core lib.rs> <ir.egg> <egglog> <rs2egg> <outdir> [workers]
"""
import itertools, json, os, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(__file__))
from eggcost import parse, cost
import egg2rs

BASE, CORE_RS, IR, EGGLOG, RS2EGG, OUT = sys.argv[1:7]
WORKERS = int(sys.argv[7]) if len(sys.argv) > 7 else 2
os.makedirs(OUT, exist_ok=True)
src = open(BASE).read()
SIG = {m.group(1): int(m.group(2)) for m in re.finditer(r";; sig (\w+) (\d+)", src)}
REFS = {m.group(1): set(m.group(2).split()) for m in re.finditer(r";; refs (\w+) ?(.*)", src)}
FN0 = {m.group(1): parse(m.group(2))[0] for m in re.finditer(r"\(let \$(\w+) (.*)\)\n", src)}
core_src = open(CORE_RS).read()
OPTION_FNS = {f for f in FN0 if re.search(rf"fn {f}\b[^{{]*?->\s*(\(\w+:\s*)?Option<", core_src, re.S)}
PRIVATE = {"authenticate", "live_agent_registration", "decidable_request", "proof_for"}
ELIMINABLE = ["decidable_request", "live_agent_registration", "proof_for"]

# ---------------------------------------------------------------- term utils
def show(t):
    if isinstance(t, str): return t
    return "(" + " ".join([t[0]] + [show(x) for x in t[1]]) + ")"

def unlist(t, cons, nil):
    out = []
    while t[0] == cons:
        out.append(t[1][0]); t = t[1][1]
    assert t[0] == nil, t
    return out

def mklist(items, cons, nil, tail=None):
    t = tail if tail is not None else (nil, [])
    for it in reversed(items):
        t = (cons, [it, t])
    return t

def V(n): return ("V", [f'"{n}"'])
def name_of(t): return t[1][0].strip('"')

def walk(t):
    yield t
    if not isinstance(t, str):
        for k in t[1]:
            yield from walk(k)

def vars_read(t):
    """Variables read (a Call's function position is a callee, not a variable)."""
    if isinstance(t, str): return set()
    if t[0] == "V": return {name_of(t)}
    if t[0] == "Call" and t[1][0][0] == "V":
        return vars_read(t[1][1])
    out = set()
    for k in t[1]: out |= vars_read(k)
    return out

def callees(t):
    return {name_of(x[1][0]) for x in walk(t) if not isinstance(x, str) and x[0] == "Call" and x[1][0][0] == "V"} | \
        {x[1][1].strip('"') for x in walk(t) if not isinstance(x, str) and x[0] == "MC"}

STORE_WRITES = {"insert_principal", "remove_principal", "push_request", "replace_request",
                "push_approval", "increment_registration_count", "insert_revocation"}

def store_write(t):
    return any(not isinstance(x, str) and x[0] == "MC" and x[1][1].strip('"') in STORE_WRITES for x in walk(t))

def can_exit(t):
    return any(not isinstance(x, str) and x[0] in ("Ret", "Try", "Brk") for x in walk(t))

def binds(s):
    if s[0] != "SLet": return set()
    return {name_of(x) for x in walk(s[1][0]) if not isinstance(x, str) and x[0] in ("PId", "PMut")}

def writes_local(s):
    w = set(binds(s))
    for x in walk(s):
        if not isinstance(x, str) and x[0] in ("Asg", "OpAsg"):
            lhs = x[1][0] if x[0] == "Asg" else x[1][1]
            while lhs[0] == "Fld": lhs = lhs[1][0]
            if lhs[0] == "V": w.add(name_of(lhs))
    return w

def independent(a, b):
    if store_write(a) or store_write(b): return False
    mov = lambda s: not can_exit(s) and s[0] in ("SSemi", "SLet")
    if not (mov(a) or mov(b)): return False
    wa, wb, ra, rb = writes_local(a), writes_local(b), vars_read(a), vars_read(b)
    return not (wa & (rb | wb)) and not (wb & ra)

def subst(t, m):
    if isinstance(t, str): return t
    h, k = t
    if h == "V" and name_of(t) in m: return m[name_of(t)]
    if h in ("PId", "PMut") and name_of(t) in m and m[name_of(t)][0] == "V":
        return (h, [m[name_of(t)][1][0]])
    return (h, [subst(x, m) for x in k])

def norm_mut(t):
    """Let-mutability is a property of the binding site, not of the run."""
    if isinstance(t, str): return t
    h, k = t
    return ("PId" if h == "PMut" else h, [norm_mut(x) for x in k])

def body_stmts(b):
    assert b[0] == "Blk"
    return unlist(b[1][0], "SCons", "SNil")

def blk(ss): return ("Blk", [mklist(ss, "SCons", "SNil")])

def replace_term(t, old, new):
    if t == old: return new
    if isinstance(t, str): return t
    return (t[0], [replace_term(x, old, new) for x in t[1]])

# ------------------------------------------------------------- beta inlining
PARAMS = {"authenticate": ["store", "caller", "role"],
          "decidable_request": ["store", "request_id"],
          "live_agent_registration": ["store", "request"],
          "proof_for": ["self", "approval"]}

def arg_value(a):
    """A by-reference parameter bound to `&x` reads `x` (auto-deref on fields)."""
    return a[1][0] if a[0] == "Ref" else a

def inline_stmt(FN, s, live_after):
    if s[0] != "SLet": return None
    pat, rhs = s[1]
    if rhs[0] != "Try" or rhs[1][0][0] != "Call": return None
    f = rhs[1][0][1][0]
    if f[0] != "V" or name_of(f) not in ("authenticate", "decidable_request"): return None
    name = name_of(f)
    args = unlist(rhs[1][0][1][1], "ECons", "ENil")
    m = {p: arg_value(a) for p, a in zip(PARAMS[name], args)}
    *pre, last = body_stmts(FN[name])
    ret = unlist(last[1][0][1][1], "ECons", "ENil")[0]
    rets = unlist(ret[1][0], "ECons", "ENil") if ret[0] == "Tup" else [ret]
    pats = unlist(pat[1][0], "PCons", "PNil") if pat[0] == "PTup" else [pat]
    if len(pats) != len(rets) or any(r[0] != "V" for r in rets): return None
    callee_locals = set().union(*[binds(x) for x in pre])
    ren, mut = {}, {}
    for p, r in zip(pats, rets):
        ren[name_of(r)] = ("V", [p[1][0]]); mut[name_of(p)] = p[0] == "PMut"
    if (callee_locals - set(ren)) & live_after: return None
    m.update(ren)
    out = []
    for x in pre:
        y = subst(x, m)
        if y[0] == "SLet" and y[1][0][0] in ("PId", "PMut") and name_of(y[1][0]) in mut:
            y = ("SLet", [("PMut" if mut[name_of(y[1][0])] else "PId", y[1][0][1]), y[1][1]])
        out.append(y)
    return out

def inline_expr_fn(FN, name, t):
    """Inline every call of a single-expression private fn inside t."""
    if isinstance(t, str): return t
    h, k = t
    k = [inline_expr_fn(FN, name, x) for x in k]
    t = (h, k)
    body = body_stmts(FN[name])
    assert len(body) == 1 and body[0][0] == "SExp"
    e = body[0][1][0]
    if h == "Call" and k[0] == V(name):
        args = unlist(k[1], "ECons", "ENil")
        return subst(e, {p: arg_value(a) for p, a in zip(PARAMS[name], args)})
    if h == "MC" and k[1] == f'"{name}"':
        args = [k[0]] + unlist(k[2], "ECons", "ENil")
        return subst(e, {p: arg_value(a) for p, a in zip(PARAMS[name], args)})
    return t

def eliminate(FN, names):
    FN = dict(FN)
    for n in names:
        if n == "decidable_request":
            for f in list(FN):
                if f == n: continue
                ss = body_stmts(FN[f]); out, changed = [], False
                for i, s in enumerate(ss):
                    live = set().union(*[vars_read(x) for x in ss[i + 1:]]) if i + 1 < len(ss) else set()
                    inl = inline_stmt(FN, s, live) if "decidable_request" in callees(s) else None
                    if inl: out += inl; changed = True
                    else: out.append(s)
                if changed: FN[f] = blk(out)
        else:
            for f in list(FN):
                if f != n: FN[f] = inline_expr_fn(FN, n, FN[f])
        del FN[n]
    return FN

# ------------------------------------------------------------------ variants
def inline_variants(FN, f):
    ss = body_stmts(FN[f]); variants = [ss]
    for i, s in enumerate(ss):
        live = set().union(*[vars_read(x) for x in ss[i + 1:]]) if i + 1 < len(ss) else set()
        inl = inline_stmt(FN, s, live) if any(n in FN and n in callees(s) for n in ("authenticate", "decidable_request")) else None
        if inl is not None:
            key = show(s)
            for v in list(variants):
                txt = [show(x) for x in v]
                if key in txt:
                    j = txt.index(key); variants.append(v[:j] + inl + v[j + 1:])
    return variants

def commute_variants(ss, limit=300):
    seen, frontier = {tuple(map(show, ss))}, [ss]
    while frontier and len(seen) < limit:
        nxt = []
        for v in frontier:
            for i in range(len(v) - 1):
                if independent(v[i], v[i + 1]):
                    w = v[:i] + [v[i + 1], v[i]] + v[i + 2:]
                    k = tuple(map(show, w))
                    if k not in seen: seen.add(k); nxt.append(w)
        frontier = nxt
    return [[parse(s)[0] for s in k] for k in seen]

# --------------------------------------------------------- library learning
A_FIELDS = {"signer", "predecessor", "account_id", "agent_account_id", "approver_account_id"}
K_FIELDS = {"signer_key", "agent_key", "approver_key"}
OWNED_TY = {"request": "ActionRequest<A, K>", "agent": "Principal<A>", "approver": "Principal<A>",
            "principal": "Principal<A>", "request_id": "RequestId", "now": "BlockTime", "role": "Role",
            "approval": "Approval<A, K>", "id": "RequestId", "registration_id": "RegistrationId"}
REF_TY = {"store": "S", "caller": "Caller<A, K>", "action": "str", "request": "ActionRequest<A, K>",
          "key": "K", "proof": "ApprovalProof<A, K>"}
CALL_BOUNDS = {"authenticate": {"A: PartialEq"}, "live_agent_registration": {"A: PartialEq"},
               "decidable_request": {"A: PartialEq"}, "proof_for": {"A: Clone", "K: Clone"},
               "status_of": {"A: PartialEq"}}

def bounds_of(run):
    b = set()
    for x in walk(("Seq", run)):
        if isinstance(x, str): continue
        if x[0] == "MC" and x[1][1] == '"clone"' and x[1][0][0] == "Fld":
            fld = x[1][0][1][1].strip('"')
            if fld in A_FIELDS: b.add("A: Clone")
            if fld in K_FIELDS: b.add("K: Clone")
        if x[0] == "Bin" and x[1][0] in ('"=="', '"!="'):
            for side in x[1][1:]:
                if side[0] == "Fld" and side[1][1].strip('"') in A_FIELDS: b.add("A: PartialEq")
        if x[0] == "Call" and x[1][0][0] == "V": b |= CALL_BOUNDS.get(name_of(x[1][0]), set())
        if x[0] == "MC": b |= CALL_BOUNDS.get(x[1][1].strip('"'), set())
    return b

def sig_cost(rust_sig):
    with tempfile.NamedTemporaryFile("w", suffix=".rs", delete=False) as f:
        f.write(rust_sig + " {}\n"); path = f.name
    out = subprocess.run([RS2EGG, path], capture_output=True, text=True, check=True).stdout
    os.unlink(path)
    return int(re.search(r";; sig \w+ (\d+)", out).group(1))

GUARD = lambda s: s[0] == "SExp" and s[1][0][0] == "If" and s[1][0][1][2][0] == "NoE" and \
    body_stmts(s[1][0][1][1])[0][0] == "SSemi" and body_stmts(s[1][0][1][1])[0][1][0][0] == "Ret"

def guard_err(s):
    r = body_stmts(s[1][0][1][1])[0][1][0][1][0]      # Ret's expr: Err(e)
    return unlist(r[1][1], "ECons", "ENil")[0]

def let_okor(s):
    if s[0] != "SLet" or s[1][1][0] != "Try": return None
    t = s[1][1][1][0]
    if t[0] == "MC" and t[1][1] == '"ok_or"':
        return t[1][0], unlist(t[1][2], "ECons", "ENil")[0]
    return None

def guard_chain(run):
    """guards+ then `let x = E.ok_or(e)?` then non-exiting, store-free statements."""
    i = 0
    while i < len(run) and GUARD(run[i]): i += 1
    if i == 0 or i >= len(run) or let_okor(run[i]) is None: return None
    if any(can_exit(s) or store_write(s) for s in run[i + 1:]): return None
    return [(s[1][0][1][0], guard_err(s)) for s in run[:i]], let_okor(run[i]), name_of(run[i][1][0])

class Cand:
    pass

def make_candidate(run, sites, name):
    """sites: list of (fn, statements-after-run) for liveness and ref-ness."""
    bound, free = set(), []
    for s in run:
        for v in sorted(vars_read(s)):
            if v not in bound and v not in free:
                free.append(v)
        bound |= binds(s)
    mutated = set().union(*[writes_local(s) for s in run])
    live = set().union(*[set().union(*[vars_read(x) for x in after] or [set()]) for _, after in sites])
    results = sorted((bound & live) | ((mutated - bound) & live))
    params = []
    for v in free:
        ref_at_site = any(v in REFS.get(f, set()) for f, _ in sites)
        if v == "store" or ref_at_site or (v in live and v not in mutated and v in REF_TY):
            kind = "mutref" if v == "store" and any(store_write(s) for s in run) else "ref"
        else:
            kind = "val"
        if kind == "val" and v not in OWNED_TY: return None
        if kind != "val" and v not in REF_TY: return None
        params.append((v, kind))
    for r in results:
        if r not in OWNED_TY: return None
    exits = any(can_exit(s) for s in run)
    # helper body: the run, with `&x` of a by-ref param read as `x`
    refp = {v for v, k in params if k != "val"}
    def deref(t):
        if isinstance(t, str): return t
        if t[0] == "Ref" and t[1][0][0] == "V" and name_of(t[1][0]) in refp: return t[1][0]
        return (t[0], [deref(x) for x in t[1]])
    hrun = [deref(s) for s in run]
    # a binding the run itself mutates must be `let mut` in the helper
    later = lambda i: set().union(*[writes_local(x) for x in hrun[i + 1:]] or [set()])
    hrun = [("SLet", [("PMut", s[1][0][1]), s[1][1]]) if s[0] == "SLet" and s[1][0][0] == "PId"
            and name_of(s[1][0]) in later(i) else s for i, s in enumerate(hrun)]
    res = [V(r) for r in results]
    tail = ("Tup", [mklist(res, "ECons", "ENil")]) if len(res) != 1 else res[0]
    if not res: tail = ("Tup", [("ENil", [])])
    ret = ("Call", [("P", ['"Ok"']), mklist([tail], "ECons", "ENil")]) if exits else tail
    body_ss = hrun + ([("SExp", [ret])] if (res or exits) else [])
    # `let x = r?; Ok(x)` => `r` (same error type): keeps the helper in its natural form
    if len(body_ss) >= 2 and body_ss[-2][0] == "SLet" and body_ss[-2][1][0][0] in ("PId", "PMut") \
            and body_ss[-2][1][1][0] == "Try" and ret[0] == "Call" and tail == V(name_of(body_ss[-2][1][0])):
        body_ss = body_ss[:-2] + [("SExp", [body_ss[-2][1][1][1][0]])]
    body = blk(body_ss)
    # signature
    ps = []
    for v, k in params:
        ty = OWNED_TY.get(v) if k == "val" else ("&mut " if k == "mutref" else "&") + REF_TY[v]
        ps.append(f"{'mut ' if k == 'val' and v in mutated else ''}{v}: {ty}")
    rty = [OWNED_TY[r] for r in results]
    rt = (rty[0] if len(rty) == 1 else "(" + ", ".join(rty) + ")") if rty else "()"
    if exits: rt = f"Result<{rt}, ApprovalError>"
    bnds = bounds_of(run)
    gens = ["A", "K"] + (["S"] if "store" in free else [])
    where = []
    for tv in ("A", "K"):
        bs = sorted(b.split(": ")[1] for b in bnds if b.startswith(tv))
        if bs: where.append(f"{tv}: {' + '.join(bs)}")
    if "store" in free: where.append("S: Store<A, K>")
    # drop generic params a signature never mentions
    sig_txt = f"fn {name}<{', '.join(gens)}>({', '.join(ps)}) -> {rt}" + (f" where {', '.join(where)}" if where else "")
    used = set(re.findall(r"\b[AKS]\b", sig_txt.split("<", 1)[1].split(">", 1)[1] if ">" in sig_txt else ""))
    gens = [g for g in gens if g in used or any(w.startswith(g + ":") for w in where)]
    sig_txt = f"fn {name}<{', '.join(gens)}>({', '.join(ps)}) -> {rt}" + (f" where {', '.join(where)}" if where else "")
    c = Cand()
    c.name, c.run, c.params, c.results, c.exits, c.body = name, run, params, results, exits, body
    c.sig_txt, c.sig = sig_txt, sig_cost(sig_txt)
    c.chain = guard_chain(run)
    return c

def call_stmt(c, fn, mut_names):
    args = []
    for v, k in c.params:
        if k == "val" or v == "store" or v in REFS.get(fn, set()): args.append(V(v))
        else: args.append(("Ref", [V(v)]))
    call = ("Call", [V(c.name), mklist(args, "ECons", "ENil")])
    if c.exits: call = ("Try", [call])
    if not c.results: return ("SSemi", [call])
    pats = [("PMut" if r in mut_names else "PId", [f'"{r}"']) for r in c.results]
    pat = pats[0] if len(pats) == 1 else ("PTup", [mklist(pats, "PCons", "PNil")])
    return ("SLet", [pat, call])

# --------------------------------------------------------------------- laws
STRICT_LAWS = r"""
(ruleset strict)
;; `|p| { e }` -> `|p| e`
(rewrite (Clo ps (Blk (SCons (SExp e) (SNil)))) (Clo ps e) :ruleset strict)
;; (No `&&` associativity: with INV-8's absorption it makes a cyclic e-class
;; grow without bound, and it is cost-neutral here.)
;; `let x = r?; Ok(x)` at a fn tail -> `r` (identical error type: ApprovalError)
(rewrite (SCons (SLet (PId x) (Try r)) (SCons (SExp (Call (P "Ok") (ECons (V x) (ENil)))) (SNil)))
         (SCons (SExp r) (SNil)) :ruleset strict)
(rewrite (SCons (SLet (PMut x) (Try r)) (SCons (SExp (Call (P "Ok") (ECons (V x) (ENil)))) (SNil)))
         (SCons (SExp r) (SNil)) :ruleset strict)
;; clone -> move: authenticate's KeyAccountMismatch guard proved
;; approver.account_id == caller.signer (structural ==, ASM-IDTYPE), and
;; nothing reads approver.account_id afterwards.
(rewrite (FCons "approver_account_id" (MC (Fld (V "caller") "signer") "clone" (ENil)) r)
         (FCons "approver_account_id" (Fld (V "approver") "account_id") r) :ruleset strict)
;; `let mut i = a; while i < b { s; i += 1 }`, i not read after and s not writing i
;; -> `for i in a..b { s }` (fires only once a loop has that shape: after the
;; trade fusion or the INV-3 flattening)
(rewrite (SCons (SLet (PMut i) a) (SCons (SExp (While (Bin "<" (V i) b)
            (Blk (SCons s (SCons (SSemi (OpAsg "+=" (V i) (L "1"))) (SNil)))))) rest))
         (SCons (SExp (For (PId i) (Rng a b) (Blk (SCons s (SNil))))) rest)
         :when ((= (dead i rest) true)) :ruleset strict)
"""

INV_LAWS = r"""
(ruleset inv)
;; INV-8 (props.rs; Kani F-14 mutants are equivalent under it)
(rewrite (Bin "&&" (Bin "&&" (Bin "==" (Fld (V p) "role") (P "Role::Agent"))
                             (Bin "==" (Fld (V p) "account_id") (Fld r "agent_account_id")))
                   (Bin "<=" (Fld (V p) "active_from") (Fld r "id")))
         (Bin "<=" (Fld (V p) "active_from") (Fld r "id")) :ruleset inv)
;; INV-9: a decidable request's agent has pending >= 1
(rewrite (Asg (Fld (V a) "pending") (MC (Fld (V a) "pending") "saturating_sub" (ECons (L "1") (ENil))))
         (OpAsg "-=" (Fld (V a) "pending") (L "1")) :ruleset inv)
;; INV-0/INV-5 + LEM-2: while a request is pending the approval log is not full
(rewrite (SCons (SLet (PId "approval_index") (MC (V "store") "approval_count" (ENil)))
          (SCons (SExp (If (Bin "==" (V "approval_index") (P "u64::MAX"))
                           (Blk (SCons (SSemi (Ret (Call (P "Err") (ECons (P "ApprovalError::LogFull") (ENil))))) (SNil))) (NoE)))
          (SCons (SLet (PId "approval") (St "Approval" (FCons "approval_index" (V "approval_index") rf)))
          rest)))
         (SCons (SLet (PId "approval") (St "Approval" (FCons "approval_index" (MC (V "store") "approval_count" (ENil)) rf)))
          rest) :ruleset inv)
"""

INV_LAWS += r"""
;; INV-3 (every log slot below approval_count names an approved request): the
;; find-next loop never skips, so it is a flat loop that stops at the first gap.
;; Each pass still pushes once or ends (the Kani-friendly shape).
(rewrite (Loop (Blk (SCons (SLet (PMut fnd) (P "None"))
          (SCons (SExp (While (Bin "&&" (MC (V fnd) "is_none" (ENil)) c)
                    (Blk (SCons (SExp (If (LetC (PTS "Some" (PCons (PId id) (PNil))) src) (Blk (SCons (SSemi (Asg (V fnd) v)) (SNil))) (NoE)))
                         (SCons step (SNil))))))
          (SCons (SExp (Match (V fnd) (ACons (PTS "Some" (PCons (PId p) (PNil))) push
                                      (ACons (PId "None") (Brk) (ANil)))))
          (SNil))))))
         (While c (Blk (SCons (SExp (Match (MC src "and_then" (ECons (Clo (PCons (PId id) (PNil)) v) (ENil)))
                                           (ACons (PTS "Some" (PCons (PId p) (PNil))) push (ACons (PId "None") (Brk) (ANil)))))
                   (SCons step (SNil)))))
         :ruleset inv)
"""

TRADE_LAWS = r"""
(ruleset trade)
;; find-next loop fusion (CBMC: symbolic page offsets; the reason upstream nests)
(rewrite (Loop (Blk (SCons (SLet (PMut fnd) (P "None"))
          (SCons (SExp (While (Bin "&&" (MC (V fnd) "is_none" (ENil)) c)
                    (Blk (SCons (SExp (If (LetC pt src) (Blk (SCons (SSemi (Asg (V fnd) v)) (SNil))) (NoE)))
                         (SCons step (SNil))))))
          (SCons (SExp (Match (V fnd) (ACons (PTS "Some" (PCons (PId p) (PNil))) push
                                      (ACons (PId "None") (Brk) (ANil)))))
          (SNil))))))
         (While c (Blk (SCons (SExp (If (LetC pt src)
                    (Blk (SCons (SExp (If (LetC (PTS "Some" (PCons (PId p) (PNil))) v)
                                          (Blk (SCons (SSemi push) (SNil))) (NoE))) (SNil))) (NoE)))
                   (SCons step (SNil)))))
         :ruleset trade)
"""

def option_tail_rules(FN):
    """In an Option-returning fn, tail `o.map(|a| f(.. a ..))` -> `Some(f(.. o? ..))`
    when `a` is used once and everything evaluated before it is a variable."""
    out = []
    for f in FN:
        if f not in OPTION_FNS: continue
        ss = body_stmts(FN[f])
        t = ss[-1]
        if t[0] != "SExp" or t[1][0][0] != "MC" or t[1][0][1][1] != '"map"': continue
        o = t[1][0][1][0]
        clo = unlist(t[1][0][1][2], "ECons", "ENil")[0]
        if clo[0] != "Clo": continue
        ps = unlist(clo[1][0], "PCons", "PNil")
        if len(ps) != 1 or ps[0][0] != "PId": continue
        a, b = name_of(ps[0]), clo[1][1]
        if b[0] == "Blk": continue
        uses = [x for x in walk(b) if not isinstance(x, str) and x == V(a)]
        if len(uses) != 1: continue
        new_tail = ("SExp", [("Call", [("P", ['"Some"']), mklist([subst(b, {a: ("Try", [o])})], "ECons", "ENil")])])
        out.append(f"(rewrite (SCons {show(t)} (SNil)) (SCons {show(new_tail)} (SNil)) :ruleset strict)")
    return out

def classifier_rules(FN, c):
    """if c1 {v1} else if c2 {v2} .. else if E.is_some() {vk} else {vn}
       == match helper(..) { Ok(_) => vk, Err(e1) => v1, .., Err(_) => vn }"""
    if not c.chain: return []
    guards, (E, elast), _ = c.chain
    errs = [show(e) for _, e in guards] + [show(elast)]
    if len(set(errs)) != len(errs): return []
    refp = {v for v, k in c.params if k != "val"}
    def deref(t):
        if isinstance(t, str): return t
        if t[0] == "Ref" and t[1][0][0] == "V" and name_of(t[1][0]) in refp: return t[1][0]
        return (t[0], [deref(x) for x in t[1]])
    conds = [deref(g) for g, _ in guards]
    E = deref(E)
    rules = []
    for f in FN:
        # the if-chain must read the helper's params with the same names
        def chain(i, vs):
            if i < len(conds):
                return f"(If {show(conds[i])} (Blk (SCons (SExp {vs[i]}) (SNil))) {chain(i + 1, vs)})"
            return f"(If (MC {show(E)} \"is_some\" (ENil)) (Blk (SCons (SExp {vs[i]}) (SNil))) (Blk (SCons (SExp {vs[i + 1]}) (SNil))))"
        vs = [f"cv{i}" for i in range(len(conds) + 2)]
        lhs = chain(0, vs)
        txt = show(FN[f])
        # quick filter: only fns that contain the conditions
        if not all(show(x) in txt for x in conds + [E]): continue
        args = []
        for v, k in c.params:
            if k == "val" or v == "store" or v in REFS.get(f, set()): args.append(V(v))
            else: args.append(("Ref", [V(v)]))
        call = ("Call", [V(c.name), mklist(args, "ECons", "ENil")])
        arms = f"(ACons (PTS \"Ok\" (PCons (PWild) (PNil))) {vs[len(conds)]} "
        for i, (_, e) in enumerate(guards):
            arms += f"(ACons (PTS \"Err\" (PCons (PPath {e[1][0]}) (PNil))) {vs[i]} "
        arms += f"(ACons (PTS \"Err\" (PCons (PWild) (PNil))) {vs[len(conds) + 1]} (ANil))" + ")" * (len(guards) + 1)
        rules.append(f"(rewrite {lhs} (Match {show(call)} {arms}) :ruleset strict)")
    return rules

# ------------------------------------------------------------------ search
def analyse(elim):
    FN = eliminate(FN0, elim)
    variants = {f: [v2 for v in inline_variants(FN, f) for v2 in commute_variants(v)] for f in FN}
    # shared runs (mutability-normalised) and single-fn guard chains
    subs = {}
    for f in FN:
        acc = {}
        for v in variants[f]:
            n = [show(norm_mut(x)) for x in v]
            for i in range(len(v)):
                for j in range(i + 2, len(v) + 1):
                    acc.setdefault(tuple(n[i:j]), []).append((v[i:j], v[j:]))
        subs[f] = acc
    runs = {}
    for a, b in itertools.combinations(FN, 2):
        for r in subs[a].keys() & subs[b].keys():
            runs.setdefault(r, set()).update({a, b})
    for f in FN:
        for r, occ in subs[f].items():
            if guard_chain([parse(x)[0] for x in r]):
                runs.setdefault(r, set()).add(f)
    cands = []
    for r, fns in runs.items():
        sites = [(f, after) for f in fns for (_, after) in subs[f][r]]
        run = [parse(x)[0] for x in r]
        c = make_candidate(run, sites, f"h{len(cands)}")
        if not c: continue
        c.fns = sorted(fns)
        # site forms: each concrete (mutability-carrying) occurrence of the run
        c.forms = {}
        for f in fns:
            for (occ, after) in subs[f][r]:
                muts = {name_of(x) for x in walk(("Seq", occ)) if not isinstance(x, str) and x[0] == "PMut"}
                muts |= {v for v in c.results if any(v in writes_local(x) for x in after)}
                c.forms[tuple(show(x) for x in occ)] = (f, muts)
        rc = sum(cost(x) for x in run)
        c.bound = len(fns) * (rc - cost(call_stmt(c, c.fns[0], set()))) - (cost(c.body) + c.sig)
        if c.bound > 0 or c.chain:
            cands.append(c)
    cands.sort(key=lambda c: (-bool(c.chain), -c.bound))
    return FN, variants, cands[:6]

def program(FN, variants, cands, use, tiers):
    p = [open(IR).read(),
         "(constructor For (Pat E E) E)\n(constructor Rng (E E) E)",
         "(function dead (String SL) bool :merge (and old new))",
         STRICT_LAWS]
    if "inv" in tiers: p.append(INV_LAWS)
    if "trade" in tiers: p.append(TRADE_LAWS)
    p.append("(ruleset beta)")
    roots = dict(FN)
    for c in use: roots[c.name] = c.body
    for f, b in roots.items():
        p.append(f"(let ${f} {show(b)})")
    rules = []
    for f in FN:
        ss = body_stmts(FN[f])
        for i, s in enumerate(ss):
            live = set().union(*[vars_read(x) for x in ss[i + 1:]]) if i + 1 < len(ss) else set()
            inl = inline_stmt(FN, s, live) if any(n in FN and n in callees(s) for n in ("authenticate", "decidable_request")) else None
            if inl:
                rules.append(f"(rewrite (SCons {show(s)} rest) {show(mklist(inl, 'SCons', 'SNil', ('REST', [])))} :ruleset beta)".replace("(REST)", "rest"))
    pairs = set()
    for f in FN:
        for v in variants[f]:
            for i in range(len(v) - 1):
                if independent(v[i], v[i + 1]): pairs.add((show(v[i]), show(v[i + 1])))
    for a, b in sorted(pairs):
        rules.append(f"(rewrite (SCons {a} (SCons {b} rest)) (SCons {b} (SCons {a} rest)) :ruleset beta)")
    for c in use:
        for occ, (f, muts) in c.forms.items():
            run = "".join(f"(SCons {x} " for x in occ) + "rest" + ")" * len(occ)
            rules.append(f"(rewrite {run} (SCons {show(call_stmt(c, f, muts))} rest) :ruleset beta)")
        rules += classifier_rules(FN, c)
    rules += option_tail_rules(FN)
    if True:
        # liveness facts for the for-range law: `i` is not read after the loop
        for f in FN:
            ss = body_stmts(FN[f])
            for k in range(len(ss)):
                rest = mklist(ss[k:], "SCons", "SNil")
                dead_vars = {x for x in ("i",) if x not in vars_read(("Seq", ss[k:]))}
                for x in dead_vars:
                    p.append(f"(set (dead \"{x}\" {show(rest)}) true)")
    seen = set()
    for r in rules:
        if r not in seen: seen.add(r); p.append(r)
    sched = "(run-schedule (saturate (seq (saturate beta) (saturate strict)" + \
        (" (saturate inv)" if "inv" in tiers else "") + (" (saturate trade)" if "trade" in tiers else "") + ")))"
    p.append(sched)
    for f in roots: p.append(f"(extract ${f})")
    return "\n".join(p), list(roots)

def evaluate(job):
    elim, FN, variants, use, tiers = job
    prog, roots = program(FN, variants, [], use, tiers)
    tag = "+".join(["strict"] + tiers) + "__" + ("-".join(elim) or "noelim") + "__" + ("_".join(c.name for c in use) or "nohelper")
    path = f"{OUT}/{tag}.egg"
    open(path, "w").write(prog)
    for attempt in range(3):
        r = subprocess.run([EGGLOG, path], capture_output=True, text=True, timeout=900)
        if r.returncode >= 0: break   # negative: killed (OOM from a neighbour); retry
    if r.returncode != 0:
        raise SystemExit(f"egglog failed on {path}:\n{r.stderr[-3000:]}")
    terms = [l for l in r.stdout.splitlines() if l.startswith("(")]
    assert len(terms) == len(roots), (len(terms), len(roots), path)
    ext = dict(zip(roots, [parse(t)[0] for t in terms]))
    public = [f for f in FN if f not in PRIVATE]
    called = set().union(*[callees(ext[f]) for f in public])
    helpers = {c.name: c for c in use}
    live, frontier = set(), [x for x in list(PRIVATE) + list(helpers) if x in called]
    while frontier:
        x = frontier.pop()
        if x in live or x not in ext: continue
        live.add(x); frontier += [y for y in list(PRIVATE) + list(helpers) if y in callees(ext[x])]
    total = sum(cost(ext[f]) + SIG[f] for f in public)
    total += sum(cost(ext[f]) + SIG[f] for f in live if f in FN)
    total += sum(cost(ext[h]) + helpers[h].sig for h in live if h in helpers)
    return total, tag, ext, sorted(live), path

def main():
    base_total = sum(cost(FN0[f]) + SIG[f] for f in FN0)
    jobs, meta = [], {}
    for k in range(len(ELIMINABLE) + 1):
        for elim in itertools.combinations(ELIMINABLE, k):
            if os.environ.get("SMOKE") and elim not in [(), ("decidable_request", "live_agent_registration")]:
                continue
            FN, variants, cands = analyse(list(elim))
            meta[elim] = [dict(name=c.name, fns=c.fns, sig=c.sig_txt, sig_cost=c.sig, body=cost(c.body),
                               bound=c.bound, chain=bool(c.chain), run=[show(x) for x in c.run]) for c in cands]
            subsets = [[]] + [[c] for c in cands] + [list(x) for x in itertools.combinations(cands, 2)]
            if os.environ.get("SMOKE"):
                subsets = subsets[:1 + len(cands)]
            for tiers in ([], ["inv"], ["trade"], ["inv", "trade"]):
                for use in subsets:
                    jobs.append((list(elim), FN, variants, use, tiers))
    json.dump({"-".join(k) or "noelim": v for k, v in meta.items()}, open(f"{OUT}/candidates.json", "w"), indent=1)
    print(f"{len(jobs)} egglog runs", flush=True)
    with ThreadPoolExecutor(WORKERS) as ex:
        results = list(ex.map(lambda j: (j, evaluate(j)), jobs))
    report = {"baseline": base_total, "tiers": {}}
    for tiers in ([], ["inv"], ["trade"], ["inv", "trade"]):
        tag = "+".join(["strict"] + tiers)
        rs = [(r, j) for j, r in results if j[4] == tiers]
        (total, rtag, ext, live, path), job = min(rs, key=lambda x: x[0][0])
        report["tiers"][tag] = dict(total=total, saved=base_total - total,
                                    pct=round(100 * (base_total - total) / base_total, 2),
                                    run=rtag, live_private_and_helpers=live, program=path)
        roots = [f for f in ext if f in FN0 and (f not in PRIVATE or f in live)] + [h for h in ext if h not in FN0 and h in live]
        with open(f"{OUT}/best-{tag}.txt", "w") as fh:
            fh.write("\n".join(f";; {f}\n{show(ext[f])}" for f in roots))
        print(f"{tag:20s} total={total} saved={base_total - total} ({100 * (base_total - total) / base_total:.2f}%) via {rtag} live={live}", flush=True)
    json.dump(report, open(f"{OUT}/report.json", "w"), indent=1)

main()
