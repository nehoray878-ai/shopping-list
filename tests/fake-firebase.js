// Firebase מדומה לבדיקות: אותן פקודות שהאפליקציה משתמשת בהן, והנתונים נשמרים בשרת הבדיקות (לא ב-Firebase האמיתי).
// כל "טלפון" בבדיקה הוא דפדפן נפרד, ולכן רשימה משפחתית נבדקת באמת בין שני מכשירים.
(() => {
  if (window.firebase) return;
  const call = (op, body = {}) => fetch("/__db/" + op, { method: "POST", body: JSON.stringify(body) }).then(r => r.json());
  const inc = n => ({ __inc: n }), union = (...v) => ({ __union: v });
  const snapDoc = (ref, d) => ({ id: ref.id, ref, exists: d != null, data: () => d == null ? undefined : JSON.parse(JSON.stringify(d)) });
  const doc = path => ({
    id: path.split("/").pop(), path,
    collection: n => col(path + "/" + n),
    get() { return call("get", { path }).then(r => snapDoc(this, r.doc)); },
    set: (data, o) => call("write", { ops: [{ t: o && o.merge ? "merge" : "set", path, data }] }),
    update: data => call("write", { ops: [{ t: "update", path, data }] }),
    delete: () => call("write", { ops: [{ t: "del", path }] }),
  });
  const col = (path, q = {}) => ({
    doc: id => doc(path + "/" + id),
    add: data => { const d = doc(path + "/" + Math.random().toString(36).slice(2)); return d.set(data).then(() => d); },
    where: (f, op, v) => col(path, { ...q, where: [f, v] }),
    orderBy: (f, dir) => col(path, { ...q, order: [f, dir] }),
    limit: n => col(path, { ...q, limit: n }),
    get: () => call("list", { path, ...q }).then(r => ({ docs: r.docs.map(([id, d]) => snapDoc(doc(path + "/" + id), d)) })),
    onSnapshot(opts, fn) {
      let last = null, on = true;
      (async () => { while (on) {
        const r = await call("list", { path }).catch(() => null), s = JSON.stringify(r);
        if (on && r && s !== last) { last = s; fn({ docs: r.docs.map(([id, d]) => snapDoc(doc(path + "/" + id), d)), metadata: { fromCache: false } }); }
        await new Promise(z => setTimeout(z, 100));
      } })();
      return () => { on = false; };
    },
  });
  const firestore = () => ({
    enablePersistence: async () => {}, collection: n => col(n),
    batch() { const ops = []; return { set: (r, data) => ops.push({ t: "set", path: r.path, data }), delete: r => ops.push({ t: "del", path: r.path }), commit: () => call("write", { ops }) }; },
  });
  firestore.FieldValue = { increment: inc, arrayUnion: union };
  let user = JSON.parse(localStorage.getItem("fake-user") || "null"); const subs = new Set();
  const setUser = u => { user = u && { ...u, delete: async () => setUser(null) }; localStorage.setItem("fake-user", JSON.stringify(u)); subs.forEach(f => f(user)); };
  const A = {
    get currentUser() { return user; },
    onAuthStateChanged: f => { subs.add(f); setTimeout(() => f(user), 0); return () => subs.delete(f); },
    signInAnonymously: async () => setUser({ uid: "u" + Math.random().toString(36).slice(2), isAnonymous: true }),
    signOut: async () => setUser(null), getRedirectResult: async () => ({}),
  };
  const auth = () => A; auth.GoogleAuthProvider = function () { this.setCustomParameters = () => {}; };
  window.firebase = { initializeApp() {}, firestore, auth };
})();
