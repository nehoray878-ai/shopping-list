"""מקורות המחירים של כל רשת (חוק שקיפות המחירים).

לכל רשת: רשימת הסניפים, הקובץ האחרון של "מחירים מלא" ו"מבצעים מלא" לכל סניף, והורדת קובץ.
כל הרשתות מפרסמות באותו פורמט XML, רק האתרים שונים:
- רמי לוי, יוחננוף, אושר עד, פרשמרקט, טיב טעם, דור אלון (AM:PM), קשת טעמים, סטופ מרקט, סאלח דבאח, פוליצר:
  url.publishedprices.co.il (משתמש ציבורי בלי סיסמה)
- שופרסל: prices.shufersal.co.il
- ויקטורי, מחסני השוק: laibcatalog.co.il (ממשק JSON)
- קרפור: prices.carrefour.co.il
- חצי חינם: shop.hazi-hinam.co.il · סופר-פארם: prices.super-pharm.co.il · BE: אתר שופרסל
- גוד פארם, קינג סטור, זול ובגדול, מעיין 2000, סופר ספיר, סיטי מרקט, שוק העיר, שפע ברכת השם, ברקת: <רשת>.binaprojects.com
- נתיב החסד (כולל ברכל): app.netiv-hesed.com
"""
import gzip
import http.cookiejar
import io
import json
import re
import threading
import time
import urllib.parse
import urllib.request
import zipfile

UA = "family-shopping-list/1.0"
BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"


def _opener(ua=UA):
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = [("User-Agent", ua)]
    return op


def _read(op, url, data=None, timeout=90, tries=3):
    for i in range(tries):
        try:
            with op.open(url, data=data, timeout=timeout) as r:
                return r.read()
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(3 * (i + 1))


def unpack(data):
    """gzip / zip / XML גולמי -> bytes של XML."""
    if data[:2] == b"\x1f\x8b":
        return gzip.decompress(data)
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return z.read(z.namelist()[0])
    return data


def xml_text(data):
    """מחזיר את ה-XML כטקסט, לא משנה אם הוא UTF-8 או UTF-16."""
    data = unpack(data)
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    return data.decode("utf-8-sig", "replace")


def _parts(name):
    """PriceFull7290058140886-001-011-20261127-121500.gz -> (סניף, חותמת זמן)"""
    m = re.match(r"(?i)(?:price|promo)full\d+-(\d+)-(\d+)-(\d{8})-?(\d{4,6})", name)
    if not m:
        return None
    return str(int(m.group(2))), m.group(3) + m.group(4)[:4]


def latest_by_store(names):
    """{סניף: (שם קובץ מחירים, שם קובץ מבצעים)} – רק הקבצים החדשים ביותר."""
    out = {}
    for kind in ("pricefull", "promofull"):
        best = {}
        for n in names:
            if not n.lower().startswith(kind):
                continue
            p = _parts(n)
            if p and (p[0] not in best or p[1] > best[p[0]][1]):
                best[p[0]] = (n, p[1])
        for store, (n, _) in best.items():
            out.setdefault(store, [None, None])[0 if kind == "pricefull" else 1] = n
    return {s: tuple(v) for s, v in out.items() if v[0]}


def parse_stores(text):
    """קובץ הסניפים הסטנדרטי -> [{id, name, address, city, sub, type}]"""
    out = []
    for sub in re.findall(r"(?is)<SubChain>(.*?)</SubChain>", text) or [text]:
        m = re.search(r"(?i)<SubChainID>\s*(\d+)", sub)
        sub_id = str(int(m.group(1))) if m else ""
        for st in re.findall(r"(?is)<Store>(.*?)</Store>", sub):
            f = {k.lower(): v.strip() for k, v in re.findall(r"(?s)<(\w+)\s*>([^<]*)</\1\s*>", st)}   # חצי חינם: <StoreName >
            if not f.get("storeid", "").strip().isdigit():
                continue
            out.append({
                "id": str(int(f["storeid"])),
                "name": _unescape(f.get("storename", "")),
                "address": _unescape(f.get("address", "")),
                "city": _unescape(f.get("city", "")),
                "sub": sub_id,
                "type": f.get("storetype", "1"),
            })
    return out


def _unescape(s):
    s = s.replace("&quot;", '"').replace("&amp;", "&").replace("&#39;", "'").replace("&apos;", "'")
    return re.sub(r"\s+", " ", s).strip()


