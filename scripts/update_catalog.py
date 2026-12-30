#!/usr/bin/env python3
"""בונה את נתוני האפליקציה לכל הרשתות והסניפים.

הרצה:  python3 scripts/update_catalog.py [--only ramilevy,victory] [--max-stores N]

1. מרמי לוי אונליין: שם, מחלקה ותמונה לכל מוצר (base.json, משותף לכל הרשתות, לפי ברקוד).
2. מאתרי המחירים של כל רשת (חוק שקיפות המחירים): מחירים ומבצעים לכל סניף.
   מורידים רק סניפים שפרסמו קובץ חדש מאז הפעם הקודמת.
3. כותבים לתיקייה app/data:
   stores.json                – כל הרשתות והסניפים (למסך הבחירה)
   base.json                  – שמות, תמונות ומחלקות
   chains/<רשת>.json          – המחיר הנפוץ בכל הרשת לכל מוצר, ושמות של מוצרים שאין להם תמונה
   branches/<רשת>/<סניף>.json – רק מה ששונה בסניף מהמחיר הנפוץ (כך כל הסניפים יחד קטנים)
   catalog.json               – הקטלוג הישן (רמי לוי עפולה), לטלפונים שעוד לא התעדכנו
"""
import argparse
import collections
import concurrent.futures as cf
import datetime
import gzip
import html
import json
import math
import os
import pathlib
import re
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import sources  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "data"
STATE = pathlib.Path.home() / ".shopping-list-updater"
CACHE = STATE / "cache"

ONLINE_STORE = "331"      # חנות רמי לוי אונליין (לשמות ולתמונות)
API = "https://www.rami-levy.co.il/api/catalog"
LEGACY_CHAIN, LEGACY_STORE = "ramilevy", "11"   # עפולה – לקובץ catalog.json הישן
PAGE = 100
MAX_PROMO_ITEMS = 100     # מבצעים כלליים על מאות מוצרים לא מוצגים
SKIP_WORDS = ("קופון", "הטבת", "הטבה", "מצטרפים", "שובר", "מתנה")
PROMO_TYPES = {"1", "3", "10"}  # סוגי מבצע עם מחיר ברור: "X ב-Y" או "ב-Y" (בלי קופונים ואחוזים)
CHANGE_DAYS = 14          # כמה ימים מסמנים מוצר שהמחיר שלו עלה או ירד
COMMON = 0.5              # מוצר שנמכר בחצי מהסניפים לפחות נכנס לקובץ הרשת
WORKERS = 4               # הורדות במקביל לכל רשת
WORKERS_BY_CHAIN = {"shufersal": 8}   # השרת של שופרסל איטי (כ-10 שניות לקובץ), אז מורידים יותר במקביל
KEEP_DAYS = 14            # סניף שאין לו קובץ חדש נשאר באתר עם המחירים הקודמים, עד כמה ימים
MIN_ITEMS = 300           # מחירון קטן מזה = כנראה פגום או סניף לא פעיל
HIST_DIR = pathlib.Path(os.environ.get("HIST_DIR") or STATE / "history")   # היסטוריית מחירים (לבדיקות אפשר תיקייה אחרת)
HIST_DAYS = 365           # כמה זמן שומרים היסטוריית מחירים
HIST_MIN = 0.2            # מוצר שנמכר בפחות מחמישית מהסניפים – בלי היסטוריה (מחיר "נפוץ" של מעט סניפים קופץ סתם)

log_lock = threading.Lock()


def clean_text(t):
    """שאריות קוד בשמות ובכתובות של סניפים ("משה פלימן 4&#x0D;") -> טקסט נקי"""
    t = html.unescape(str(t or ""))
    return " ".join(t.split())


def log(*a):
    with log_lock:
        print(*a, flush=True)


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def load(path, default=None):
    try:
        if path.suffix == ".gz":
            return json.loads(gzip.decompress(path.read_bytes()))
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


# ---------- 0. המחשב נרדם באמצע ----------
# אחרי שינה הכניסה לאתרי הרשתות והקישורים לקבצים כבר פגו, והעדכון היה ממשיך איתם שעות ונכשל.
# לכן: אם המחשב ישן באמצע ההורדות – שומרים מה שירד, יוצאים בקוד RESTART, ו-update_and_publish.sh מתחיל מחדש עם קישורים טריים
RESTART = 75
SLEPT_MAX = 300           # כמה שניות שינה (במצטבר) עד שמתחילים מחדש


def slept_since(wall0, mono0):
    """כמה שניות המחשב ישן מאז. השעון הרגיל ממשיך בשינה, והשעון המונוטוני עוצר"""
    return (time.time() - wall0) - (time.monotonic() - mono0)


def wait_awake(need=60, step=5):
    """מחכים שהמחשב יהיה ער דקה ברצף (בלילה הוא מתעורר לשתי שניות בכל רבע שעה, וזה לא מספיק להורדה)"""
    awake, w, m = 0, time.time(), time.monotonic()
    while awake < need:
        time.sleep(step)
        awake = awake + step if slept_since(w, m) < step else 0
        w, m = time.time(), time.monotonic()


def watch_sleep(state, state_path, stop, step=5):
    """רץ ברקע בזמן ההורדות"""
    w, m = time.time(), time.monotonic()
    while not stop.wait(step):
        slept = slept_since(w, m)
        if slept < SLEPT_MAX:
            continue
        log(f"המחשב ישן {slept / 60:.0f} דקות באמצע העדכון – מתחילים מחדש עם קישורים טריים (מה שכבר ירד נשמר)")
        for _ in range(5):
            try:
                dump(state_path, dict(state))
                break
            except RuntimeError:           # ההורדות עוד כותבות לאותו מילון
                time.sleep(0.2)
        os._exit(RESTART)


# ---------- 1. רמי לוי אונליין: שמות, מחלקות ותמונות ----------
def fetch_online():
    products, offset, total = {}, 0, None
    while total is None or offset < total:
        body = json.dumps({"aggs": 0, "store": ONLINE_STORE, "size": PAGE, "from": offset}).encode()
        for _ in range(3):
            try:
                req = urllib.request.Request(API, data=body, headers={"Content-Type": "application/json", "User-Agent": sources.UA})
                with urllib.request.urlopen(req, timeout=30) as r:
                    d = json.load(r)
                break
            except Exception as e:
                log("retry", offset, e)
                time.sleep(3)
        else:
            raise RuntimeError("ההורדה מאתר רמי לוי נכשלה")
        total = d.get("total", 0)
        for p in d.get("data", []):
            price = (p.get("price") or {}).get("price")
            if price is None:
                continue
            b = str(p.get("barcode") or p["id"])
            products[b] = {
                "id": p["id"], "b": str(p.get("barcode") or ""), "n": p.get("name", "").strip(), "p": price,
                "d": (p.get("department") or {}).get("name", ""),
                "g": ((p.get("subGroup") or {}).get("name") or (p.get("group") or {}).get("name") or ""),
                "i": (p.get("images") or {}).get("small") or "",
                "k": 1 if (p.get("prop") or {}).get("by_kilo") else 0,
            }
        offset += PAGE
        if offset % 2000 == 0 or offset >= total:
            log(f"רמי לוי אונליין: {min(offset, total)}/{total}")
        time.sleep(0.6)
    return products


