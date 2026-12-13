#!/usr/bin/env python3
"""תמונות למוצרים שאין להם תמונה ברמי לוי או בשופרסל. רץ ארבע פעמים ביום, 45 דקות כל פעם (com.shoppinglist.images),
ממשיך מאיפה שעצר – לא בלילה, כי בלילה המחשב ישן (על סוללה הוא מתעורר לשניות בלבד).

1. ויקטורי אונליין: בכל עמוד מוצר (≈10,500, מתוך sitemap/products.xml) יש ברקוד ("sku") וכתובת תמונה, בנתונים
   המובנים (schema.org). קוראים עמוד אחד בשנייה – robots.txt של האתר מתיר עמודי מוצר (רק /api חסום, ולא נוגעים בו).
   פעם ראשונה: כל העמודים (≈3 שעות). אחר כך: רק עמודים חדשים, ובדיקה מחדש של עמוד אחרי 30 יום.
2. סופר-פארם אונליין: במפת האתר (sitemap, 6 קבצים) יש לכל מוצר תמונה ששמה הוא הברקוד –
   superpharmstorage.blob.core.windows.net/hybris/products/desktop/small/<ברקוד>.jpg. אין צורך לפתוח עמודי מוצר.
   נקרא פעם ב-3 ימים (superpharm_images.json – רשימת הברקודים). עיקר התרומה: טואלטיקה, קוסמטיקה ותינוקות.
3. Open Food Facts (מאגר פתוח): לברקודים שעדיין חסרים (missing_images.json, נכתב בעדכון המחירים), לפי פופולריות.
   בקשה כל 4 שניות (בפועל הם חוסמים אחרי ~18 בדקה; כשמבקשים להאט – מחכים דקה וממשיכים), ותשובה "אין" נבדקת שוב רק אחרי 60 יום.

הפלט: ~/.shopping-list-updater/extra_images.json – {ברקוד: כתובת תמונה}. update_catalog.py משתמש בו.
שימוש: image_sources.py [--hours 4] [--only victory|superpharm|off]
"""
import argparse
import json
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request

STATE = pathlib.Path.home() / ".shopping-list-updater"
VIC_SITEMAP = "https://www.victoryonline.co.il/sitemap/products.xml"
VIC_HOST = "www.victoryonline.co.il"
OFF_API = "https://world.openfoodfacts.org/api/v2/product/{}.json?fields=image_front_url,image_url"
UA = "SmartSal-images/1.0 (Israeli grocery price app)"
BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
PRODUCT_RE = re.compile(r'<script type="application/ld\+json">(\{[^<]*?"@type":"Product"[^<]*\})</script>')
REVISIT_DAYS, OFF_RETRY_DAYS = 30, 60
OFF_GAP = 4.0   # שניות בין בקשות ל-Open Food Facts: בפועל הם חוסמים אחרי ~18 בקשות בדקה
SP_SITEMAP = "https://shop.super-pharm.co.il/sitemap.xml"
SP_IMG = "https://superpharmstorage.blob.core.windows.net/hybris/products/desktop/small/{}.jpg"   # ~270px, ~13KB
SP_REFRESH_DAYS = 3


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def load(name, default):
    try:
        return json.loads((STATE / name).read_text(encoding="utf-8"))
    except Exception:
        return default


def dump(name, obj):
    p = STATE / name
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


