"""בונה רשתות לתיקייה זמנית, ואז מאמת כל מחיר מועדון/מבצע שהאפליקציה תציג מול הקובץ הרשמי של הסניף (הורדה מחדש, פענוח עצמאי)."""
import sys, pathlib, datetime, json, re, collections, xml.etree.ElementTree as ET
sys.path.insert(0, "/Users/nehoray/Desktop/רשימת קניות/scripts")
import update_catalog as uc
SP = pathlib.Path(sys.argv[1]); keys = sys.argv[2].split(","); n = int(sys.argv[3])
uc.CACHE = SP / "cache"; uc.OUT = SP / "out"; uc.HIST_DIR = SP / "hist"
uc.log = lambda *a: None
today = datetime.date.today().isoformat()
online = uc.load(uc.STATE / "online.json.gz")            # קריאה בלבד
rev = uc.norm_index(online)
inv = collections.defaultdict(list)                      # ברקוד באפליקציה -> הקודים במחירון
for k, v in rev.items():
    inv[v].append(k)
z = lambda c: c.lstrip("0")
report = {}

def fetch(src, name):
    """הורדה עם 3 ניסיונות (נפילת רשת רגעית לא עוצרת את כל הבדיקה)."""
    import time
    for t in range(3):
        try: return uc.sources.io.BytesIO(uc.sources.unpack(src.download(name)))
        except Exception as ex:
            if t == 2: raise
            time.sleep(20)
for key, name, color, mk in uc.sources.CHAINS:
    if key not in keys: continue
    state = {}
    src = mk()
    stores = uc.refresh_chain(key, lambda: src, state, today, n or None)
    print(key, "stores:", len(stores), flush=True)
    built = uc.build_chain(key, stores, online, rev, today)
    chain = json.load(open(uc.OUT / "chains" / f"{key}.json"))
    stats = collections.Counter(); bad = []; skipped = []; differ = 0
    for sid in built:
        br = json.load(open(uc.OUT / "branches" / key / f"{sid}.json"))
        # המבצעים שהאפליקציה תציג בסניף (אותו מיזוג כמו באפליקציה)
        club = {}
        for c, i in chain.get("kpr", {}).items(): club[c] = chain["kpl"][i]
        for c, i in br.get("kpr", {}).items():
            if i < 0 or br["kpl"][i] == 0: club.pop(c, None)
            else: club[c] = br["kpl"][i]
        if br.get("kpr"): differ += 1
        reg = {c: chain["pl"][i] for c, i in chain["pr"].items()}
        for c, i in br["pr"].items():
            if i < 0: reg.pop(c, None)
            else: reg[c] = br["pl"][i]
        pos = {c: i for i, c in enumerate(chain["codes"])}
        price = lambda c: br["p"].get(c, chain["price"][pos[c]] if c in pos else None)
        # הקובץ הרשמי – הורדה מחדש ופענוח עצמאי
        pf, prf = state.get(f"{key}/{sid}") or (None, None)
        if not pf or not prf:                            # לסניף אין כרגע קובץ מחירים/מבצעים
            stats["skip"] += 1; skipped.append((sid, "אין קובץ")); continue
        try:
            price_xml, promo_xml = fetch(src, pf), fetch(src, prf)
        except Exception as ex:                          # הורדה נכשלה גם אחרי 3 ניסיונות
            stats["skip"] += 1; skipped.append((sid, f"הורדה נכשלה: {ex}"[:120])); continue
        raw_price = {}
        for _, el in ET.iterparse(price_xml):
            if el.tag.split("}")[-1].lower() == "item":
                f = {x.tag.split("}")[-1].lower(): (x.text or "").strip() for x in el}
                try: raw_price[z(f.get("itemcode", ""))] = float(f.get("itemprice") or 0)
                except ValueError: pass
                el.clear()
        raw_club = collections.defaultdict(list)
        for _, el in ET.iterparse(promo_xml):
            if el.tag.split("}")[-1] != "Promotion": continue
            cid = el.findtext("ClubID") or "0"
            s, e = (el.findtext("PromotionStartDateTime") or "")[:10], (el.findtext("PromotionEndDateTime") or "")[:10]
            for it in el.findall(".//PromotionItem"):
                try: raw_club[z((it.findtext("ItemCode") or "").strip())].append((cid, max(1, int(float(it.findtext("MinQty") or 1))), round(float(it.findtext("DiscountedPrice") or 0), 2), s, e))
                except ValueError: pass
            el.clear()
        for c, pr in club.items():
            stats["club"] += 1
            raws = list(raw_club.get(z(c), []))
            for k in inv.get(c, ()):
                raws += raw_club.get(z(k), [])
            hit = [r for r in raws if uc.club_kind(r[0]) == 1 and r[1] == pr["q"] and abs(r[2] - pr["x"]) < 0.005 and r[3] <= today <= r[4]]
            p = price(c)
            rp = raw_price.get(z(c), next((raw_price[z(k)] for k in inv.get(c, ()) if z(k) in raw_price), None))
            problems = []
            if not hit: problems.append("לא נמצא בקובץ המבצעים הרשמי של הסניף")
            if p is None: problems.append("אין מחיר רגיל בסניף")
            elif rp is not None and abs(rp - p) > 0.005: problems.append(f"מחיר רגיל {p} != בקובץ {rp}")
            if p and pr["x"] / pr["q"] >= p: problems.append("לא זול מהמחיר הרגיל")
            r = reg.get(c)
            if r and not r.get("m") and r["x"] / r["q"] <= pr["x"] / pr["q"]: problems.append("לא זול מהמבצע הרגיל")
            if problems:
                stats["bad"] += 1
                if len(bad) < 10: bad.append((sid, c, pr["t"], problems))
            else:
                stats["ok"] += 1
    report[key] = dict(branches=len(built), branches_with_own_club=differ, checked=stats["club"], ok=stats["ok"], bad=stats["bad"], skipped=stats["skip"], skipped_branches=skipped, examples=bad)
    print(key, json.dumps(report[key], ensure_ascii=False), flush=True)
json.dump(report, open(SP / f"verify-{'-'.join(keys)}.json", "w"), ensure_ascii=False, indent=1)
