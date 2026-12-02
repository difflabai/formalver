import os, re, sys, importlib.util
spec = importlib.util.spec_from_file_location("ec", os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../tools/scripts/erasure-check.py"))
ec = importlib.util.module_from_spec(spec); spec.loader.exec_module(ec)
src = open(sys.argv[1]).read()
t = ec.tokenize(src)
# find fn items and their bodies
res = []
i = 0
while i < len(t):
    if t[i] == 'fn' and i+1 < len(t):
        name = t[i+1]
        j = i
        while t[j] != '{' and t[j] != ';': j += 1
        if t[j] == ';': i = j; continue
        k = ec.match_close(t, j)
        res.append((name, k - j + 1, j - i))
        i = k
    i += 1
tot = 0
for n, b, sig in res:
    print(f"{n:32s} body={b:4d} sig={sig:3d}")
