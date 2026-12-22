#!/usr/bin/env python3
"""בונה מאגר מחירים קטן וקבוע לבדיקות (tests/fixtures) מתוך app/data.
מריצים רק כשמשנים את המבנה של קבצי המחירים. אחרי הרצה: node tests/run.mjs --update"""
import json, os
ROOT = os.path.dirname(os.path.abspath(__file__))
SRC, OUT = os.path.join(ROOT, "../app/data"), os.path.join(ROOT, "fixtures")
BRANCHES = {"ramilevy": ["11", "722"], "shufersal": ["218"], "victory": ["59"], "yochananof": ["37"], "carrefour": ["126"]}
WORDS = ["חלב", "לחם", "קוטג", "ביצים", "עגבני", "מלפפון", "בצל", "תפוח אדמה", "תפוחי אדמה", "בננה", "גזר", "חזה עוף", "טונה", "אורז", "פסטה",
         "שמן", "סוכר", "קמח", "קפה", "במבה", "גבינה צהובה", "יוגורט", "נייר טואלט", "סבון", "חומוס", "פלפל", "לימון"]
PER_WORD = 14
load = lambda p: json.load(open(os.path.join(SRC, p), encoding="utf-8"))
def dump(p, o):
    p = os.path.join(OUT, p); os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

base, pop = load("base.json"), load("pop.json")
code = lambda b: b.get("b") or str(b["id"])
chains = {k: load(f"chains/{k}.json") for k in BRANCHES}
keep = set()
for w in WORDS:
    # גם הפופולריים וגם כאלה שהשם שלהם מתחיל במילה
    hits = [b for b in base["products"] if w in b["n"]]
    hits.sort(key=lambda b: (not b["n"].startswith(w), -pop.get(code(b), 0)))
    keep |= {code(b) for b in hits[:PER_WORD]}
    keep |= {code(b) for b in hits if len(code(b)) <= 4}   # ירקות, פירות ועוף טריים (קוד קצר)
    for c in chains.values():
        nm = [k for k, v in c["names"].items() if w in v[0]]
        nm.sort(key=lambda k: (not c["names"][k][0].startswith(w), -pop.get(k, 0)))
        keep |= set(nm[:PER_WORD])

def promos(d, pl, pr):
    if pl not in d: return
    old, new, idx, out = d[pl], [], {}, {}
    for c, i in d[pr].items():
        if c not in keep: continue
        if i >= 0 and i not in idx: idx[i] = len(new); new.append(old[i])
        out[c] = idx[i] if i >= 0 else i
    d[pl], d[pr] = new, out
def only(d, *ks):
    for k in ks:
        if k in d: d[k] = {c: v for c, v in d[k].items() if c in keep}

base["products"] = [b for b in base["products"] if code(b) in keep]
base["gone"] = dict([x for x in base["gone"].items() if x[1] in keep][:50])
dump("base.json", base); dump("pop.json", {k: v for k, v in pop.items() if k in keep})
for key, ids in BRANCHES.items():
    c = chains[key]; codes = c["codes"]
    pos = [i for i, x in enumerate(codes) if x in keep]; at = {i: n for n, i in enumerate(pos)}
    c["codes"], c["price"] = [codes[i] for i in pos], [c["price"][i] for i in pos]
    only(c, "u", "names", "im"); promos(c, "pl", "pr"); promos(c, "kpl", "kpr")
    dump(f"chains/{key}.json", c)
    for i in ids:
        b = load(f"branches/{key}/{i}.json")
        b["miss"] = [at[x] for x in b["miss"] if x in at]
        only(b, "p", "ch"); promos(b, "pl", "pr"); promos(b, "kpl", "kpr")
        dump(f"branches/{key}/{i}.json", b)
s = load("stores.json")
s["chains"] = [c for c in s["chains"] if c["key"] in BRANCHES]
s["stores"] = {k: [r for r in s["stores"][k] if r[0] in ids] for k, ids in BRANCHES.items()}
dump("stores.json", s)
print(len(keep), "מוצרים")
