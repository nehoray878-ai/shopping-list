#!/usr/bin/env node
// בדיקות אוטומטיות של SmartSal: פותחות את האפליקציה האמיתית בכרום נסתר ועושות מה שמשתמש עושה.
// הרצה: node tests/run.mjs   |  רק חלק: node tests/run.mjs השוואת  |  אחרי שינוי מכוון בהתאמת מוצרים: node tests/run.mjs --update
import fs from "node:fs"; import path from "node:path"; import os from "node:os";
import { ROOT, DB, ruleErrors, serve, openChrome, sleep } from "./browser.mjs";
const args = process.argv.slice(2), UPDATE = args.includes("--update"), only = args.find(a => !a.startsWith("--"));
const GOLDEN = path.join(ROOT, "tests/golden.json");
const ok = (c, msg) => { if (!c) throw new Error(msg); };
const eq = (a, b, msg) => ok(JSON.stringify(a) === JSON.stringify(b), `${msg}: ציפינו ${JSON.stringify(b)}, קיבלנו ${JSON.stringify(a)}`);
const AFULA = { chain: "ramilevy", id: "11", name: "עפולה", chainName: "רמי לוי" };
const WN = /const WHATS_NEW_ID = "([^"]+)"/.exec(fs.readFileSync(path.join(ROOT, "app/index.html"), "utf8"))[1];
const USER = { "dev-no-auth": "1", branch: AFULA, "tips-done": "1", "whats-new": WN, "shopping-list-v2": [], history: [] };
const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test("מבנה הקוד: אין שתי פונקציות באותו שם", async () => {
  const s = fs.readFileSync(path.join(ROOT, "app/index.html"), "utf8"), n = {};
  for (const m of s.matchAll(/^(?:async )?function (\w+)/gm)) n[m[1]] = (n[m[1]] || 0) + 1;
  eq(Object.keys(n).filter(k => n[k] > 1), [], "פונקציות כפולות (השנייה דורסת את הראשונה)");
});

test("לקוח חדש: מייל, עיר, סופר ומחירים", async ({ phone, warn }) => {
  const p = await phone();
  await p.type("#gateEmail", "לא מייל"); await p.tap("#gateBtn");
  await p.until(`$("gateErr").textContent.includes("תקינה")`, "הודעה על מייל לא תקין");
  await p.type("#gateEmail", "new@test.example"); await p.tap("#gateBtn");
  await p.type("#storePanel input", "עפולה"); await p.tap("#storePanel .bri", "עפולה");
  await p.tap("#storePanel .bri", "חנקין");
  await p.ready();
  eq(await p.js("branch.chain+'/'+branch.id"), "ramilevy/11", "הסניף שנבחר");
  await p.until(`visitDone`, "הכניסה נרשמה");
  const u = [...DB].filter(([k, v]) => k.startsWith("users/") && v.email === "new@test.example");
  eq(u.length, 1, "רישום אחד של המשתמש"); eq(u[0][1].visits, 1, "מספר כניסות");
  // הקבצים האמיתיים של Firebase קיימים בכתובות שהאפליקציה מבקשת (פעם כתובת שבורה חסמה כניסות חדשות)
  const urls = [...new Set(p.external.filter(x => x.includes("firebasejs")))]; eq(urls.length, 3, "קבצי Firebase");
  await Promise.all(urls.map(async x => { let r; try { r = await fetch(x, { method: "HEAD", signal: AbortSignal.timeout(8000) }); } catch { warn("אין אינטרנט – לא נבדקו הכתובות של Firebase"); return; } ok(r.ok, `הכתובת של Firebase שבורה: ${x} (${r.status})`); }));
});

test("משתמש חסום לא נכנס", async ({ phone }) => {
  DB.set("blockedEmails/blocked@test.example", { t: 1 });
  const p = await phone({ branch: AFULA });
  await p.type("#gateEmail", "blocked@test.example"); await p.tap("#gateBtn");
  await p.until(`!$("gate").hidden && $("gateTxt").textContent.includes("אין לך גישה")`, "מסך חסימה");
});

