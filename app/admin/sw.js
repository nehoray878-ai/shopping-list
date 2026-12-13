// אפליקציית הניהול: רק בשביל ההתראות ("משתמש חדש הצטרף") והתקנה למסך הבית.
// לא שומרת שום דבר בזיכרון – הנתונים תמיד חיים מ-Firebase.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});
// לחיצה על התראה: פותחים את אפליקציית הניהול (או מביאים אותה לקדמה)
self.addEventListener("notificationclick", e => {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(list => {
    const c = list.find(w => new URL(w.url).pathname.includes("/admin/"));
    if (c) { c.postMessage({ type: "open-new" }); return c.focus(); }
    return self.clients.openWindow("./?new=1");
  }));
});
