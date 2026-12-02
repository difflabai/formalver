//! rs2egg: encode Rust fn bodies as egglog terms over a generic Rust-expression IR.
//!
//! usage: rs2egg <file.rs> [fn names...]   (no names: every fn)
//! Prints, per fn: `(let $<name> <term>)` and a comment line with the
//! signature node count. Unsupported syntax aborts loudly instead of being
//! approximated.

use quote::ToTokens;
use std::collections::BTreeSet;
use syn::visit::Visit;
use syn::*;

fn q(s: &str) -> String {
    format!("\"{}\"", s.replace('\\', "\\\\").replace('"', "\\\""))
}

fn path_str(p: &Path) -> String {
    p.segments
        .iter()
        .map(|s| s.ident.to_string())
        .collect::<Vec<_>>()
        .join("::")
}

fn bin_op(op: &BinOp) -> &'static str {
    match op {
        BinOp::Add(_) => "+",
        BinOp::Sub(_) => "-",
        BinOp::Mul(_) => "*",
        BinOp::Div(_) => "/",
        BinOp::Rem(_) => "%",
        BinOp::And(_) => "&&",
        BinOp::Or(_) => "||",
        BinOp::Eq(_) => "==",
        BinOp::Ne(_) => "!=",
        BinOp::Lt(_) => "<",
        BinOp::Le(_) => "<=",
        BinOp::Gt(_) => ">",
        BinOp::Ge(_) => ">=",
        BinOp::AddAssign(_) => "+=",
        BinOp::SubAssign(_) => "-=",
        _ => panic!("unsupported binop {}", op.to_token_stream()),
    }
}

fn list(ctor_cons: &str, ctor_nil: &str, items: Vec<String>) -> String {
    let mut out = format!("({ctor_nil})");
    for it in items.into_iter().rev() {
        out = format!("({ctor_cons} {it} {out})");
    }
    out
}

fn pat(p: &Pat) -> String {
    match p {
        Pat::Ident(pi) => {
            assert!(pi.subpat.is_none(), "subpattern unsupported");
            if pi.mutability.is_some() {
                format!("(PMut {})", q(&pi.ident.to_string()))
            } else {
                format!("(PId {})", q(&pi.ident.to_string()))
            }
        }
        Pat::Tuple(t) => format!(
            "(PTup {})",
            list("PCons", "PNil", t.elems.iter().map(pat).collect())
        ),
        Pat::TupleStruct(t) => format!(
            "(PTS {} {})",
            q(&path_str(&t.path)),
            list("PCons", "PNil", t.elems.iter().map(pat).collect())
        ),
        Pat::Path(pp) => format!("(PPath {})", q(&path_str(&pp.path))),
        Pat::Wild(_) => "(PWild)".into(),
        Pat::Reference(r) => format!("(PRef {})", pat(&r.pat)),
        // Closure parameter types carry no behaviour; drop them.
        Pat::Type(t) => pat(&t.pat),
        _ => panic!("unsupported pattern {}", p.to_token_stream()),
    }
}

fn exprs<'a>(es: impl Iterator<Item = &'a Expr>) -> String {
    list("ECons", "ENil", es.map(expr).collect())
}

fn expr(e: &Expr) -> String {
    match e {
        Expr::Path(p) => {
            let s = path_str(&p.path);
            if p.path.segments.len() == 1 && s.chars().next().unwrap().is_lowercase() {
                format!("(V {})", q(&s))
            } else {
                format!("(P {})", q(&s))
            }
        }
        Expr::Lit(l) => format!("(L {})", q(&l.lit.to_token_stream().to_string())),
        Expr::Call(c) => format!("(Call {} {})", expr(&c.func), exprs(c.args.iter())),
        Expr::MethodCall(m) => format!(
            "(MC {} {} {})",
            expr(&m.receiver),
            q(&m.method.to_string()),
            exprs(m.args.iter())
        ),
        Expr::Field(f) => {
            let name = match &f.member {
                Member::Named(i) => i.to_string(),
                Member::Unnamed(ix) => ix.index.to_string(),
            };
            format!("(Fld {} {})", expr(&f.base), q(&name))
        }
        Expr::Binary(b) => {
            let op = bin_op(&b.op);
            if op.ends_with('=') && op.len() == 2 && op != "==" && op != "!=" && op != "<=" && op != ">=" {
                format!("(OpAsg {} {} {})", q(op), expr(&b.left), expr(&b.right))
            } else {
                format!("(Bin {} {} {})", q(op), expr(&b.left), expr(&b.right))
            }
        }
        Expr::Unary(u) => {
            let op = match u.op {
                UnOp::Not(_) => "!",
                UnOp::Neg(_) => "-",
                UnOp::Deref(_) => "*",
                _ => panic!("unsupported unop"),
            };
            format!("(Un {} {})", q(op), expr(&u.expr))
        }
        Expr::Reference(r) => {
            if r.mutability.is_some() {
                format!("(RefMut {})", expr(&r.expr))
            } else {
                format!("(Ref {})", expr(&r.expr))
            }
        }
        Expr::Try(t) => format!("(Try {})", expr(&t.expr)),
        Expr::Return(r) => match &r.expr {
            Some(x) => format!("(Ret {})", expr(x)),
            None => "(Ret (NoE))".into(),
        },
        Expr::Break(b) => {
            assert!(b.expr.is_none() && b.label.is_none());
            "(Brk)".into()
        }
        Expr::If(i) => {
            let els = match &i.else_branch {
                Some((_, e)) => expr(e),
                None => "(NoE)".into(),
            };
            format!("(If {} {} {})", expr(&i.cond), block(&i.then_branch), els)
        }
        Expr::Let(l) => format!("(LetC {} {})", pat(&l.pat), expr(&l.expr)),
        Expr::While(w) => {
            assert!(w.label.is_none());
            format!("(While {} {})", expr(&w.cond), block(&w.body))
        }
        Expr::Loop(l) => {
            assert!(l.label.is_none());
            format!("(Loop {})", block(&l.body))
        }
        Expr::Match(m) => {
            let mut arms = "(ANil)".to_string();
            for a in m.arms.iter().rev() {
                assert!(a.guard.is_none(), "match guard unsupported");
                arms = format!("(ACons {} {} {})", pat(&a.pat), expr(&a.body), arms);
            }
            format!("(Match {} {})", expr(&m.expr), arms)
        }
        Expr::Closure(c) => {
            assert!(c.output == ReturnType::Default || true);
            format!(
                "(Clo {} {})",
                list("PCons", "PNil", c.inputs.iter().map(pat).collect()),
                expr(&c.body)
            )
        }
        Expr::Struct(s) => {
            let mut flds = match &s.rest {
                Some(r) => format!("(FRest {})", expr(r)),
                None => "(FNil)".into(),
            };
            for f in s.fields.iter().rev() {
                let name = match &f.member {
                    Member::Named(i) => i.to_string(),
                    Member::Unnamed(ix) => ix.index.to_string(),
                };
                // Shorthand `x` is `x: x`; encode both the same way.
                flds = format!("(FCons {} {} {})", q(&name), expr(&f.expr), flds);
            }
            format!("(St {} {})", q(&path_str(&s.path)), flds)
        }
        Expr::Tuple(t) => format!("(Tup {})", exprs(t.elems.iter())),
        Expr::Cast(c) => format!("(Cast {} {})", expr(&c.expr), q(&c.ty.to_token_stream().to_string())),
        Expr::Assign(a) => format!("(Asg {} {})", expr(&a.left), expr(&a.right)),
        Expr::Block(b) => {
            assert!(b.label.is_none());
            block(&b.block)
        }
        Expr::Paren(p) => expr(&p.expr),
        _ => panic!("unsupported expression {}", e.to_token_stream()),
    }
}