# ---------- url.publishedprices.co.il (רמי לוי, יוחננוף, אושר עד ועוד) ----------
class Cerberus:
    BASE = "https://url.publishedprices.co.il"

    def __init__(self, user):
        self.user = user
        self.lock = threading.Lock()
        self.op = None

    def _login(self):
        op = _opener()
        tok = lambda h: re.search(rb'name="csrftoken" content="([^"]+)"', h).group(1).decode()
        t = tok(_read(op, self.BASE + "/login"))
        _read(op, self.BASE + "/login/user", urllib.parse.urlencode(
            {"r": "", "username": self.user, "password": "", "Submit": "Sign in", "csrftoken": t}).encode())
        self.token = tok(_read(op, self.BASE + "/file"))
        self.op = op

    def _session(self):
        with self.lock:
            if self.op is None:
                self._login()
            return self.op

    def names(self):
        op = self._session()
        raw = _read(op, self.BASE + "/file/json/dir", urllib.parse.urlencode({
            "sEcho": 1, "iColumns": 5, "iDisplayStart": 0, "iDisplayLength": 100000,
            "sSearch": "", "cd": "/", "csrftoken": self.token}).encode())
        return [r["name"] for r in json.loads(raw)["aaData"]]

    def files(self):
        self._names = self.names()
        return latest_by_store(self._names)

    def stores(self):
        names = sorted(n for n in getattr(self, "_names", None) or self.names() if n.lower().startswith("stores"))
        return parse_stores(xml_text(self.download(names[-1])))

    def download(self, name):
        return _read(self._session(), self.BASE + "/file/d/" + urllib.parse.quote(name), timeout=180)


# ---------- שופרסל ----------
class Shufersal:
    BASE = "https://prices.shufersal.co.il/FileObject/UpdateCategory"
    SKIP_SUBCHAINS = {"5", "32"}       # BE (פארם) וסיטונאות

    def __init__(self):
        self.op = _opener(BROWSER_UA)
        self.links = {}

    def _list(self, cat):
        out, page, pages = [], 1, 1
        while page <= pages:
            h = _read(self.op, f"{self.BASE}?catID={cat}&storeId=0&page={page}").decode("utf-8", "replace")
            nums = [int(x) for x in re.findall(r"page=(\d+)", h)]
            pages = max([pages] + nums)
            for link in re.findall(r'href="(https://[^"]+\.(?:gz|xml)[^"]*)"', h):
                link = link.replace("&amp;", "&")
                name = urllib.parse.unquote(link.split("?")[0].rsplit("/", 1)[-1])
                out.append(name)
                self.links[name] = link
            page += 1
        return out

    def files(self):
        return latest_by_store(self._list(2) + self._list(4))

    def stores(self):
        names = sorted(self._list(5))
        return [s for s in parse_stores(xml_text(self.download(names[-1]))) if s["sub"] not in self.SKIP_SUBCHAINS]

    def download(self, name):
        # הקישורים חתומים לזמן קצר: אם פג תוקפם, מושכים את רשימת הקבצים של הסניף מחדש
        try:
            return _read(self.op, self.links[name], timeout=180, tries=2)
        except Exception:
            p = _parts(name)
            cat = 2 if name.lower().startswith("price") else 4
            h = _read(self.op, f"{self.BASE}?catID={cat}&storeId={p[0] if p else 0}").decode("utf-8", "replace")
            for link in re.findall(r'href="(https://[^"]+)"', h):
                link = link.replace("&amp;", "&")
                if name in urllib.parse.unquote(link):
                    return _read(self.op, link, timeout=180)
            raise


# ---------- ויקטורי, מחסני השוק (laibcatalog) ----------
class Laib:
    BASE = "https://laibcatalog.co.il"

    def __init__(self, chain_id):
        self.chain_id = chain_id
        self.op = _opener(BROWSER_UA)

    def _files(self):
        if not hasattr(self, "_cache"):
            self._cache = json.loads(_read(self.op, f"{self.BASE}/webapi/api/getfiles?edi={self.chain_id}"))
        return self._cache

    def files(self):
        return latest_by_store([f["fileName"] for f in self._files()])

    def stores(self):
        names = sorted(f["fileName"] for f in self._files() if f.get("fileType", "").lower().startswith("store"))
        return parse_stores(xml_text(self.download(names[-1])))

    def download(self, name):
        return _read(self.op, f"{self.BASE}/webapi/{self.chain_id}/{urllib.parse.quote(name)}", timeout=180)