test("חיפוש, הוספה, כמות וסכום", async ({ phone }) => {
  const p = await phone(USER); await p.ready();
  await p.type("#addInput", "חלב"); await p.until(`sgItems.length>=5`, "תוצאות חיפוש");
  ok(await p.js(`sgItems[0].n.includes("חלב") && !sgItems[0].o`), "התוצאה הראשונה ל'חלב' היא לא חלב מהסניף");
  await p.tap("#suggest .sg .nm", "חלב");
  await p.until(`items.length===1`, "המוצר נוסף");
  const price = await p.js(`product(items[0]).p`);
  await p.tap("#list .stepper button[aria-label^=הוספ]");
  await p.until(`items[0].qty===2`, "הכמות עלתה ל-2");
  const total = await p.js(`+$("total").textContent.replace(/[^\\d.]/g,"")`);
  ok(total > 0 && total <= price * 2 + 0.01, `סכום לא הגיוני: ${total} לשתי יחידות של ${price}`);
  await sleep(250);   // תוצאות החיפוש הקודמות נסגרות 150 אלפיות שנייה אחרי שיוצאים מהשדה
  await p.type("#addInput", "מפיות לשולחן"); await p.tap("#suggest .free .nm", "בלי לבחור");
  await p.until(`items.length===2`, "פריט חופשי נוסף");
  await p.reload(); await p.ready();
  eq(await p.js(`items.map(i=>i.qty).sort()`), [1, 2], "הרשימה אחרי סגירה ופתיחה");
});

test("מלל חופשי הופך לרשימה", async ({ phone }) => {
  const p = await phone(USER); await p.ready();
  await p.tap("#pasteChip"); await p.type("#scanPanel textarea", "חלב לחם 2 קוטג"); await p.tap("#scanPanel .btn", "המשך");
  await p.until(`document.querySelectorAll("#scanPanel .srow").length===3`, "שלוש שורות");
  await p.tap("#scanPanel .bfoot .btn"); await p.until(`items.length===3`, "שלושה מוצרים ברשימה");
  eq(await p.js(`items.find(i=>i.name.includes("קוטג")).qty`), 2, "כמות קוטג'");
  ok(await p.js(`items.every(i=>product(i))`), "לא לכל המוצרים יש מחיר");
});

test("סימון בעגלה וסיום קנייה", async ({ phone }) => {
  const p = await phone(USER); await p.ready();
  await p.js(`["חלב","לחם"].forEach(w=>addProduct(bestMatch(w)[0]))`);
  await p.tap("#list .it .body"); await p.until(`items.filter(i=>i.done).length===1`, "מוצר אחד בעגלה");
  await p.tap("#list .cart-head .btn", "סיימתי"); await p.tap("#list .cart-head .btn", "בטוח");
  await p.until(`history.length===1 && items.length===1`, "הקנייה נשמרה והעגלה התרוקנה");
  ok(await p.js(`history[0].total>0`), "הקנייה נשמרה בלי סכום");
  await p.tap("#tabHistory"); await p.until(`document.querySelectorAll("#history .trip").length===1`, "הקנייה מוצגת בהיסטוריה");
});