# ---------- 2. מחירון ומבצעים של סניף ----------
def fuller(name, other):
    """השם הארוך מבין השניים, רק אם כל המילים השלמות בשם הקצר (כולל המותג) מופיעות גם בארוך."""
    name, other = " ".join(name.split()), " ".join((other or "").split())
    if len(other) < len(name) + 4 or "מבצע" in other:
        return name
    words = re.findall(r"[א-תa-z]+", name.lower())
    if len(name) >= 18 or name[-1:].isdigit():
        words = words[:-1]                     # המילה האחרונה כנראה נחתכה
    words = [w for w in words if len(w) >= 2]
    return other if words and all(w in other.lower() for w in words) else name


def mark_own(name, maker):
    """מוצר מותג פרטי שהרשת רשומה כיצרן שלו, אבל שמה לא בשם המוצר – מוסיפים אותו, כדי שיופיע בחיפוש."""
    maker = " ".join(maker.split())
    for brand in OWN_BRAND.values():
        if (maker == brand or maker.startswith(brand + " ")) and brand.split()[0] not in name:
            return f"{name} {brand}"
    return name


def parse_prices(xml):
    out = {}
    for _, el in ET.iterparse(sources.io.BytesIO(xml)):
        tag = el.tag.split("}")[-1]
        if tag.lower() == "item":
            f = {c.tag.split("}")[-1].lower(): (c.text or "").strip() for c in el}
            code = f.get("itemcode", "")
            try:
                price = float(f.get("itemprice") or 0)
            except ValueError:
                price = 0
            if code and price > 0:
                try:
                    unit = float(f.get("unitofmeasureprice") or 0)
                except ValueError:
                    unit = 0
                name = fuller(f.get("itemname", ""), f.get("manufactureitemdescription") or f.get("manufacturedescription") or "")
                name = mark_own(name, f.get("manufacturename") or f.get("manufacturername") or "")
                out[code] = [name, round(price, 2), round(unit, 2), f.get("unitofmeasure", ""),
                             1 if f.get("bisweighted", "0") == "1" else 0]
            el.clear()
    return out


def club_kind(club):
    """0 = מבצע לכל הלקוחות, 1 = מבצע מועדון / כרטיס האשראי של הרשת, None = לא לציבור (מועדון עובדים)."""
    club = " ".join((club or "0").split())
    if any(w in club for w in ("עובד", "פלטינום", "זהב", "V.I.P", "VIP")):
        return None                            # מועדון עובדים, או דרגה מיוחדת שרוב חברי המועדון לא מקבלים
    if "כלל הלקוחות" in club or re.fullmatch(r"0\s*=?\s*(אין)?", club):
        return 0
    if "מועדון" in club or "אשראי" in club or "אפליקציה" in club:
        return 1
    m = re.match(r"\W*(\d+)", club)
    return 0 if not m or int(m.group(1)) == 0 else 1


def parse_promos(xml):
    """כל המבצעים האפשריים, עם תאריכים. מסננים לפי היום רק בזמן הבנייה.
    מבצע מועדון (רק לבעלי הכרטיס של הרשת) מסומן "c": 1 – מוצג רק למי שסימן שיש לו את הכרטיס."""
    out = {}
    for _, el in ET.iterparse(sources.io.BytesIO(xml)):
        if el.tag.split("}")[-1] != "Promotion":
            continue
        club = club_kind(el.findtext("ClubID"))
        items = el.findall(".//PromotionItem")
        desc = (el.findtext("PromotionDescription") or "").strip()
        if club is None or not 0 < len(items) <= MAX_PROMO_ITEMS or any(w in desc for w in SKIP_WORDS):
            el.clear()
            continue
        start = (el.findtext("PromotionStartDateTime") or "")[:10]
        end = (el.findtext("PromotionEndDateTime") or "")[:10]
        m = re.search(r"(?:מעל|מע)\s?(\d+)", desc)          # "מעל 75" = בקנייה מעל 75 ש"ח
        min_buy = int(m.group(1)) if m else 0
        try:
            min_buy = max(min_buy, int(float(el.findtext(".//MinPurchaseAmount") or 0)))
        except ValueError:
            pass
        m = re.search(r"מו\s?(\d+)", desc)                  # "מו3" = עד 3 יחידות
        limit = int(m.group(1)) if m else 0
        for it in items:
            try:
                if (it.findtext("RewardType") or "").strip() not in PROMO_TYPES:
                    continue
                code = (it.findtext("ItemCode") or "").strip()
                q = max(1, int(float(it.findtext("MinQty") or 1)))
                x = float(it.findtext("DiscountedPrice") or 0)
            except ValueError:
                continue
            if x <= 0 or not code:
                continue
            cand = {"t": desc, "q": q, "x": round(x, 2), "s": start, "e": end}
            if club:
                cand["c"] = 1
            if min_buy:
                cand["m"] = min_buy
            if limit:
                cand["l"] = limit
            out.setdefault(code, []).append(cand)
        el.clear()
    return out


def best_promo(cands, price, today, club=False):
    """המבצע הכי משתלם. club=True: רק מבצעי מועדון; אחרת רק מבצעים לכל הלקוחות."""
    def ok(pr):
        if bool(pr.get("c")) != club:
            return False
        if not pr["s"] <= today <= pr["e"]:
            return False
        unit = pr["x"] / pr["q"]
        if unit >= price - 0.005:
            return False                       # לא באמת זול יותר
        if unit < price * 0.35 and not (pr.get("m") or pr.get("l")):
            return False                       # הנחה חריגה בלי תנאי: כנראה שיוך שגוי במחירון
        return True
    good = [c for c in cands or () if ok(c)]
    if not good:
        return None
    c = min(good, key=lambda c: (1 if c.get("m") else 0, c["x"] / c["q"]))   # עדיף מבצע בלי תנאי
    out = {k: v for k, v in c.items() if k not in ("s", "e")}
    out["e"] = c["e"][8:10] + "/" + c["e"][5:7]
    return out