# ---------- קרפור ----------
class PublishPrice:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.op = _opener(BROWSER_UA)

    def _listing(self):
        if not hasattr(self, "_cache"):
            h = _read(self.op, self.base + "/").decode("utf-8", "replace")
            path = re.search(r"const path = ['\"]?([^'\";\s]*)", h).group(1)
            files = json.loads(re.search(r"const files = (\[.*?\]);?\s*\n", h).group(1))
            self._cache = (path, [f["name"] for f in files])
        return self._cache

    def files(self):
        return latest_by_store(self._listing()[1])

    def stores(self):
        names = sorted(n for n in self._listing()[1] if n.lower().startswith("stores"))
        return parse_stores(xml_text(self.download(names[-1])))

    def download(self, name):
        path = self._listing()[0]
        return _read(self.op, f"{self.base}/{path}/{urllib.parse.quote(name)}" if path else f"{self.base}/{name}", timeout=180)


def _recent_days(n=2):
    """היום ואתמול (בפורמט dd/mm/yyyy) – סניף שעוד לא פרסם היום משתמש בקובץ של אתמול."""
    now = time.time()
    return [time.strftime("%d/%m/%Y", time.localtime(now - i * 86400)) for i in range(n)]


# ---------- שופרסל BE (פארם) ----------
class ShufersalBE(Shufersal):
    """אותו אתר כמו שופרסל, רק תת-הרשת 5 (BE)."""
    def stores(self):
        names = sorted(self._list(5))
        return [s for s in parse_stores(xml_text(self.download(names[-1]))) if s["sub"] == "5"]


# ---------- חצי חינם ----------
class HaziHinam:
    BASE = "https://shop.hazi-hinam.co.il/Prices"
    BLOB = "https://hazihinamprod01.blob.core.windows.net/regulatories/"

    def __init__(self):
        self.op = _opener(BROWSER_UA)

    def _list(self, kind, day=""):
        out, p = [], 1
        while p < 100:
            h = _read(self.op, f"{self.BASE}?p={p}&s=&f=&t={kind}&d={day}").decode("utf-8", "replace")
            names = re.findall(r'regulatories/([^"?]+)"', h)
            if not names or names[0] in out:
                break
            out += names
            p += 1
        return out

    def files(self):
        days = [time.strftime("%Y-%m-%d", time.strptime(d, "%d/%m/%Y")) for d in _recent_days()]
        return latest_by_store([n for k in ("1", "2") for d in days for n in self._list(k, d)])

    def stores(self):
        names = sorted(self._list("3"))
        return parse_stores(xml_text(self.download(names[-1])))

    def download(self, name):
        return _read(self.op, self.BLOB + urllib.parse.quote(name), timeout=180)


