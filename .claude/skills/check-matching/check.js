// בדיקת התאמת מוצרים – רצה בתוך האפליקציה (javascript_tool בתצוגה המקדימה, אחרי שהמחירים נטענו).
// 1) מה נבחר לכל אחת מ-40 מילות בסיס (כמו לקוח חדש, בלי היסטוריה)  2) בכל רשת: כמה נמצאו בברקוד, כמה "דומים", כמה חסרים,
// ושורות חשודות (מחיר פי 2.5 או יותר מהסניף הנוכחי). מחזיר רק מה שהשתנה מהריצה הקודמת (נשמרת ב-localStorage).
// להחלפת הבסיס אחרי שינוי מכוון: להריץ עם window.MC_SAVE = true לפני.
(async () => {
  const WORDS = ["חלב","לחם","קוטג","ביצים","עגבניות","מלפפונים","בצל","תפוחי אדמה","בננה","גזר","חזה עוף","טונה","אורז","פסטה","שמן","סוכר","קמח","מלח","קפה","במבה",
    "גבינה צהובה","גבינה לבנה","יוגורט","שמנת","נייר טואלט","סבון כלים","שוקו","פיתות","חומוס","קורנפלקס","תפוחים","פלפל","לימון","אבוקדו","חלב 3%","גבינה בולגרית","שניצל","כרוב","חסה","מים"];
  if (!catalog.products.length) return "המחירים עוד לא נטענו – לחכות כמה שניות ולהריץ שוב";
  const realFreq = window.frequent; window.frequent = () => [];
  let picks;
  try { picks = WORDS.map(q => { const p = bestMatch(q)[0]; return [q, p ? p.n + (p.o ? " [מחיר מהאתר]" : "") : "—"]; }); }
  finally { window.frequent = realFreq; }
  const entries = WORDS.map(q => bestMatch(q)[0]).filter(Boolean).map(p => { const { code, only } = codeAndOnly(p); return { code, only, qty: 1, k: p.k, name: p.n, p: p.p }; });
  await loadStores();
  const get = async (c, id) => { const [ch, br] = await Promise.all([getJSON(`data/chains/${c}.json`), getJSON(`data/branches/${c}/${id}.json`)]); return basketCost(branchLookup(ch, br), c, entries, ch, br); };
  const mine = await get(branch.chain, branch.id);
  const chains = {};
  for (const c of Object.keys(storesIdx.stores)) for (const st of storesIdx.stores[c].slice(0, 2)) {
    const r = await get(c, st[0]);
    const odd = [];
    for (const [code, v] of r.lines) if (mine.lines.has(code)) { const m = mine.lines.get(code); if (v > m * 2.5 || m > v * 2.5) odd.push(`${entries.find(e => e.code === code).name}: ${m.toFixed(2)} מול ${v.toFixed(2)}`); }
    chains[`${c} ${st[1]}`] = { exact: entries.length - r.missing.length - r.subs.length, subs: r.subs.length, missing: r.missing.length,
      subList: r.subs.map(s => `${s.from} → ${s.to}`), missList: r.missing.map(e => e.name), odd };
  }
  const now = { branch: `${branch.chainName} ${branch.name}`, picks: Object.fromEntries(picks), chains };
  const base = JSON.parse(localStorage.getItem("match-check-base") || "null");
  if (!base || window.MC_SAVE) {
    localStorage.setItem("match-check-base", JSON.stringify(now)); window.MC_SAVE = false;
    const tot = Object.values(chains).reduce((a, x) => [a[0] + x.exact, a[1] + x.subs, a[2] + x.missing], [0, 0, 0]);
    return { saved: "נשמר כבסיס להשוואה", branch: now.branch, totals: `ברקוד ${tot[0]} · דומים ${tot[1]} · חסרים ${tot[2]}`, odd: Object.entries(chains).flatMap(([k, x]) => x.odd.map(o => `${k}: ${o}`)) };
  }
  const diff = { picks: [], chains: [], odd: [] };
  if (base.branch !== now.branch) diff.note = `הבסיס נשמר בסניף אחר (${base.branch}) – להשוות באותו סניף`;
  for (const q of WORDS) if (base.picks[q] !== now.picks[q]) diff.picks.push(`${q}: ${base.picks[q]} ← היה | עכשיו → ${now.picks[q]}`);
  for (const [k, x] of Object.entries(chains)) {
    const b = base.chains[k]; if (!b) continue;
    if (b.exact !== x.exact || b.subs !== x.subs || b.missing !== x.missing)
      diff.chains.push(`${k}: ברקוד ${b.exact}→${x.exact} · דומים ${b.subs}→${x.subs} · חסרים ${b.missing}→${x.missing}`
        + ` | חדשים בדומים: ${x.subList.filter(s => !b.subList.includes(s)).join("; ") || "—"} | חדשים בחסרים: ${x.missList.filter(s => !b.missList.includes(s)).join(", ") || "—"}`);
    diff.odd.push(...x.odd.filter(o => !b.odd.includes(o)).map(o => `${k}: ${o}`));
  }
  const clean = !diff.picks.length && !diff.chains.length && !diff.odd.length;
  return clean ? "✓ אין שינוי מהבסיס" : diff;
})()