def stamp_of(name):
    m = re.search(r"-(\d{8})-?(\d{4})", name or "")
    return f"{m.group(1)[6:8]}/{m.group(1)[4:6]} {m.group(2)[:2]}:{m.group(2)[2:]}" if m else ""


def refresh_store(src, chain, store, files, state, today):
    """מוריד את הסניף אם יש קובץ חדש. מחזיר True אם השתנה."""
    key = f"{chain}/{store}"
    path = CACHE / chain / f"{store}.json.gz"
    if state.get(key) == list(files) and path.exists():
        return False
    old = load(path, {})
    items = parse_prices(sources.unpack(src.download(files[0])))
    if len(items) < MIN_ITEMS:
        raise RuntimeError(f"מחירון חלקי ({len(items)} מוצרים)")
    if files[1]:
        promos = parse_promos(sources.unpack(src.download(files[1])))
    else:   # הרשת עוד לא פרסמה קובץ מבצעים לסניף: נשארים המבצעים הקודמים שעוד בתוקף, עד שיגיע קובץ חדש
        promos = {c: ok for c, v in (old.get("promos") or {}).items() if (ok := [pr for pr in v if pr["e"] >= today])}
    # שינויי מחיר מהמחירון הקודם של אותו סניף
    limit = (datetime.date.fromisoformat(today) - datetime.timedelta(days=CHANGE_DAYS)).isoformat()
    changes = {c: v for c, v in (old.get("changes") or {}).items() if v[1] > limit and c in items}
    for c, it in (old.get("items") or {}).items():
        if c in items and abs(items[c][1] - it[1]) >= 0.01:
            changes[c] = [it[1], today]
    for c in list(changes):
        if abs(changes[c][0] - items[c][1]) < 0.01:
            del changes[c]                     # חזר למחיר הקודם
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")         # כתיבה בשלמותה: עצירה באמצע לא משאירה קובץ פגום
    tmp.write_bytes(gzip.compress(json.dumps(
        {"at": stamp_of(files[0]), "items": items, "promos": promos, "changes": changes},
        ensure_ascii=False, separators=(",", ":")).encode(), 6))
    tmp.replace(path)
    state[key] = list(files)
    return True


def prev_stores(index, key):
    """הסניפים של הרשת מהעדכון הקודם (stores.json)"""
    return [{"id": s[0], "name": s[1], "city": s[2], "address": s[3]} for s in (index.get("stores") or {}).get(key) or []]


def refresh_chain(key, make, state, today, max_stores=None, prev=None):
    src = make()
    files = src.files()
    # סניף בלי קובץ כרגע (הרשת עוד לא פרסמה) לא נמחק: משתמשים במה שירד בפעם הקודמת
    def recent(sid):
        path = CACHE / key / f"{sid}.json.gz"
        return path.exists() and time.time() - path.stat().st_mtime < KEEP_DAYS * 86400
    # רשימת הסניפים חסרה או ריקה אצל הספק אבל יש קובצי מחירים: משתמשים ברשימה מהפעם הקודמת.
    # בכל עדכון מנסים קודם את הרשימה של הספק, כך שכשהיא חוזרת – חוזרים אליה לבד
    prev_list = False
    try:
        listed = src.stores()
        err = None if listed else RuntimeError("רשימת הסניפים ריקה")
    except Exception as e:
        listed, err = [], e
    if err:
        if not (files and prev):
            raise err
        listed, prev_list = prev, True
        log(f"{key}: אין רשימת סניפים אצל הספק ({err}) – משתמשים ברשימה הקודמת ({len(prev)} סניפים)")
    stores = [s for s in listed if s["id"] in files or recent(s["id"])]
    if max_stores:
        stores = stores[:max_stores]
    done = failed = locked = 0

    def one(s):
        if s["id"] not in files:
            return False
        # קובץ שהוצפן אצל הספק (".locked", נראה כמו כופרה באתר המחירים): לא מורידים, נשארים המחירים הקודמים
        if any(f and f.lower().endswith(".locked") for f in files[s["id"]]):
            return "locked"
        for attempt in range(2):
            try:
                return refresh_store(src, key, s["id"], files[s["id"]], state, today)
            except Exception as e:
                if attempt:
                    log(f"  {key} סניף {s['id']} ({s['name']}): נכשל – {e}")
                    return None
                time.sleep(5)

    with cf.ThreadPoolExecutor(WORKERS_BY_CHAIN.get(key, WORKERS)) as ex:
        for i, r in enumerate(ex.map(one, stores), 1):
            done += r is True
            failed += r is None
            locked += r == "locked"
            if i % 25 == 0:
                log(f"  {key}: {i}/{len(stores)}")
    old = sum(s["id"] not in files for s in stores)
    RUN[key] = {"n": len(stores), "ok": done, "fail": failed, "old": old, **({"locked": locked} if locked else {}), **({"prevList": 1} if prev_list else {})}
    log(f"{key}: {len(stores)} סניפים, {done} עודכנו, {failed} נכשלו" + (f", {old} בלי קובץ חדש (נשארים המחירים הקודמים)" if old else "")
        + (f", {locked} קבצים נעולים אצל הרשת (נשארים המחירים הקודמים)" if locked else ""))
    return stores


