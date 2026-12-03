---
name: check-matching
description: Regression check for SmartSal product matching - what 40 basic words pick (leading brands, fresh produce, no online-priced items) and how a basic basket matches in every chain (exact barcode / similar / missing, suspicious prices). Run after any change to search, voiceOptions/bestMatch, brandFirst, findSub, basketCost or the catalog build; reports only what changed since the saved baseline.
---

# בדיקת התאמת מוצרים

בודק את מה שהכי קל לשבור בלי לשים לב: איזה מוצר נבחר כשכותבים "חלב", ואיך סל בסיסי מותאם בכל רשת.

## הרצה
1. תצוגה מקדימה פתוחה על http://localhost:8765/ עם הקוד העדכני (רענון: `await fetch("/", {cache:"reload"}); location.reload();`), ולחכות שהמחירים נטענו.
2. לקרוא את `.claude/skills/check-matching/check.js` ולהריץ את כל התוכן שלו ב-`javascript_tool` (הוא מחזיר תוצאה, לא צריך לעטוף).
3. הפעם הראשונה בדפדפן (או אחרי שינוי מכוון שהבעלים אישר) שומרת **בסיס**: להריץ קודם `window.MC_SAVE = true`.
   **לשמור בסיס לפני שמשנים קוד**, ואז להריץ שוב אחרי השינוי.

## מה התוצאה אומרת
- `✓ אין שינוי מהבסיס` – הכול כמו קודם.
- `picks` – מילה שהמוצר שנבחר לה השתנה. לבדוק שהחדש הגיוני: חברה מובילה, נמכר ברוב הסניפים, ירק טרי ולא מעובד, לא `[מחיר מהאתר]`.
- `chains` – רשת שמספר המוצרים שנמצאו בברקוד / דומים / חסרים השתנה, עם מה שנוסף. "דומים" חדשים – לוודא שזה באמת אותו סוג מוצר (לא בננה → בננה צ'יפס).
- `odd` – שורה שמחירה פי 2.5 או יותר מהסניף הנוכחי: כמעט תמיד התאמה שגויה (כמו קוד קצר של רשת אחרת). לבדוק כל אחת.
- כל ממצא – להסביר לבעלים בעברית פשוטה, עם מה זה אומר ללקוח.

## הערות
- הבסיס נשמר ב-localStorage של דפדפן התצוגה (`match-check-base`), לפי הסניף הנוכחי. להשוות תמיד באותו סניף.
- המחירים מתעדכנים פעמיים ביום, אז שינוי קטן ב"חסרים" בין ימים יכול לנבוע ממלאי – לא רק מקוד.
