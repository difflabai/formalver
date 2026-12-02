"""Cost of egglog IR terms (must match ir.egg :cost annotations)."""
import re
ZERO = {"NoE", "ENil", "ECons", "SNil", "SCons", "SExp", "SSemi", "PNil", "PCons", "ANil", "ACons", "FNil"}
TOK = re.compile(r'\(|\)|"(?:\\.|[^"\\])*"|[^\s()]+')
def parse(s):
    toks = TOK.findall(s); pos = 0
    def go():
        nonlocal pos
        t = toks[pos]; pos += 1
        if t == "(":
            head = toks[pos]; pos += 1; kids = []
            while toks[pos] != ")": kids.append(go())
            pos += 1
            return (head, kids)
        return t
    out = []
    while pos < len(toks): out.append(go())
    return out
def cost(t):
    if isinstance(t, str): return 0
    h, kids = t
    return (0 if h in ZERO else 1) + sum(cost(k) for k in kids)