# ---------- 3. בנייה ----------
def update_history(key, branches, today, chain_promos):
    """היסטוריית מחירים לכל רשת: המחיר הנפוץ (ברוב הסניפים) בכל יום שהוא השתנה, ומחיר ליחידה במבצע הנפוץ אם היה.
    נקודה: [תאריך, מחיר] או [תאריך, מחיר, מחיר ליחידה במבצע].
    נשמרת במחשב (HIST_DIR) ומתפרסמת ב-data/history/<רשת>/<שתי הספרות האחרונות של הברקוד>.json,
    כך שהטלפון מוריד רק קובץ קטן אחד כשפותחים כרטיס מוצר."""
    path = HIST_DIR / f"{key}.json.gz"
    h = load(path)
    seed = h is None
    if seed:
        # פעם ראשונה: מתחילים משינויי המחיר של השבועיים האחרונים שכבר שמורים לכל סניף
        h = {"since": (datetime.date.fromisoformat(today) - datetime.timedelta(days=CHANGE_DAYS)).isoformat(), "h": {}}
    n = len(branches)
    prices, olds = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
    for at, items, promos, ch in branches.values():
        for c, it in items.items():
            prices[c][it[1]] += 1
        if seed:
            for c, (old, d) in ch.items():
                olds[c][(old, d)] += 1
    hist = h["h"]
    for c, cnt in prices.items():
        k = sum(cnt.values())
        if k < max(2, n * HIST_MIN):
            continue
        p = cnt.most_common(1)[0][0]
        pr = chain_promos.get(c)
        deal = round(pr["x"] / pr["q"], 2) if pr and not pr.get("m") and pr.get("q") else None
        pt = [today, p] + ([deal] if deal is not None and deal < p - 0.005 else [])
        pts = hist.setdefault(c, [])
        if seed and olds[c]:
            (old, d), m = olds[c].most_common(1)[0]
            if m >= k * 0.5 and abs(old - p) >= 0.01:
                before = (datetime.date.fromisoformat(d) - datetime.timedelta(days=1)).isoformat()
                pts += [[before, old], [d, p] + pt[2:]]   # המחיר ביום שלפני השינוי, והמחיר מיום השינוי
                continue
        same = lambda a, b: len(a) == len(b) and all(abs(x - y) < 0.01 for x, y in zip(a[1:], b[1:]))
        last = pts[-1] if pts else None
        if last and last[0] == today:            # כמה עדכונים ביום: נשאר מחיר אחד ליום
            pts[-1] = pt
            if len(pts) >= 2 and same(pts[-2], pt):
                pts.pop()
        elif not last or not same(last, pt):
            pts.append(pt)
    cut = (datetime.date.fromisoformat(today) - datetime.timedelta(days=HIST_DAYS)).isoformat()
    for c, pts in hist.items():
        while len(pts) >= 2 and pts[1][0] <= cut:
            pts.pop(0)                           # שומרים את המחיר האחרון שלפני החלון, כדי שהגרף יתחיל ממשהו
    if h["since"] < cut:
        h["since"] = cut
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps(h, separators=(",", ":")).encode(), 6))
    # לאתר: רק מוצרים שהמחיר שלהם השתנה (יותר מנקודה אחת), בחלוקה לפי שתי הספרות האחרונות
    shards = collections.defaultdict(dict)
    for c, pts in hist.items():
        if len(pts) >= 2:
            shards[c[-2:]][c] = pts
    out = OUT / "history" / key
    for f in out.glob("*.json") if out.exists() else []:
        if f.stem not in shards:
            f.unlink()
    for sk, part in shards.items():
        dump(out / f"{sk}.json", {"since": h["since"], "h": part})
    log(f"{key}: היסטוריית מחירים – {sum(len(v) for v in shards.values())} מוצרים שהמחיר שלהם השתנה מאז {h['since']}")


def long_names(keys):
    """ברקוד -> השם הארוך ביותר בין כל הרשתות. כמה רשתות חותכות שמות אחרי 20 תווים."""
    best = {}
    for key in keys:
        # השמות זהים בדרך כלל בכל סניפי הרשת, ולכן מספיקים הסניפים הגדולים
        files = sorted((CACHE / key).glob("*.json.gz"), key=lambda f: -f.stat().st_size)[:8]
        for f in files:
            for c, it in (load(f, {}).get("items") or {}).items():
                name = " ".join(it[0].split())
                if full_barcode(c) and len(name) > len(best.get(c, "")):
                    best[c] = name
    return best


def full_barcode(c):
    """ברקוד אמיתי, זהה בכל הרשתות (לא קוד פנימי, שקיל או ירקות)."""
    return len(c) >= 11 and c.isdigit() and not c.startswith("729000000") and not (len(c) == 13 and c[0] == "2")


def complete_name(name, c, longer, site=None):
    """שם קטוע (עד 20 תווים) מוחלף בשם מלא: קודם מהאתר של שופרסל לפי ברקוד, ואחרת מקובץ של רשת אחרת."""
    if len(name) > 20:
        return name
    hit = (site or {}).get(c)
    if hit and full_barcode(c) and len(hit) > len(name):
        return hit
    return fuller(name, (longer or {}).get(c, ""))


OWN_BRAND = {"ramilevy": "רמי לוי", "shufersal": "שופרסל", "victory": "ויקטורי",
             "yochananof": "יוחננוף", "osherad": "אושר עד", "carrefour": "קרפור",
             "mahsaneiashuk": "מחסני השוק", "freshmarket": "פרשמרקט", "tivtaam": "טיב טעם", "keshet": "קשת טעמים",
             "hazihinam": "חצי חינם", "superpharm": "סופר-פארם"}


def restore_brand(name, chain):
    """שם המותג הפרטי נמצא בסוף ולכן נחתך ("שמן קנולה 1 ליטר רמי") – משלימים אותו, כדי שיופיע בחיפוש."""
    brand = OWN_BRAND.get(chain, "")
    if not brand or brand in name or len(name) < 17:
        return name
    for i in range(len(brand) - 1, 2, -1):
        part = brand[:i].rstrip()
        if name.endswith((" " + part, "-" + part)):
            return name[:-len(part)] + brand
    return name


def norm_index(online):
    """קוד במחירון -> ברקוד באתר. פירות וירקות מופיעים באתר בקוד קצר (100) ובמחירון כ-7290000000100."""
    rev = {}
    for b in online:
        if b.isdigit() and len(b) < 13:
            rev["729" + b.zfill(10)] = b
            rev[b.zfill(13)] = b
    return rev


SHUF_IMG = "https://res.cloudinary.com/shufersal/image/upload/f_auto,q_auto/v1551800922/prod/product_images/products_medium/"  # 180px – חד בטלפון
SHUF_RE = re.compile(r"/v1551800922/prod/product_images/products_small/(\w+?)_S_P_(\w+)_1\.png$")


def shufersal_images():
    """תמונות מוצרים מאתר שופרסל אונליין (כל הקטלוג, פעם בשבוע) -> {ברקוד: [קידומת, מק"ט]}.
    לרוב המוצרים בלי תמונה ברמי לוי יש תמונה שם."""
    path = STATE / "shufersal_images.json"
    names_path = STATE / "shufersal_names.json"      # ברקוד -> שם מלא (מאותה סריקה)
    cached = load(path)
    if cached and names_path.exists() and (STATE / "shufersal_own.json").exists() and time.time() - path.stat().st_mtime < 7 * 86400:
        return cached
    out, names, own, page, pages = {}, {}, [], 0, 1
    try:
        while page < pages:
            url = f"https://www.shufersal.co.il/online/he/search/results?q=&limit=100&page={page}"
            for attempt in range(3):
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": sources.BROWSER_UA, "Accept": "application/json"})
                    with urllib.request.urlopen(req, timeout=30) as r:
                        d = json.load(r)
                    break
                except Exception:
                    time.sleep(3)
            else:
                raise RuntimeError(f"עמוד {page} נכשל")
            pages = d["pagination"]["numberOfPages"]
            for x in d["results"]:
                code, name = str(x.get("sku") or ""), " ".join((x.get("name") or "").split())
                if code.isdigit() and name:
                    brand = " ".join((x.get("brandName") or "").split())
                    if 1 < len(brand) <= 20 and not any(w in name for w in brand.split()):
                        name = f"{name} {brand}"
                    names["729000" + code if len(code) == 7 else code] = name
                    if "שופרסל" in brand:
                        own.append("729000" + code if len(code) == 7 else code)
                for im in x.get("images") or []:
                    m = SHUF_RE.search(im.get("url") or "")
                    if m:
                        sku = m.group(2)
                        code = "729000" + sku if sku.isdigit() and len(sku) == 7 else sku
                        out[code] = [m.group(1), sku]
                        break
            page += 1
            time.sleep(0.4)
        log(f"תמונות שופרסל: {len(out)}")
        dump(path, out)
        dump(names_path, names)
        dump(STATE / "shufersal_own.json", own)            # מוצרי המותג הפרטי של שופרסל
        return out
    except Exception as e:
        log("תמונות שופרסל לא זמינות, משתמשים במה שנשמר:", e)
        return cached or {}