test("השוואת סל בין סופרים", async ({ phone }) => {
  const p = await phone(USER); await p.ready();
  await p.js(`["חלב","קוטג","במבה","סוכר","בננה"].forEach(w=>addProduct(bestMatch(w)[0]))`);
  await p.tap("#cmpLine");
  await p.until(`document.querySelectorAll("#cmpPanel .cmprow").length>=4 && ![...document.querySelectorAll("#cmpPanel .v b")].some(b=>b.textContent==="…")`, "כל הסניפים חושבו");
  const rows = await p.js(`[...document.querySelectorAll("#cmpPanel .cmprow")].map(r=>[r.querySelector(".t b").textContent,r.querySelector(".v b").textContent,r.querySelector(".t .t span, .t span").textContent])`);
  for (const r of rows) ok(/\d/.test(r[1]) && parseFloat(r[1].replace(/[^\d.]/g, "")) > 0, `אין סכום בסניף ${r[0]}: ${r[1]}`);
  await p.tap("#cmpPanel .cmprow:not(.cur) .cmphd"); await p.tap("#cmpPanel .btn", "לעבור לסניף הזה");
  await p.until(`loaded && branch.id!=="11" && !$("sheet").open`, "מעבר לסניף אחר");
  ok(await p.js(`items.length===5`), "הרשימה השתנתה במעבר סניף");
});

test("מבצע שהתאריך שלו עבר לא מוצג ולא נכנס לסכום", async ({ phone }) => {
  // המחירים בבדיקות הם מ-09/12. פותחים את אותם מחירים בכמה תאריכים, כאילו לא היה עדכון מאז
  const at = async now => { const p = await phone(USER, { now }); await p.ready();
    return p.js(`(async()=>{const ends=a=>[...new Set(a.filter(Boolean).map(x=>x.e))].sort(),P=catalog.products,ch=await getJSON("data/chains/ramilevy.json"),br=await getJSON("data/branches/ramilevy/11.json");
      const raw=c=>c in br.pr?br.pl[br.pr[c]]:c in ch.pr?ch.pl[ch.pr[c]]:null,own=P.filter(x=>!x.o&&raw(codeAndOnly(x).code));
      const e12=own.find(x=>raw(codeAndOnly(x).code).e==="12/12");
      return{ends:ends(P.flatMap(x=>[x.pr,x.alt])),n:P.filter(x=>x.pr).length,e12:e12&&{pr:!!e12.pr,cost:lineCost(e12,raw(codeAndOnly(e12).code).q),full:e12.p*raw(codeAndOnly(e12).code).q}}})()`); };
  const [day0, last, after, year] = await Promise.all(["2026-12-09T15:00:00", "2026-12-12T23:50:00", "2026-12-13T00:10:00", "2027-01-02T10:00:00"].map(at));
  ok(day0.ends.includes("12/12") && day0.ends.includes("02/01"), "אין מבצעים מתאימים במאגר הבדיקות: " + day0.ends);
  ok(last.ends.includes("12/12") && last.e12.pr, "מבצע נעלם לפני סוף היום האחרון שלו");
  ok(!after.ends.includes("12/12") && !after.e12.pr, "מבצע שנגמר ב-12/12 מוצג ב-13/12");
  ok(last.e12.cost < last.e12.full - 0.005, "ביום האחרון המבצע לא נכנס לסכום");
  ok(Math.abs(after.e12.cost - after.e12.full) < 0.01, `המבצע שנגמר עדיין נכנס לסכום: ${after.e12.cost} במקום ${after.e12.full}`);
  ok(after.ends.includes("02/01") && year.ends.includes("02/01"), "מבצע שנגמר בשנה הבאה נעלם מוקדם מדי");
  ok(!year.ends.includes("31/12") && after.n < day0.n, "מבצעים מהשנה שעברה עדיין מוצגים");
});

test("קוד קצר הוא מוצר אחר בכל רשת", async ({ phone }) => {
  // קרפור 108 הוא לא הבצל של רמי לוי: אותו מספר ברשת אחרת לא מקבל שם או מחיר של המוצר מרמי לוי
  const p = await phone({ ...USER, branch: { chain: "carrefour", id: "126", name: "עפולה", chainName: "קרפור" } }); await p.ready();
  eq(await p.js(`(async()=>{const base=await getJSON("data/base.json"),chain=await getJSON("data/chains/carrefour.json"),br=await getJSON("data/branches/carrefour/126.json");
    const own=base.products.filter(b=>/^\\d{1,4}$/.test(b.b||String(b.id)));if(own.length<5)return["אין קודים קצרים במאגר הבדיקות"];
    const c=own[0].b||String(own[0].id),fake={...chain,codes:[...chain.codes,c],price:[...chain.price,99],names:{...chain.names,[c]:["מוצר אחר לגמרי","",""]}};
    return buildCatalog(base,fake,br,branch).products.filter(x=>own.some(o=>o.id===x.id)||x.b===c&&x.n!=="מוצר אחר לגמרי").map(x=>x.n)})()`), [], "מוצרים שקיבלו זהות של רמי לוי");
});