def get(url, ua, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Language": "he"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def is_barcode(s):
    # קוד קצר = קוד פנימי של הרשת, לא ברקוד – לא מתאימים לפיו. גם מרופד באפסים (7290000000022 = קוד 22 של הרשת)
    return s.isdigit() and 8 <= len(s) <= 14 and not s.startswith("729000000")


def victory(deadline):
    """עמודי מוצר של ויקטורי -> {url: [ברקוד, תמונה, מתי נבדק]}"""
    pages = load("victory_pages.json", {})
    try:
        xml = get(VIC_SITEMAP, BROWSER_UA, 60)
    except Exception as e:
        log("ויקטורי: אין sitemap –", e)
        return pages
    urls = [u for u in re.findall(r"<loc>([^<]+)</loc>", xml) if urllib.parse.urlparse(u).netloc == VIC_HOST and "/product/" in u]
    now = time.time()
    todo = [u for u in urls if u not in pages] + sorted((u for u in urls if u in pages and now - pages[u][2] > REVISIT_DAYS * 86400), key=lambda u: pages[u][2])
    log(f"ויקטורי: {len(urls)} עמודים, {len(todo)} לבדיקה")
    done = found = fails = 0
    for u in todo:
        if time.time() > deadline:
            log("ויקטורי: נגמר הזמן להלילה – ממשיכים מחר מאותו מקום")
            break
        t0 = time.time()
        try:
            html = get(u, BROWSER_UA)
            code = img = ""
            m = PRODUCT_RE.search(html)
            if m:
                d = json.loads(m.group(1))
                code, img = str(d.get("sku") or ""), d.get("image") or ""
                if isinstance(img, list):
                    img = img[0] if img else ""
            pages[u] = [code, img if img.startswith("https://") else "", now]
            found += bool(is_barcode(code) and pages[u][1])
            fails = 0
        except Exception as e:
            fails += 1
            if fails >= 20:
                log("ויקטורי: 20 שגיאות ברצף – עוצרים להלילה:", e)
                break
        done += 1
        if done % 500 == 0:
            dump("victory_pages.json", pages)
            log(f"ויקטורי: {done}/{len(todo)}, {found} עם ברקוד ותמונה")
        time.sleep(max(0, 1.0 - (time.time() - t0)))   # עמוד אחד בשנייה
    dump("victory_pages.json", pages)
    log(f"ויקטורי: נבדקו {done}, {found} עם ברקוד ותמונה")
    return pages


def superpharm():
    """ברקודים שיש להם תמונה באתר סופר-פארם (ממפת האתר). נקרא מחדש פעם ב-SP_REFRESH_DAYS ימים."""
    saved = load("superpharm_images.json", {})
    if saved.get("codes") and time.time() - saved.get("at", 0) < SP_REFRESH_DAYS * 86400:
        return set(saved["codes"])
    try:
        idx = get(SP_SITEMAP, BROWSER_UA, timeout=60)
        codes = set()
        for m in re.findall(r"<loc>([^<]*sitemap-products[^<]*)</loc>", idx):
            x = get(m.replace("&amp;", "&"), BROWSER_UA, timeout=180)
            for u in re.findall(r"<image:loc>[^<]*/hybris/products/[^<]*/(\d+)\.jpg</image:loc>", x):
                if is_barcode(u):
                    codes.add(u)
            time.sleep(1)
        if codes:
            dump("superpharm_images.json", {"at": time.time(), "codes": sorted(codes)})
        log(f"סופר-פארם: {len(codes)} ברקודים עם תמונה")
        return codes or set(saved.get("codes", []))
    except Exception as e:
        log(f"סופר-פארם: מפת האתר לא זמינה – {e}")
        return set(saved.get("codes", []))


def off(deadline, have):
    """Open Food Facts לברקודים שעדיין חסרים -> {ברקוד: [תמונה או "", מתי נבדק]}"""
    seen = load("off_images.json", {})
    missing = load("missing_images.json", [])
    now = time.time()
    todo = [c for c in missing if c not in have and (c not in seen or (not seen[c][0] and now - seen[c][1] > OFF_RETRY_DAYS * 86400))]
    log(f"Open Food Facts: {len(todo)} ברקודים לבדיקה")
    done = hits = slow = 0
    i = 0
    while i < len(todo) and time.time() < deadline:
        c = todo[i]
        t0 = time.time()
        try:
            d = json.loads(get(OFF_API.format(c), UA))
            p = d.get("product") or {}
            img = p.get("image_front_url") or p.get("image_url") or ""
            seen[c] = [img if img.startswith("https://") else "", now]
            hits += bool(seen[c][0])
        except urllib.error.HTTPError as e:
            if e.code == 404:
                seen[c] = ["", now]
            elif e.code == 429:
                # ביקשו להאט: מחכים כמה שביקשו (בד"כ דקה) ומנסים שוב את אותו ברקוד; 3 פעמים ברצף – עוצרים לסבב הזה
                slow += 1
                if slow >= 3:
                    log("Open Food Facts: ביקשו להאט 3 פעמים ברצף – עוצרים לסבב הזה")
                    break
                try:
                    wait = int(e.headers.get("Retry-After") or 60)
                except ValueError:
                    wait = 60
                time.sleep(min(max(wait, 10), 300))
                continue
        except Exception:
            pass
        slow = 0
        i += 1
        done += 1
        if done % 100 == 0:
            dump("off_images.json", seen)
        time.sleep(max(0, OFF_GAP - (time.time() - t0)))
    dump("off_images.json", seen)
    log(f"Open Food Facts: נבדקו {done}, {hits} תמונות חדשות")
    return seen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=4.5)
    ap.add_argument("--only", choices=["victory", "superpharm", "off"])
    a = ap.parse_args()
    start = time.time()
    end = start + a.hours * 3600
    # ויקטורי: עד כל הזמן פחות 20% (עד חצי שעה) – שמור לסופר-פארם / Open Food Facts
    pages = victory(end - (0 if a.only == "victory" else min(0.5 * 3600, 0.2 * a.hours * 3600))) if a.only in (None, "victory") else load("victory_pages.json", {})
    out = {}
    for code, img, _ in pages.values():
        if is_barcode(code) and img:
            out[code] = img
    # סופר-פארם: רק לברקודים שעדיין חסרים (ויקטורי קודמת)
    if a.only in (None, "superpharm"):
        # חסרים עכשיו + מה שכבר קיבל תמונה מסופר-פארם (אחרת בעדכון הבא הם "לא חסרים" ונשמטים)
        need = set(load("missing_images.json", [])) | {c for c, u in load("extra_images.json", {}).items() if "superpharmstorage" in u}
        sp = superpharm()
        for code in sp & need:
            out.setdefault(code, SP_IMG.format(code))
    else:
        old = load("extra_images.json", {})
        out.update({c: u for c, u in old.items() if "superpharmstorage" in u and c not in out})
    # Open Food Facts כבוי בסבבים הרגילים (12-2026: רק ~3% מהמוצרים הישראליים נמצאים שם, והם חוסמים אחרי ~18 בקשות בדקה).
    # התמונות שכבר נמצאו נשארות. הרצה ידנית: --only off
    seen = off(end, out) if a.only == "off" else load("off_images.json", {})
    for code, (img, _) in seen.items():
        if img and code not in out:
            out[code] = img
    dump("extra_images.json", out)
    log(f"סה\"כ תמונות נוספות: {len(out)} (ויקטורי + סופר-פארם + Open Food Facts), {time.time() - start:.0f} שניות")


if __name__ == "__main__":
    sys.exit(main())
