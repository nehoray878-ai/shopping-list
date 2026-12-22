#!/usr/bin/env python3
"""בודק ממחשב או שרת מסוים אילו רשתות אפשר להוריד: רשימת קבצים + מחירון אחד מכל רשת. לא משנה ולא מעלה כלום.
להרצה על שרת חדש לפני שמעבירים אליו את עדכון המחירים:  python3 scripts/check_access.py"""
import concurrent.futures as cf, pathlib, sys, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import sources, update_catalog as uc

def check(c):
    t = time.time()
    try:
        src = c[3](); files = src.files()
        if not files:
            return c, False, "אין קבצים", t
        names = [f[0] for f in files.values() if f and f[0]]
        usable = [n for n in names if not n.lower().endswith(".locked")]
        locked = len(names) - len(usable)
        if not usable:
            return c, False, f"כל {locked} הקבצים נעולים", t
        n = len(uc.parse_prices(sources.unpack(src.download(usable[0]))))
        return c, n > 0, f"{len(files)} סניפים" + (f" ({locked} נעולים)" if locked else "") + f", מחירון לדוגמה: {n} מוצרים", t
    except Exception as e:
        return c, False, str(e)[:110], t

bad = 0
ex = cf.ThreadPoolExecutor(len(sources.CHAINS))
futs = {ex.submit(check, c): c for c in sources.CHAINS}
try:
    for f in cf.as_completed(futs, timeout=75):
        c, ok, msg, t = f.result(); futs.pop(f); bad += not ok
        print(f"{'✓' if ok else '✗'} {c[1]}: {msg} ({time.time() - t:.0f}ש')", flush=True)
except cf.TimeoutError:
    pass
for c in futs.values():
    bad += 1; print(f"✗ {c[1]}: לא ענתה תוך 75 שניות")
print(f"\n{len(sources.CHAINS) - bad} מתוך {len(sources.CHAINS)} רשתות זמינות מכאן", flush=True)
import os; os._exit(1 if bad else 0)