test("רשימה משפחתית בין שני טלפונים", async ({ phone }) => {
  const acc = n => ({ ...USER, "dev-no-auth": "", "auth-email": n + "@test.example" });
  const [a, b] = await Promise.all([phone(acc("mom")), phone(acc("dad"))]); await Promise.all([a.ready(), b.ready()]);
  await a.js(`addProduct(bestMatch("חלב")[0])`);
  await a.tap("#menuBtn"); await a.tap("#miShare"); await a.tap("#sharePanel .btn", "יצירת");
  await a.until(`syncState==="on"`, "טלפון א מסונכרן");
  const code = await a.js("listCode"); ok(/^[A-Z0-9]{10}$/.test(code), "קוד לא תקין: " + code);
  await b.js(`addFree("מפיות")`);
  await b.tap("#menuBtn"); await b.tap("#miShare"); await b.type("#joinCode", code); await b.tap("#sharePanel .joinrow .btn");
  await Promise.all([a, b].map(p => p.until(`items.length===2`, "שני הפריטים אצל שני הטלפונים")));
  await b.js(`toggle(items.find(i=>i.pid!=null).id)`);
  await a.until(`items.find(i=>i.pid!=null).done`, "הסימון בעגלה הגיע לטלפון השני");
  await a.js(`remove(items.find(i=>i.pid==null).id)`);
  await b.until(`items.length===1`, "המחיקה הגיעה לטלפון השני");
});

test("כל המסכים וההגדרות נפתחים", async ({ phone }) => {
  const p = await phone({ ...USER, "shopping-list-v2": [] }); await p.ready();
  await p.js(`["חלב","לחם","במבה"].forEach(w=>addProduct(bestMatch(w)[0]))`);
  for (const [tab, view] of [["Catalog", "grid"], ["Deals", "dealsSliders"], ["History", "history"], ["List", "list"]]) {
    await p.tap("#tab" + tab); await p.until(`!$("view${tab}").hidden && $("${view}").children.length>0`, "המסך " + tab + " מלא");
  }
  for (const b of ["storeBtn", "miShare", "listEdit", "orderBtn", "clubBtn", "recurBtn", "backupBtn", "feedbackBtn", "aboutBtn"]) {
    await p.tap("#menuBtn"); await p.tap("#" + b);
    await p.until(`$("sheetMenu").hidden && [...document.querySelectorAll("#sheet .spanel")].some(x=>!x.hidden && x.textContent.trim().length>10)`, "החלון של " + b);
    await p.tap("#sheetX");
  }
  await p.js(`openProduct(product(items[0]))`);
  await p.until(`!$("prodPanel").hidden && $("prodPanel").textContent.includes("₪")`, "כרטיס מוצר עם מחיר");
});