# ---------- סופר-פארם ----------
class SuperPharm:
    BASE = "https://prices.super-pharm.co.il/"

    def __init__(self):
        self.op = _opener(BROWSER_UA)
        self.links = {}

    def _list(self, cat, day=None):
        out, page, pages = [], 1, 1
        while page <= pages:
            q = f"?Category-equals={cat}" + (f"&Date-equals={day}" if day else "") + f"&page={page}"
            h = _read(self.op, self.BASE + q).decode("utf-8", "replace")
            total = re.search(r'data-total-rows="(\d+)"', h)
            pages = min(200, -(-int(total.group(1)) // 20)) if total else 1
            for link in re.findall(r'href="(/Download/[^"]+)"', h):
                link = link.replace("&amp;", "&")
                name = link.split("?")[0].rsplit("/", 1)[-1]
                out.append(name)
                self.links[name] = link
            page += 1
        return out

    def files(self):
        return latest_by_store([n for c in ("PriceFull", "PromoFull") for d in _recent_days() for n in self._list(c, d)])

    def stores(self):
        names = sorted(self._list("Stores", _recent_days()[0]) or self._list("Stores"))
        return parse_stores(xml_text(self.download(names[-1])))

    def download(self, name):
        link = self.links.get(name) or f"/Download/{name}?bucketName=sp_transparency_output_prod_v2"
        return _read(self.op, self.BASE.rstrip("/") + link, timeout=180)


# ---------- binaprojects (קינג סטור, זול ובגדול, מעיין 2000, גוד פארם) ----------
class Bina:
    def __init__(self, host, skip=None):
        self.base = f"https://{host}.binaprojects.com/"
        self.skip = skip                      # ביטוי לשמות סניפים שלא נכנסים (למשל נקודות משלוח של וולט)
        self.op = _opener(BROWSER_UA)
        self.lock = threading.Lock()

    def _list(self, kind, day=""):
        raw = _read(self.op, self.base + "MainIO_Hok.aspx", urllib.parse.urlencode(
            {"WStore": "", "WDate": day, "WFileType": kind}).encode(), timeout=90)
        return [x["FileNm"] for x in json.loads(raw)]

    def files(self):
        # 4 = מחירים מלא, 5 = מבצעים מלא
        return latest_by_store([n for k in ("4", "5") for d in _recent_days() for n in self._list(k, d)])

    def stores(self):
        names = sorted(self._list("1", _recent_days()[0]) or self._list("1"))
        return [st for st in parse_stores(xml_text(self.download(names[-1])))
                if not (self.skip and re.search(self.skip, st["name"]))]

    def download(self, name):
        info = json.loads(_read(self.op, self.base + "Download.aspx?FileNm=" + urllib.parse.quote(name), b"", timeout=60))
        return _read(self.op, info[0]["SPath"], timeout=180)


# ---------- נתיב החסד (כולל ברכל) ----------
class NetivHesed:
    """עמוד אחד עם כל הקבצים של היום. סניף שעוד לא פרסם היום – נשאר עם הקובץ הקודם (cache)."""
    BASE = "https://app.netiv-hesed.com/"

    def __init__(self):
        self.op = _opener(BROWSER_UA)

    def _names(self):
        if not hasattr(self, "_cache"):
            h = _read(self.op, self.BASE).decode("utf-8", "replace")
            self._cache = re.findall(r'fileName=([^"&]+)', h)
        return self._cache

    def files(self):
        return latest_by_store(self._names())

    def stores(self):
        names = sorted(n for n in self._names() if n.lower().startswith("stores"))
        return parse_stores(xml_text(self.download(names[-1])))

    def download(self, name):
        return _read(self.op, self.BASE + "Prices/Download?fileName=" + urllib.parse.quote(name), timeout=180)


# key, שם בעברית, צבע, יוצר המקור
CHAINS = [
    ("ramilevy", "רמי לוי", "#e30613", lambda: Cerberus("RamiLevi")),
    ("shufersal", "שופרסל", "#e2001a", Shufersal),
    ("victory", "ויקטורי", "#f47920", lambda: Laib("7290696200003")),
    ("yochananof", "יוחננוף", "#ffcc00", lambda: Cerberus("yohananof")),
    ("osherad", "אושר עד", "#1d3a7c", lambda: Cerberus("osherad")),
    ("carrefour", "קרפור", "#004e9f", lambda: PublishPrice("https://prices.carrefour.co.il")),
    ("mahsaneiashuk", "מחסני השוק", "#d71920", lambda: Laib("7290661400001")),
    ("freshmarket", "פרשמרקט", "#7ab929", lambda: Cerberus("freshmarket")),
    ("tivtaam", "טיב טעם", "#2f6b3f", lambda: Cerberus("TivTaam")),
    ("doralon", "דור אלון AM:PM", "#48a8c0", lambda: Cerberus("doralon")),
    ("keshet", "קשת טעמים", "#8e2c8a", lambda: Cerberus("Keshet")),
    ("stopmarket", "סטופ מרקט", "#e4002b", lambda: Cerberus("Stop_Market")),
    ("salachd", "סאלח דבאח", "#00a651", lambda: Cerberus("SalachD")),
    ("politzer", "פוליצר", "#f7a600", lambda: Cerberus("politzer")),
    ("hazihinam", "חצי חינם", "#e30613", HaziHinam),
    ("kingstore", "קינג סטור", "#f5a800", lambda: Bina("kingstore")),
    ("zolvebegadol", "זול ובגדול", "#e2231a", lambda: Bina("zolvebegadol")),
    ("maayan2000", "מעיין 2000", "#0067b1", lambda: Bina("maayan2000")),
    ("netivhesed", "נתיב החסד", "#1b5e20", NetivHesed),
    ("supersapir", "סופר ספיר", "#0054a6", lambda: Bina("supersapir", skip="וולט")),   # בלי נקודות המשלוח של וולט
    ("citymarket", "סיטי מרקט", "#ec008c", lambda: Bina("citymarketkiryatgat")),
    ("shukhayir", "שוק העיר", "#f26522", lambda: Bina("shuk-hayir")),
    ("shefa", "שפע ברכת השם", "#8dc63f", lambda: Bina("shefabirkathashem")),
    ("bareket", "ברקת (עוף והודו)", "#a3195b", lambda: Bina("superbareket")),
    # פארם – אחרונים ברשימה, ולא נכנסים להשוואת הסל האוטומטית (מעט מוצרי מכולת)
    ("superpharm", "סופר-פארם", "#00205b", SuperPharm),
    ("be", "BE", "#e5007d", ShufersalBE),
    ("goodpharm", "גוד פארם", "#00a3e0", lambda: Bina("goodpharm")),
]
PHARM = {"superpharm", "be", "goodpharm"}