def city_names():
    """סמל יישוב של הלמ"ס -> שם היישוב (רוב הרשתות כותבות רק את הסמל)."""
    path = STATE / "cities.json"
    cities = load(path)
    if cities:
        return cities
    try:
        url = "https://data.gov.il/api/3/action/datastore_search?resource_id=5c78e9fa-c2e2-4771-93ff-7f400a12f7ba&limit=5000"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": sources.UA}), timeout=60) as r:
            recs = json.load(r)["result"]["records"]
        cities = {str(int(r["סמל_ישוב"])): re.sub(r"\s+", " ", r["שם_ישוב"]).strip().replace("(", "").replace(")", "")
                  for r in recs if str(r.get("סמל_ישוב", "")).strip().isdigit()}
        dump(path, cities)
        return cities
    except Exception as e:
        log("רשימת היישובים לא זמינה:", e)
        return {}


GEO_UA = "SmartSal-price-updater/1.0"   # שם כללי (מדיניות OpenStreetMap מבקשת לזהות את התוכנה)
GEO_BUDGET = 150                          # כמה סניפים חדשים לחפש בכל עדכון (שנייה לכל אחד)


def geocode(q, town=False):
    """town=True: רק יישוב (עיר/מושב/קיבוץ) – בלי רחוב באותו שם בעיר אחרת"""
    args = {"q": q, "format": "json", "limit": 1, "countrycodes": "il", "accept-language": "he"}
    if town:
        args["featureType"] = "settlement"
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(args)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": GEO_UA}), timeout=20) as r:
            res = json.load(r)
    finally:
        time.sleep(1.1)                   # לכל היותר בקשה אחת בשנייה
    return [round(float(res[0]["lat"]), 4), round(float(res[0]["lon"]), 4)] if res else None


def km_between(a, b):
    lat = math.radians((a[0] + b[0]) / 2)
    return 111.2 * math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(lat))


def store_places(keep):
    """מיקום (קו רוחב/אורך) לכל סניף, לפי הכתובת ואם לא נמצאה – לפי העיר. נשמר במחשב (geo.json);
    שואלים רק על סניף חדש או שהכתובת שלו השתנתה. לאפליקציה: "הסניפים הקרובים אליי"."""
    path = STATE / "geo.json"
    geo = load(path, {})
    asked = 0
    for key, rows in keep.items():
        for r in rows:
            k, addr = f"{key}/{r[0]}", "|".join(r[1:4])
            if k in geo and geo[k].get("a") == addr:
                continue
            if asked >= GEO_BUDGET:
                continue
            city = r[2]
            ll, lvl = None, ""
            try:
                for q, l in ((f"{r[3]}, {city}" if r[3] and city else "", "addr"), (city, "city"), (r[1], "name")):
                    if not q or "אינטרנט" in q:
                        continue
                    asked += 1
                    ll = geocode(q, town=l != "addr")
                    if ll:
                        lvl = l
                        break
            except Exception as e:
                log(f"מיקום {k}: {e}")
                continue                      # ננסה שוב בעדכון הבא
            geo[k] = {"a": addr, "ll": ll, "lvl": lvl}
    # כתובת שנמצאה רחוק מהעיר שלה (רחוב באותו שם בעיר אחרת) – מעדיפים את מיקום העיר
    for key, rows in keep.items():
        for r in rows:
            g = geo.get(f"{key}/{r[0]}")
            if not g or g.get("lvl") != "addr" or g.get("chk") or not r[2]:
                continue
            tk = "_town/" + r[2]
            if tk not in geo:
                if asked >= GEO_BUDGET:
                    continue
                try:
                    asked += 1
                    geo[tk] = {"ll": geocode(r[2], town=True)}
                except Exception as e:
                    log(f"מיקום {r[2]}: {e}")
                    continue
            town = geo[tk].get("ll")
            if town and km_between(town, g["ll"]) > 8:
                log(f"מיקום {key}/{r[0]}: הכתובת רחוקה מ{r[2]} – לפי העיר")
                g["ll"], g["lvl"] = town, "city"
            g["chk"] = 1
    if asked:
        dump(path, geo)
        log(f"מיקום סניפים: {asked} חיפושים, {sum(1 for k, v in geo.items() if v.get('ll') and not k.startswith('_'))} סניפים עם מיקום")
    for key, rows in keep.items():
        for r in rows:
            g = geo.get(f"{key}/{r[0]}")
            del r[4:]
            if g and g.get("ll"):
                r += g["ll"]


# בכמה רשתות ובכמה מהסניפים שלהן נמכר כל מוצר – כך יודעים מה המוצרים המוכרים של החברות המובילות.
# כל רשת שווה אותו משקל (לשופרסל יש פי כמה סניפים מלאחרות)
POP = collections.Counter()
RUN = {}                           # סיכום העדכון לכל רשת -> data/status.json (מעקב באפליקציית הניהול)
EXTRA_IMAGES = {}                  # ברקוד -> כתובת תמונה מלאה (ויקטורי / Open Food Facts), מ-image_sources.py
MISSING_IMAGES = set()             # ברקודים שעדיין אין להם תמונה – image_sources.py מחפש להם
OWN_MISSING = set()                # מתוכם: מוצרי הבית של הרשתות – נבדקים קודם (אין להם מקור תמונות אחר)
OWN_WORDS = {"ramilevy": ("רמי לוי", "רמילוי"), "shufersal": ("שופרסל",), "victory": ("ויקטורי",), "yochananof": ("יוחננוף",),
             "osherad": ("אושר עד", "קירקלנד", "kirkland"), "carrefour": ("קרפור", "carrefour"),
             "mahsaneiashuk": ("מחסני השוק",), "freshmarket": ("פרשמרקט",), "tivtaam": ("טיב טעם",), "keshet": ("קשת טעמים",),
             "hazihinam": ("חצי חינם",), "superpharm": ("סופר-פארם", "סופר פארם", "לייף", "life")}