test("עדכון גרסה לא מוחק נתונים של משתמש ותיק", async ({ phone }) => {
  const old = [{ id: "a1", pid: null, name: "מפיות", qty: 3, done: false, createdAt: 1 }];
  const p = await phone({ ...USER, "whats-new": "4.13", "shopping-list-v2": old, budget: 3000, history: [{ t: 1764500000000, total: 50, items: [{ pid: null, name: "חלב", qty: 1, cost: 50 }] }] });
  await p.ready();
  eq(await p.js(`[items.length,items[0].qty,history.length,budget]`), [1, 3, 1, 3000], "הנתונים הישנים");
  for (let i = 0; i < 12 && await p.js(`(read("whats-new")!==WHATS_NEW_ID)`); i++) {   // שרשרת כרטיסי "מה חדש" מגיעה לסוף
    ok(await p.js(`!$("whatsNew").hidden`), "כרטיס 'מה חדש' נתקע: " + await p.js(`read("whats-new")`));
    await p.js(`$("whatsNew").querySelector('[data-a="ok"]').click()`); await p.reload(); await p.ready();
  }
  eq(await p.js(`read("whats-new")===WHATS_NEW_ID`), true, "שרשרת 'מה חדש' הסתיימה");
});

test("נפתח בסופר בלי אינטרנט", async ({ phone }) => {
  const s = await serve();
  try {
    const p = await phone(USER, { url: s.url, sw: true }); await p.ready();
    await p.js(`addProduct(bestMatch("חלב")[0])`);
    await p.until(`navigator.serviceWorker.controller`, "השמירה במכשיר פעילה");
    await p.reload(); await p.ready();   // פתיחה שנייה: גם קבצי המחירים נשמרים
    await p.until(`caches.open("data-v1").then(c=>c.keys()).then(k=>k.length>=4)`, "המחירים נשמרו במכשיר");
    await s.stop();
    await p.reload(); await p.ready();
    ok(await p.js(`items.length===1 && product(items[0]).p>0`), "הרשימה או המחירים חסרים בלי אינטרנט");
  } finally { await s.stop().catch(() => {}); }
});

test("אפליקציית הניהול: כל הלשוניות, ומספרים שתואמים לרשימות", async ({ phone }) => {
  const p = await phone({}, { url: server.url.replace(/\/?$/, "/admin/index.html?demo") });
  await p.until(`typeof docs!=="undefined" && docs.length && document.querySelector(".srow")`, "הסקירה נפתחה");
  const bad = await p.js(`(()=>{const bad=[];
    for(const t of ["home","users","prices","feedback","errors"]){tab=t;render();if(!document.querySelector("main .card"))bad.push("לשונית ריקה: "+t);if(document.documentElement.scrollWidth>innerWidth)bad.push("גולש הצידה: "+t)}
    tab="home";render();const n=document.querySelectorAll("button.srow").length;if(n<7)bad.push("חסרות שורות בסקירה");
    for(let i=0;i<n;i++){tab="home";render();const b=document.querySelectorAll("button.srow")[i],want=+b.querySelector(".num b").textContent,name=b.textContent;b.click();const got=document.querySelectorAll("main .u").length;if(got!==want)bad.push(name+": ברשימה "+got)}
    return bad})()`);
  ok(!bad.length, bad.join(" | "));
  await p.js(`setDone([feedback[0].id],true)`); eq(await p.js(`(tab="feedback",render(),document.querySelectorAll("a.sbtn.main").length)`), 0, "משוב שטופל יצא מהרשימה");
  await p.js(`setDone([feedback[0].id],false)`); eq(await p.js(`(render(),document.querySelectorAll("a.sbtn.main").length)`), 1, "משוב הוחזר לרשימה");
});

