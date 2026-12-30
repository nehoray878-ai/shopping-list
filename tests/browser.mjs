// כלי העזר של הבדיקות: שרת מקומי, כרום נסתר ו"טלפון" (דפדפן נפרד לכל אחד). בלי שום ספרייה להתקין.
import http from "node:http"; import fs from "node:fs"; import path from "node:path"; import os from "node:os"; import { spawn } from "node:child_process";
export const ROOT = path.resolve(import.meta.dirname, "..");
const TYPES = { html: "text/html; charset=utf-8", js: "text/javascript", json: "application/json", webmanifest: "application/manifest+json", png: "image/png", wasm: "application/wasm" };
export const sleep = ms => new Promise(r => setTimeout(r, ms));

/* ---------- שרת: האפליקציה מ-app/, המחירים מ-tests/fixtures, ומסד נתונים מדומה ---------- */
export const DB = new Map();
const rules = fs.readFileSync(path.join(ROOT, "firestore.rules"), "utf8");
const ITEM_KEYS = JSON.parse(/function validItem\(\)[\s\S]*?hasOnly\((\[[^\]]*\])/.exec(rules)[1].replace(/'/g, '"'));
export const ruleErrors = [];
function apply({ t, path: p, data }) {
  if (t === "del") return DB.delete(p);
  if (/^lists\//.test(p)) { const bad = Object.keys(data).filter(k => !ITEM_KEYS.includes(k)); if (bad.length) ruleErrors.push(`firestore.rules לא מרשה את השדה ${bad} בפריט של רשימה משפחתית`); }
  const doc = t === "set" ? {} : { ...(DB.get(p) || {}) };
  for (const [k, v] of Object.entries(data)) {
    const ks = t === "update" ? k.split(".") : [k]; let o = doc;
    for (const x of ks.slice(0, -1)) o = o[x] = { ...(o[x] || {}) };
    const last = ks.at(-1);
    o[last] = v && v.__inc ? (o[last] || 0) + v.__inc : v && v.__union ? [...new Set([...(o[last] || []), ...v.__union])] : v;
  }
  DB.set(p, doc);
}
function dbCall(op, b) {
  if (op === "get") return { doc: DB.get(b.path) ?? null };
  if (op === "write") { b.ops.forEach(apply); return {}; }
  let docs = [...DB].filter(([k]) => k.startsWith(b.path + "/") && !k.slice(b.path.length + 1).includes("/")).map(([k, v]) => [k.split("/").pop(), v]);
  if (b.where) docs = docs.filter(([, v]) => v[b.where[0]] === b.where[1]);
  return { docs };
}
export function serve() {
  return new Promise(res => {
    const s = http.createServer(async (req, r) => {
      const p = decodeURIComponent(new URL(req.url, "http://x").pathname);
      if (p.startsWith("/__db/")) { let b = ""; for await (const c of req) b += c; r.end(JSON.stringify(dbCall(p.slice(6), JSON.parse(b)))); return; }
      const f = p.startsWith("/data/") ? path.join(ROOT, "tests/fixtures", p.slice(6)) : path.join(ROOT, "app", p === "/" ? "index.html" : p);
      fs.readFile(f, (e, d) => { if (e) { r.writeHead(404); r.end("not found"); return; }
        r.writeHead(200, { "content-type": TYPES[f.split(".").pop()] || "application/octet-stream", "content-length": d.length }); r.end(d); });
    });
    s.listen(0, "127.0.0.1", () => res({ url: `http://localhost:${s.address().port}/`, stop: () => new Promise(z => { s.close(z); s.closeAllConnections(); }) }));
  });
}

/* ---------- כרום ---------- */
const CHROME = [process.env.CHROME, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/chromium"].find(f => f && fs.existsSync(f));
export async function openChrome() {
  if (!CHROME) throw new Error("לא נמצא Google Chrome");
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "smartsal-test-"));
  // host-resolver-rules: אין גישה לשום אתר חוץ מהשרת המקומי – הבדיקות לא יכולות לגעת ב-Firebase האמיתי
  const proc = spawn(CHROME, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${dir}`, "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
    "--disable-extensions", "--disable-renderer-backgrounding", "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows", "--use-mock-keychain", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost", "--lang=he", ...(process.env.CI ? ["--no-sandbox"] : []), "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
  const wsUrl = await new Promise((res, rej) => {
    let t = ""; const to = setTimeout(() => rej(new Error("כרום לא עלה:\n" + t)), 20000);
    proc.stderr.on("data", d => { t += d; const m = /ws:\/\/\S+/.exec(t); if (m) { clearTimeout(to); res(m[0]); } });
  });
  const ws = new WebSocket(wsUrl); await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let n = 0; const wait = new Map(), handlers = new Map();
  ws.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.id) { const w = wait.get(m.id); wait.delete(m.id); m.error ? w[1](new Error(m.error.message)) : w[0](m.result); }
    else handlers.get(m.sessionId)?.(m.method, m.params);
  };
  const send = (method, params = {}, sessionId) => new Promise((res, rej) => { wait.set(++n, [res, rej]); ws.send(JSON.stringify({ id: n, method, params, sessionId })); });
  return {
    phone: (url, opts) => newPhone(send, handlers, url, opts),
    close: async () => { const gone = new Promise(r => proc.once("exit", r)); await send("Browser.close").catch(() => {}); await Promise.race([gone, sleep(3000)]); proc.kill("SIGKILL"); fs.rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); },
  };
}

const FAKE = fs.readFileSync(path.join(ROOT, "tests/fake-firebase.js"), "utf8");
// השעון של הטלפון: יום המחירים שב-tests/fixtures, כדי שהמבצעים שם יישארו בתוקף גם בעוד שנה. now = שעה אחרת
const FIXTURE_NOW = "2026-12-09T15:00:00";
const clock = now => `{const D=Date,shift=new D(${JSON.stringify(now)}).getTime()-D.now();window.Date=class extends D{constructor(...a){a.length?super(...a):super(D.now()+shift)}static now(){return D.now()+shift}};}`;
async function newPhone(send, handlers, url, { storage = {}, sw = false, now = FIXTURE_NOW } = {}) {
  const { browserContextId } = await send("Target.createBrowserContext");
  const { targetId } = await send("Target.createTarget", { url: "about:blank", browserContextId });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  const S = (m, p) => send(m, p, sessionId);
  const errors = [], external = [];
  handlers.set(sessionId, (m, p) => {
    if (m === "Runtime.exceptionThrown") { const d = p.exceptionDetails; errors.push((d.exception?.description || d.text).split("\n").slice(0, 2).join(" ")); }
    if (m === "Fetch.requestPaused") {
      const u = p.request.url; external.push(u);
      if (/^https:\/\/www\.gstatic\.com\/firebasejs\//.test(u))
        S("Fetch.fulfillRequest", { requestId: p.requestId, responseCode: 200, responseHeaders: [{ name: "content-type", value: "text/javascript" }, { name: "access-control-allow-origin", value: "*" }], body: Buffer.from(FAKE).toString("base64") }).catch(() => {});
      else S("Fetch.failRequest", { requestId: p.requestId, errorReason: "InternetDisconnected" }).catch(() => {});
    }
  });
  await Promise.all([S("Page.enable"), S("Runtime.enable"), S("Network.enable"), S("Fetch.enable", { patterns: [{ urlPattern: "https://*" }] }),
    S("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true }),
    S("Emulation.setFocusEmulationEnabled", { enabled: true }),
    ...(sw ? [] : [S("Network.setBypassServiceWorker", { bypass: true })]),
    S("Page.addScriptToEvaluateOnNewDocument", { source: clock(now) + `if(location.hostname==="localhost"&&!localStorage.getItem("__t")){localStorage.setItem("__t","1");for(const[k,v]of Object.entries(${JSON.stringify(storage)}))localStorage.setItem(k,typeof v==="string"?v:JSON.stringify(v));}` })]);
  const js = async expr => {
    const r = await S("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error((r.exceptionDetails.exception?.description || r.exceptionDetails.text).split("\n")[0] + `  [${expr.slice(0, 80)}]`);
    return r.result.value;
  };
  const until = async (expr, what, ms = 10000) => {
    const end = Date.now() + ms; let v, err;
    do { try { v = await js(expr); err = null; } catch (e) { err = e; } if (v && !err) return v; await sleep(50); } while (Date.now() < end);
    throw new Error(`לא קרה תוך ${ms / 1000} שניות: ${what}${err ? " (" + err.message + ")" : ""}`);
  };
  const el = (sel, text) => `[...document.querySelectorAll(${JSON.stringify(sel)})].find(e=>e.getClientRects().length&&${text ? `e.textContent.includes(${JSON.stringify(text)})` : "true"})`;
  const tap = async (sel, text) => {   // לחיצה אמיתית: נכשלת אם משהו מכסה את הכפתור
    const name = sel + (text ? ` "${text}"` : "");
    await until(`!!${el(sel, text)}`, `להופיע: ${name}`);
    // הנקודה ללחיצה: מרכז הכפתור, רק אחרי שהוא הפסיק לזוז ואין משהו שמכסה אותו
    for (let i = 0; i < 4; i++) {
      const at = await until(`(async()=>{const box=()=>{const e=${el(sel, text)};if(!e||e.disabled)return;const r=e.getBoundingClientRect();return[r.x+r.width/2,r.y+r.height/2,e,r.top,r.bottom]};
        let a=box();if(!a)return;if(a[3]<150||a[4]>innerHeight-150)a[2].scrollIntoView({block:"center",behavior:"instant"});
        a=box();await new Promise(z=>setTimeout(z,60));const b=box();if(!a||!b||a[2]!==b[2]||Math.abs(a[0]-b[0])+Math.abs(a[1]-b[1])>1)return;
        const e=b[2],h=document.elementFromPoint(b[0],b[1]);if(!h||!e.contains(h))return;
        window.__hit=false;e.addEventListener("click",()=>{window.__hit=true},{once:true,capture:true});return[b[0],b[1]]})()`, `אפשר ללחוץ על ${name} (אולי משהו מכסה אותו)`, 5000);
      for (const type of ["mousePressed", "mouseReleased"]) await S("Input.dispatchMouseEvent", { type, x: at[0], y: at[1], button: "left", clickCount: 1 });
      if (await js("window.__hit!==false").catch(() => true)) return;   // הלחיצה הגיעה לכפתור (או שהדף כבר התחלף)
    }
    throw new Error(`הלחיצה לא מגיעה אל ${name}`);
  };
  const type = async (sel, text) => { await tap(sel); await js(`(()=>{const e=${el(sel)};e.focus();e.select&&e.select()})()`); await S("Input.insertText", { text }); };
  const goto = async u => { await S("Page.navigate", { url: u }); await until(`location.href.startsWith(${JSON.stringify(u.split("?")[0])})&&document.readyState==="complete"`, "הדף נטען"); };
  const reload = async () => { await js("window.__old=1"); await S("Page.reload"); await until(`!window.__old&&document.readyState==="complete"`, "הדף נטען מחדש"); };
  await goto(url);
  return { js, until, tap, type, goto, reload, errors, external, S, ready: () => until("loaded && catalog.products.length>100", "המחירים נטענו"),
    shot: async f => fs.writeFileSync(f, Buffer.from((await S("Page.captureScreenshot")).data, "base64")) };
}