POP_CHAINS = [0]


def build_chain(key, stores, online, rev, today, images=None, longer=None, site=None, own=()):
    """קובץ רשת + קובץ לכל סניף. מחזיר את הסניפים שנבנו."""
    def code_of(c):
        if key != "ramilevy" and c.startswith("729000000"):   # קוד פנימי מרופד של הרשת (ראו למטה) – גם אם זה הברקוד של מוצר ברמי לוי
            return c
        if c in online:
            return c
        if c[:1] == "0" and c.lstrip("0") in online:
            return c.lstrip("0")
        # קודים קצרים של רשת אחרת הם קודים פנימיים שלה – גם כשהם מרופדים באפסים (7290000000107 = קוד 107 של הרשת,
        # שברמי לוי הוא מוצר אחר: פלפל ירוק בשופרסל ≠ קישוא ברמי לוי)
        if key == "ramilevy" or (len(c) >= 8 and not c.startswith("729000000")):
            return rev.get(c, c)
        return c

    branches = {}
    for s in stores:
        d = load(CACHE / key / f"{s['id']}.json.gz")
        if not d:
            continue
        items = {}
        for c, it in d["items"].items():
            items[code_of(c)] = it
        promos = {}
        for c, cands in d["promos"].items():
            promos.setdefault(code_of(c), []).extend(cands)
        changes = {code_of(c): v for c, v in d.get("changes", {}).items()}
        branches[s["id"]] = (d["at"], items, promos, changes)
    if not branches:
        return []

    n = len(branches)
    count, prices, names, units = collections.Counter(), collections.defaultdict(collections.Counter), {}, {}
    for at, items, promos, ch in branches.values():
        for c, (name, p, u, uu, k) in items.items():
            count[c] += 1
            prices[c][p] += 1
            # קוד קצר (עד 4 ספרות) הוא קוד פנימי של הרשת: ברשת שאינה רמי לוי אותו מספר הוא מוצר אחר – שומרים את השם של הרשת
            short_other = key != "ramilevy" and c.isdigit() and (len(c) <= 4 or c.startswith("729000000"))   # גם מרופד באפסים
            if (c not in online or short_other) and c not in names and name:
                full = restore_brand(complete_name(name, c, longer, site), key)
                if key == "shufersal" and c in own and "שופרסל" not in full:
                    full += " שופרסל"
                names[c] = [full.replace("רמילוי", "רמי לוי"), k]
            if u > 0 and uu and c not in units:
                units[c] = (round(u / p, 5), uu)
    for c, k in count.items():
        POP[c] += k / n
    POP_CHAINS[0] += 1
    common = sorted(c for c, k in count.items() if k >= n * COMMON)
    mode = {c: prices[c].most_common(1)[0][0] for c in common}

    # מבצע נפוץ ברשת (כמו מחיר נפוץ)
    branch_promos = {}
    for sid, (at, items, promos, ch) in branches.items():
        bp = {}
        for c, cands in promos.items():
            # ברמי לוי מוצר שבמבצע בסניף אבל חסר במחירון מוצג במחיר האתר – והמבצע נשאר
            price = items[c][1] if c in items else online[c]["p"] if key == "ramilevy" and c in online else None
            if price:
                pr = best_promo(cands, price, today)
                if pr:
                    bp[c] = pr
        branch_promos[sid] = bp
    pcount = collections.Counter()
    for bp in branch_promos.values():
        for c, pr in bp.items():
            pcount[(c, json.dumps(pr, sort_keys=True, ensure_ascii=False))] += 1
    chain_promos = {}
    for (c, prj), k in pcount.most_common():
        if k >= n * COMMON and c not in chain_promos:
            chain_promos[c] = json.loads(prj)
    # מבצעי מועדון / כרטיס אשראי של הרשת – לכל סניף לפי הקובץ שלו, ורק אם זול יותר מהמבצע הרגיל באותו סניף.
    # כמו במבצעים הרגילים: המבצע הנפוץ נשמר בקובץ הרשת, וסניף שונה שומר רק את ההבדלים
    branch_club, ccount = {}, collections.Counter()
    for sid, (at, items, promos, ch) in branches.items():
        bc = branch_club[sid] = {}
        for c, cands in promos.items():
            if not any(x.get("c") for x in cands):
                continue
            # רק מוצר שיש לו מחיר במחירון של הסניף (לא מחיר מהאתר): אחרת אי אפשר לאמת כמה חוסכים, ואולי הוא לא נמכר שם
            price = items[c][1] if c in items else None
            pr = best_promo(cands, price, today, club=True) if price else None
            reg = branch_promos[sid].get(c)
            if pr and (not reg or reg.get("m") or pr["x"] / pr["q"] < reg["x"] / reg["q"] - 0.005):
                bc[c] = pr
                ccount[(c, json.dumps(pr, sort_keys=True, ensure_ascii=False))] += 1
    club_promos = {}
    for (c, prj), k in ccount.most_common():
        if k >= n * COMMON and c not in club_promos:
            club_promos[c] = json.loads(prj)

    try:
        update_history(key, branches, today, chain_promos)
    except Exception as e:                       # היסטוריה היא תוספת: תקלה בה לא עוצרת את המחירים
        log(f"{key}: היסטוריית מחירים נכשלה – {e}")
        traceback.print_exc()

    def table(promos):
        """כל מבצע נשמר פעם אחת ברשימה, והמוצרים מצביעים עליו (מבצע אחד חל לרוב על הרבה מוצרים)"""
        pl, idx, out = [], {}, {}
        for c, pr in promos.items():
            if pr == 0:
                out[c] = -1                    # במבצע ברשת, אבל לא בסניף הזה
                continue
            k = json.dumps(pr, sort_keys=True, ensure_ascii=False)
            if k not in idx:
                idx[k] = len(pl)
                pl.append(pr)
            out[c] = idx[k]
        return pl, out

    unit_names = sorted({uu for _, uu in units.values()})
    uidx = {u: i for i, u in enumerate(unit_names)}
    cpl, cpr = table(chain_promos)
    kpl, kpr = table(club_promos)
    # תמונה ממאגר שופרסל למוצרים שאין להם תמונה ברמי לוי. קוד קצר הוא קוד פנימי – רק בשופרסל עצמה
    im = {}
    # בשופרסל עצמה – תמונה של שופרסל לכל מוצר שיש לו (גם אם יש תמונה ברמי לוי); ברשתות אחרות רק למוצרים בלי תמונה
    for c in (count if key == "shufersal" else names):
        hit = (images or {}).get(c)
        if hit and ((len(c) >= 8 and not c.startswith("729000000")) or key == "shufersal"):
            im[c] = hit[0] if hit[1] == c or "729000" + hit[1] == c else f"{hit[0]}:{hit[1]}"
    # עדיין בלי תמונה: מויקטורי אונליין או מ-Open Food Facts (כתובת מלאה), רק לפי ברקוד אמיתי – לא קוד פנימי
    for c in names:
        if c not in im and len(c) >= 8 and c.isdigit() and not c.startswith("729000000"):   # קוד פנימי מרופד – לא ברקוד
            if c in EXTRA_IMAGES:
                im[c] = EXTRA_IMAGES[c]
            else:
                MISSING_IMAGES.add(c)
                if any(w in names[c][0].lower() for w in OWN_WORDS.get(key, ())):
                    OWN_MISSING.add(c)
    dump(OUT / "chains" / f"{key}.json", {
        "key": key, "branches": n, "at": datetime.datetime.now().strftime("%d/%m %H:%M"),
        "codes": common, "price": [mode[c] for c in common],
        "units": unit_names, "u": {c: [r, uidx[uu]] for c, (r, uu) in units.items()},
        "names": names, "pl": cpl, "pr": cpr,
        **({"kpl": kpl, "kpr": kpr} if kpr else {}),
        "imgBase": SHUF_IMG, "im": im, "imOwn": key == "shufersal",
    })

    pos = {c: i for i, c in enumerate(common)}
    built = []
    for sid, (at, items, promos, ch) in branches.items():
        diff = {c: it[1] for c, it in items.items() if c not in mode or abs(mode[c] - it[1]) >= 0.005}
        miss = [pos[c] for c in common if c not in items]
        bp = branch_promos[sid]
        prd = {c: pr for c, pr in bp.items() if chain_promos.get(c) != pr}
        prd.update({c: 0 for c in chain_promos if c not in bp and (c in items or key == "ramilevy" and c in online)})
        pl, pr = table(prd)
        out = {"at": at, "p": diff, "miss": miss, "pl": pl, "pr": pr}
        bc = branch_club[sid]
        kd = {c: k for c, k in bc.items() if club_promos.get(c) != k}
        kd.update({c: 0 for c in club_promos if c not in bc})      # מבצע מועדון ברשת, אבל לא בסניף הזה
        if kd:
            out["kpl"], out["kpr"] = table(kd)
        if ch:
            out["ch"] = ch
        dump(OUT / "branches" / key / f"{sid}.json", out)
        built.append(sid)
    log(f"{key}: קובץ רשת עם {len(common)} מוצרים נפוצים, {len(names)} מוצרים בלי דף באתר ({len(im)} עם תמונה משופרסל), {len(chain_promos)} מבצעים נפוצים, {len(club_promos)} מבצעי מועדון")
    return built