test("התאמת מוצרים: מה נבחר לכל מילה ובכל רשת", async ({ phone }) => {
  const p = await phone(USER); await p.ready();
  const now = await p.js(`(async()=>{
    const W=["חלב","לחם","קוטג","ביצים","עגבניות","מלפפונים","בצל","תפוחי אדמה","בננה","גזר","חזה עוף","טונה","אורז","פסטה","שמן","סוכר","קמח","קפה","במבה","גבינה צהובה","יוגורט","נייר טואלט","סבון כלים","חומוס","פלפל","לימון"];
    const picks=Object.fromEntries(W.map(q=>{const x=bestMatch(q)[0];return[q,x?x.n+(x.o?" [מחיר מהאתר]":""):"—"]}));
    const E=W.map(q=>bestMatch(q)[0]).filter(Boolean).map(x=>{const{code,only}=codeAndOnly(x);return{code,only,qty:1,k:x.k,name:x.n,p:x.p}});
    await loadStores();const chains={};
    for(const c of Object.keys(storesIdx.stores)){const id=storesIdx.stores[c][0][0];const[ch,br]=await Promise.all([getJSON("data/chains/"+c+".json"),getJSON("data/branches/"+c+"/"+id+".json")]);
      const r=basketCost(branchLookup(ch,br),c,E,ch,br);chains[c]={total:+r.total.toFixed(2),similar:Object.fromEntries(r.subs.map(s=>[s.from,s.to])),missing:r.missing.map(e=>e.name)};}
    return{picks,chains}})()`);
  if (UPDATE) { fs.writeFileSync(GOLDEN, JSON.stringify(now, null, 1) + "\n"); return; }
  const was = JSON.parse(fs.readFileSync(GOLDEN, "utf8")), diff = [];
  const walk = (a, b, k) => { if (a && b && typeof a === "object" && typeof b === "object") for (const x of new Set([...Object.keys(a), ...Object.keys(b)])) walk(a[x], b[x], k ? k + " / " + x : x); else if (a !== b) diff.push(`${k}: היה ${a ?? "—"} → עכשיו ${b ?? "—"}`); };
  walk(was, now, ""); ok(!diff.length, `${diff.length} שינויים בהתאמה (אם זה מכוון: --update)\n     ` + diff.slice(0, 12).join("\n     "));
});

/* ---------- הרצה: כל הבדיקות במקביל, כל אחת בטלפון נפרד ---------- */
const t0 = Date.now(), server = await serve(), chrome = await openChrome();
const shots = path.join(os.tmpdir(), "smartsal-failed"); fs.rmSync(shots, { recursive: true, force: true });
const queue = tests.filter(([n]) => !only || n.includes(only)); let failed = 0, idx = 0; const total = queue.length;
ok(total, "אין בדיקה בשם הזה");
async function worker() {
  while (idx < queue.length) {
    const no = idx, [name, fn] = queue[idx++], phones = [], warns = [], t = Date.now();
    const phone = async (storage, { url = server.url, sw, now } = {}) => { const p = await chrome.phone(url, { storage, sw, now }); phones.push(p); return p; };
    try {
      await fn({ phone, warn: m => warns.includes(m) || warns.push(m) });
      const errs = phones.flatMap(p => p.errors); ok(!errs.length, "שגיאות קוד בזמן הבדיקה: " + [...new Set(errs)].join(" | "));
      console.log(`✓ ${name} (${((Date.now() - t) / 1000).toFixed(1)}ש')${warns.map(w => "\n   ⚠ " + w).join("")}`);
    } catch (e) {
      failed++; console.log(`✗ ${name}\n     ${e.message}`);
      for (const m of new Set(phones.flatMap(p => p.errors))) if (!e.message.includes(m)) console.log("     שגיאת קוד: " + m);
      fs.mkdirSync(shots, { recursive: true });
      for (const [i, p] of phones.entries()) { const f = path.join(shots, `${no + 1}-${i + 1}.png`); await p.shot(f).then(() => console.log("     צילום: " + f), () => {}); }
    }
  }
}
try { await Promise.all(Array.from({ length: 4 }, worker)); } finally { await chrome.close(); await server.stop(); }
if (ruleErrors.length) { failed++; console.log("✗ חוקי האבטחה\n     " + [...new Set(ruleErrors)].join("\n     ")); }
console.log(failed ? `\n✗ ${failed} נכשלו מתוך ${total} – לא להעלות` : `\n✓ כל ${total} הבדיקות עברו (${((Date.now() - t0) / 1000).toFixed(0)} שניות)`);
process.exit(failed ? 1 : 0);
