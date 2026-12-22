---
name: release
description: Publish a new SmartSal version to the live site (bump app-version and sw.js VERSION, syntax-check, commit, push, wait until live). Use only after the owner explicitly said to upload ("להעלות", "כן"). Also use check.sh alone to syntax-check the app without releasing.
---

# העלאת גרסה של SmartSal

**רק אחרי שהבעלים אמר במפורש להעלות.** כל push מגיע מיד לכל המשתמשים.

## לפני
1. ודא שהשינויים נבדקו בתצוגה והבעלים ראה צילום (`/shot`).
2. **כרטיס "מה חדש"** – רק לפיצ'ר חדש שהמשתמשים צריכים לדעת עליו (לא לתיקון):
   - ב-`app/index.html`: `WHATS_NEW_ID` = הגרסה החדשה.
   - ב-`renderWhatsNew`: כרטיס חדש בראש השרשרת, תחת `if (read("whats-new") === "<ה-ID הקודם>")`, וכפתור "מעולה" שומר את ה-ID החדש. הכרטיס הקודם צריך לשמור את ה-ID **שלו** (לא `WHATS_NEW_ID`), כדי שהשרשרת תמשיך.
   - כמה פיצ'רים = כרטיס אחד. להראות לבעלים את הכרטיס לפני העלאה.
3. אם השתנה `firestore.rules` – להזכיר לבעלים לפרסם ב-Firebase Console.

## העלאה
```bash
.claude/skills/release/release.sh <גרסה> "<תיאור באנגלית של מה השתנה>" [קבצים נוספים, למשל scripts/update_catalog.py README.md]
```
הסקריפט: `check.sh` (תחביר) → `node tests/run.mjs` (בדיקות אוטומטיות, כ-10 שניות; אם משהו נכשל, לא משתנה כלום ולא עולה כלום) → מעלה גרסה ב-`index.html` וב-`sw.js` → commit של הקבצים שצוינו בלבד → `pull --rebase` → push → מחכה עד 5 דקות שהאתר החי יגיש את הגרסה.
הרצה עם timeout של 6 דקות.

## אחרי
- לדווח לבעלים בעברית: הגרסה באוויר, מה המשתמשים יראו (כרטיס או לא), ומה צריך לשים לב.
- לא לשמור קבצים מ-`screenshots/`, `promo/` וכו'.