def legacy_catalog(online, rev, today):
    """catalog.json במבנה הישן (רמי לוי עפולה) – לטלפונים עם גרסה ישנה של האפליקציה."""
    d = load(CACHE / LEGACY_CHAIN / f"{LEGACY_STORE}.json.gz")
    if not d:
        return
    items = {}
    for c, it in d["items"].items():
        items[c if c in online else rev.get(c, c)] = (c, it)
    products, matched = [], set()
    for b, p in online.items():
        p = dict(p)
        hit = items.get(p["b"]) or items.get(b)
        if hit:
            matched.add(hit[0])
            orig, (name, price, u, uu, k) = hit
            p["p"] = price
            if u > 0 and uu:
                p["u"], p["uu"] = u, uu
            pr = best_promo(d["promos"].get(orig), price, today)
        else:
            p["o"] = 1
            pr = best_promo(d["promos"].get(p["b"]), p["p"], today)
        if pr:
            p["pr"] = pr
        ch = d.get("changes", {}).get(hit[0]) if hit else None
        if ch:
            p["pp"], p["pc"] = ch
        products.append(p)
    known = {p["b"] for p in products} | matched
    for c, (name, price, u, uu, k) in d["items"].items():
        if c in known or not name:
            continue
        p = {"id": "s" + c, "b": c, "n": name, "p": price, "d": "", "i": "", "k": k}
        pr = best_promo(d["promos"].get(c), price, today)
        if pr:
            p["pr"] = pr
        products.append(p)
    dump(OUT / "catalog.json", {
        "store": ONLINE_STORE, "branch": {"name": "עפולה", "id": "011", "at": d["at"]},
        "updated": datetime.datetime.now().strftime("%d/%m %H:%M"), "imgBase": "https://img.rami-levy.co.il",
        "products": sorted(products, key=lambda x: (x["i"] == "", x["n"])),
    })


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="רשתות מופרדות בפסיק")
    ap.add_argument("--max-stores", type=int, default=0, help="לבדיקות: כמה סניפים לכל רשת")
    ap.add_argument("--skip-download", action="store_true", help="רק לבנות מחדש מהקבצים השמורים")
    args = ap.parse_args()
    only = set(filter(None, args.only.split(",")))
    if os.environ.get("UPDATE_RESTARTED"):
        wait_awake()
    today = datetime.date.today().isoformat()
    t0 = time.time()
    state_path = STATE / "state.json"
    state = load(state_path, {})
    downloaded = threading.Event()
    if not args.skip_download and not os.environ.get("UPDATE_NO_RESTART"):
        threading.Thread(target=watch_sleep, args=(state, state_path, downloaded), daemon=True).start()

    online_path = STATE / "online.json.gz"
    online = None
    if not args.skip_download:
        try:
            online = fetch_online()
            online_path.parent.mkdir(parents=True, exist_ok=True)
            online_path.write_bytes(gzip.compress(json.dumps(online, ensure_ascii=False).encode()))
        except Exception as e:
            log("רמי לוי אונליין לא זמין, משתמשים בשמות מהפעם הקודמת:", e)
    online = online or load(online_path)
    if not online:
        raise SystemExit("אין שמות ותמונות של מוצרים (רמי לוי אונליין)")

    old_index = load(OUT / "stores.json", {}) or {}
    chains = [c for c in sources.CHAINS if not only or c[0] in only]
    found = {}
    if not args.skip_download:
        def run(c):
            try:
                return c[0], refresh_chain(c[0], c[3], state, today, args.max_stores, prev_stores(old_index, c[0]))
            except Exception as e:
                log(f"{c[0]}: האתר לא זמין – {e}")
                RUN[c[0]] = {"down": 1}
                traceback.print_exc()
                return c[0], None
        with cf.ThreadPoolExecutor(len(chains)) as ex:
            for key, stores in ex.map(run, chains):
                if stores is not None:
                    found[key] = stores
        downloaded.set()                   # מכאן אין הורדות מהרשתות, ושינה כבר לא מפריעה
        dump(state_path, state)

    rev = norm_index(online)
    cities = city_names()
    images = shufersal_images()
    EXTRA_IMAGES.update(load(STATE / "extra_images.json", {}) or {})
    # תמונות של רמי לוי לפי ברקוד – נשמרות גם אחרי שמוצר יורד מהאתר שלהם (אחרת מוצר שחוזר כ"מוצר מהמחירון" מאבד את התמונה)
    rl_path = STATE / "rl_images.json"
    rl = load(rl_path, {}) or {}
    for p in online.values():
        if p.get("b") and p.get("i", "").startswith("/"):
            rl[p["b"]] = "https://img.rami-levy.co.il" + p["i"]
    dump(rl_path, rl)
    for c, u in rl.items():
        EXTRA_IMAGES.setdefault(c, u)
    log(f"תמונות נוספות (ויקטורי / Open Food Facts): {len(EXTRA_IMAGES)}")
    longer = long_names([c[0] for c in sources.CHAINS])
    site = load(STATE / "shufersal_names.json", {})
    own = set(load(STATE / "shufersal_own.json", []))
    keep = {k: v for k, v in (old_index.get("stores") or {}).items()}
    for key, name, color, _ in chains:
        stores = found.get(key)
        if stores is None:   # הרשת לא זמינה כרגע: משאירים את הסניפים והקבצים של הפעם הקודמת
            prev = keep.get(key)
            if prev is None:
                continue
            stores = [{"id": s[0], "name": s[1], "city": s[2], "address": s[3]} for s in prev]
        built = set(build_chain(key, stores, online, rev, today, images, longer, site, own))
        if not built:
            log(f"{key}: אין נתונים – משאירים את הקבצים של הפעם הקודמת")
            continue
        rows = []
        for s in stores:
            if s["id"] not in built:
                continue
            city = cities.get(s["city"], "" if s["city"].isdigit() else s["city"])
            rows.append([s["id"], clean_text(s["name"]), city, clean_text(s.get("address", ""))])
        keep[key] = sorted(rows, key=lambda r: (r[2] or r[1], r[1]))
        # קבצי סניפים שנסגרו
        for f in (OUT / "branches" / key).glob("*.json"):
            if f.stem not in built:
                f.unlink()

    try:
        store_places(keep)
    except Exception as e:
        log("מיקום סניפים נכשל:", e)
    # מזהה של מוצר בבסיס = המזהה באתר של רמי לוי. מוצר שיורד מהאתר ליום-יומיים מקבל בינתיים מזהה אחר ("s"+ברקוד),
    # ומוצר ברשימה של משתמש שנשמר עם המזהה הישן "מאבד" את המחיר. לכן זוכרים כל מזהה שראינו ואת הברקוד שלו,
    # ושולחים לאפליקציה את אלה שחסרים היום (gone) – כדי שתמצא את המוצר לפי הברקוד
    ids_path = STATE / "ids.json"
    ids = load(ids_path, {}) or {}
    for p in online.values():
        if p.get("b"):
            ids[str(p["id"])] = p["b"]
    dump(ids_path, ids)
    now_ids = {str(p["id"]) for p in online.values()}
    dump(OUT / "base.json", {
        "imgBase": "https://img.rami-levy.co.il",
        "gone": {i: b for i, b in ids.items() if i not in now_ids},
        "products": sorted(({k: p[k] for k in ("id", "b", "n", "p", "d", "g", "i", "k") if k in p} for p in online.values()),
                           key=lambda x: (x["i"] == "", x["n"])),
    })
    # פופולריות 0–100: הממוצע על פני הרשתות של אחוז הסניפים שמוכרים את המוצר (מוצר בכל הסניפים של כל הרשתות = 100)
    # הברקודים שעדיין בלי תמונה, הנפוצים קודם – לחיפוש הלילי ב-Open Food Facts
    # מוצרי הבית קודם, ואחריהם הנפוצים
    dump(STATE / "missing_images.json", sorted(MISSING_IMAGES, key=lambda c: (c not in OWN_MISSING, -POP[c])))
    log(f"מוצרים בלי תמונה: {len(MISSING_IMAGES)}, מהם מוצרי בית של הרשתות: {len(OWN_MISSING)}")
    if POP_CHAINS[0] >= 4:
        pop = {c: round(v * 100 / POP_CHAINS[0]) for c, v in POP.items()}
        dump(OUT / "pop.json", {c: v for c, v in pop.items() if v >= 17})
    dump(OUT / "stores.json", {
        "updated": datetime.datetime.now().strftime("%d/%m %H:%M"),
        "chains": [{"key": k, "name": n, "color": c, **({"pharm": 1} if k in sources.PHARM else {})}
                   for k, n, c, _ in sources.CHAINS if k in keep],
        "stores": keep,
    })
    legacy_catalog(online, rev, today)
    write_status(keep, t0, args)
    total = sum(f.stat().st_size for f in OUT.rglob("*.json"))
    log(f"סיום: {sum(len(v) for v in keep.values())} סניפים, {total / 1e6:.1f}MB, {time.time() - t0:.0f} שניות")


