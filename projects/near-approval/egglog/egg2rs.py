"""Render IR terms (egglog extraction output) back to Rust, for diffs.

usage: egg2rs.py <best-*.txt>   (";; name" lines followed by one term each)
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from eggcost import parse


def s(x):
    return x.strip('"')


def L(t, cons, nil):
    out = []
    while t[0] == cons:
        out.append(t[1][0]); t = t[1][1]
    return out


def pat(p):
    h, k = p
    if h == "PId": return s(k[0])
    if h == "PMut": return "mut " + s(k[0])
    if h == "PTup": return "(" + ", ".join(pat(x) for x in L(k[0], "PCons", "PNil")) + ")"
    if h == "PTS": return s(k[0]) + "(" + ", ".join(pat(x) for x in L(k[1], "PCons", "PNil")) + ")"
    if h == "PPath": return s(k[0])
    if h == "PWild": return "_"
    if h == "PRef": return "&" + pat(k[0])
    raise ValueError(h)


def e(t, ind):
    h, k = t
    if h in ("V", "P", "L"): return s(k[0])
    if h == "Call": return e(k[0], ind) + "(" + ", ".join(e(a, ind) for a in L(k[1], "ECons", "ENil")) + ")"
    if h == "MC": return e(k[0], ind) + "." + s(k[1]) + "(" + ", ".join(e(a, ind) for a in L(k[2], "ECons", "ENil")) + ")"
    if h == "Fld": return e(k[0], ind) + "." + s(k[1])
    if h == "Bin": return e(k[1], ind) + " " + s(k[0]) + " " + e(k[2], ind)
    if h == "Un": return s(k[0]) + e(k[1], ind)
    if h == "Ref": return "&" + e(k[0], ind)
    if h == "RefMut": return "&mut " + e(k[0], ind)
    if h == "Try": return e(k[0], ind) + "?"
    if h == "Ret": return "return" + ("" if k[0][0] == "NoE" else " " + e(k[0], ind))
    if h == "Brk": return "break"
    if h == "If":
        out = "if " + e(k[0], ind) + " " + e(k[1], ind)
        if k[2][0] != "NoE": out += " else " + e(k[2], ind)
        return out
    if h == "LetC": return "let " + pat(k[0]) + " = " + e(k[1], ind)
    if h == "While": return "while " + e(k[0], ind) + " " + e(k[1], ind)
    if h == "Loop": return "loop " + e(k[0], ind)
    if h == "For": return "for " + pat(k[0]) + " in " + e(k[1], ind) + " " + e(k[2], ind)
    if h == "Rng": return e(k[0], ind) + ".." + e(k[1], ind)
    if h == "Match":
        arms = L(k[1], "ACons", "ANil") if False else []
        a = k[1]
        while a[0] == "ACons":
            arms.append((a[1][0], a[1][1])); a = a[1][2]
        pad = "    " * (ind + 1)
        return "match " + e(k[0], ind) + " {\n" + "".join(f"{pad}{pat(p)} => {e(b, ind + 1)},\n" for p, b in arms) + "    " * ind + "}"
    if h == "Clo": return "|" + ", ".join(pat(p) for p in L(k[0], "PCons", "PNil")) + "| " + e(k[1], ind)
    if h == "St":
        f, items = k[1], []
        rest = None
        while f[0] == "FCons":
            items.append((s(f[1][0]), f[1][1])); f = f[1][2]
        if f[0] == "FRest": rest = f[1][0]
        pad = "    " * (ind + 1)
        body = "".join(f"{pad}{n}: {e(v, ind + 1)},\n" if not (v[0] == "V" and s(v[1][0]) == n) else f"{pad}{n},\n" for n, v in items)
        if rest is not None: body += f"{pad}..{e(rest, ind + 1)}\n"
        return s(k[0]) + " {\n" + body + "    " * ind + "}"
    if h == "Tup": return "(" + ", ".join(e(a, ind) for a in L(k[0], "ECons", "ENil")) + ")"
    if h == "Cast": return e(k[0], ind) + " as " + s(k[1])
    if h == "Asg": return e(k[0], ind) + " = " + e(k[1], ind)
    if h == "OpAsg": return e(k[1], ind) + " " + s(k[0]) + " " + e(k[2], ind)
    if h == "Blk":
        st = L(k[0], "SCons", "SNil")
        pad = "    " * (ind + 1)
        return "{\n" + "".join(pad + stmt(x, ind + 1) + "\n" for x in st) + "    " * ind + "}"
    if h == "NoE": return "()"
    raise ValueError(h)


def stmt(x, ind):
    h, k = x
    if h == "SLet": return "let " + pat(k[0]) + " = " + e(k[1], ind) + ";"
    if h == "SSemi": return e(k[0], ind) + ";"
    if h == "SExp": return e(k[0], ind)
    raise ValueError(h)


if __name__ == "__main__":
    lines = open(sys.argv[1]).read().splitlines()
    for i in range(0, len(lines), 2):
        name = lines[i][3:]
        print(f"fn {name}(..) {e(parse(lines[i + 1])[0], 0)}\n")