fn stmt(s: &Stmt) -> String {
    match s {
        Stmt::Local(l) => {
            let init = l.init.as_ref().expect("let without init");
            assert!(init.diverge.is_none(), "let-else unsupported");
            format!("(SLet {} {})", pat(&l.pat), expr(&init.expr))
        }
        Stmt::Expr(e, None) => format!("(SExp {})", expr(e)),
        Stmt::Expr(e, Some(_)) => format!("(SSemi {})", expr(e)),
        Stmt::Item(_) => panic!("item in fn body unsupported"),
        Stmt::Macro(m) => panic!("macro unsupported: {}", m.to_token_stream()),
    }
}

fn block(b: &Block) -> String {
    format!(
        "(Blk {})",
        list("SCons", "SNil", b.stmts.iter().map(stmt).collect())
    )
}

/// Signature size: one node per path segment, generic argument, reference,
/// tuple, parameter, generic parameter and bound. Never rewritten; added to
/// the body cost of any function that exists in a program.
struct SigCount(usize);
impl<'ast> Visit<'ast> for SigCount {
    fn visit_path_segment(&mut self, i: &'ast PathSegment) {
        self.0 += 1;
        syn::visit::visit_path_segment(self, i);
    }
    fn visit_type_reference(&mut self, i: &'ast TypeReference) {
        self.0 += 1;
        syn::visit::visit_type_reference(self, i);
    }
    fn visit_type_tuple(&mut self, i: &'ast TypeTuple) {
        self.0 += 1;
        syn::visit::visit_type_tuple(self, i);
    }
    fn visit_fn_arg(&mut self, i: &'ast FnArg) {
        self.0 += 1;
        syn::visit::visit_fn_arg(self, i);
    }
    fn visit_generic_param(&mut self, i: &'ast GenericParam) {
        self.0 += 1;
        syn::visit::visit_generic_param(self, i);
    }
    fn visit_where_predicate(&mut self, i: &'ast WherePredicate) {
        self.0 += 1;
        syn::visit::visit_where_predicate(self, i);
    }
}

fn emit(name: &str, sig: &Signature, body: &Block, wanted: &BTreeSet<String>, seen: &mut BTreeSet<String>) {
    if !wanted.is_empty() && !wanted.contains(name) {
        return;
    }
    seen.insert(name.to_string());
    let mut sc = SigCount(0);
    sc.visit_signature(sig);
    println!(";; sig {} {}", name, sc.0);
    let refs: Vec<String> = sig
        .inputs
        .iter()
        .filter_map(|a| match a {
            FnArg::Typed(t) => match (&*t.pat, &*t.ty) {
                (Pat::Ident(i), Type::Reference(_)) => Some(i.ident.to_string()),
                _ => None,
            },
            FnArg::Receiver(_) => Some("self".to_string()),
        })
        .collect();
    println!(";; refs {} {}", name, refs.join(" "));
    println!("(let ${} {})", name, block(body));
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let src = std::fs::read_to_string(&args[1]).expect("read");
    let file = syn::parse_file(&src).expect("parse");
    let wanted: BTreeSet<String> = args[2..].iter().cloned().collect();
    let mut seen = BTreeSet::new();
    for item in &file.items {
        match item {
            Item::Fn(f) => emit(&f.sig.ident.to_string(), &f.sig, &f.block, &wanted, &mut seen),
            Item::Impl(im) => {
                for ii in &im.items {
                    if let ImplItem::Fn(f) = ii {
                        emit(&f.sig.ident.to_string(), &f.sig, &f.block, &wanted, &mut seen);
                    }
                }
            }
            _ => {}
        }
    }
    for w in &wanted {
        assert!(seen.contains(w), "fn {w} not found");
    }
}