def write_status(keep, t0, args):
    """data/status.json: מתי העדכון האחרון הסתיים, כמה סניפים עודכנו ונכשלו בכל רשת, ו-30 העדכונים האחרונים"""
    if args.skip_download or args.only or args.max_stores:
        return   # הרצת בדיקה – לא נוגעים בסטטוס
    end = time.time()
    chains = []
    for key, name, _, _ in sources.CHAINS:
        r = RUN.get(key, {"down": 1})
        chains.append({"key": key, "name": name, "branches": len(keep.get(key) or []), **r})
    ok = sum(c.get("ok", 0) for c in chains)
    fail = sum(c.get("fail", 0) for c in chains)
    locked = sum(c.get("locked", 0) for c in chains)
    run = {"start": round(t0), "end": round(end), "ok": ok, "fail": fail, **({"locked": locked} if locked else {}),
           "down": [c["key"] for c in chains if c.get("down")]}
    prev = load(OUT / "status.json", {}) or {}
    runs = [r for r in prev.get("runs", []) if r.get("end") != run["end"]][-29:] + [run]
    dump(OUT / "status.json", {
        **run, "branches": sum(len(v) for v in keep.values()), "images": len(EXTRA_IMAGES),
        "schedule": [7, 10, 13, 16, 20], "chains": chains, "runs": runs,
    })


if __name__ == "__main__":
    main()
