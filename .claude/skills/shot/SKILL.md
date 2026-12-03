---
name: shot
description: Take a real phone-size screenshot of the SmartSal app in the preview browser, save it under screenshots/ and send it to the owner. Use after building or changing anything visible, before asking the owner to approve it.
---

# צילום מתוך האפליקציה

הבעלים מאשר כל שינוי לפי צילום אמיתי מתוך האפליקציה. כך עושים את זה מהר ובלי לבזבז טוקנים.

## 1. לפתוח ולרענן
- אם אין לשונית פתוחה: `preview_start` עם `url: "http://localhost:8765/"` (השרת של הבעלים בדרך כלל כבר רץ; אחרת `name: "shopping-app"`).
- פעם ראשונה בדפדפן: `localStorage.setItem("dev-no-auth","1")`.
- **רענון עם הקוד החדש** (בלי זה רואים את הגרסה הישנה מהמטמון):
  `await fetch("/", {cache:"reload"}); location.reload();`
- אחרי הרענון: `resize_window` עם `preset: "mobile"` (הגודל מתאפס בכל רענון ובסוף כל תור), ולחכות ~3 שניות לטעינת המחירים.

## 2. להגיע למסך
- להשתמש בפונקציות של האפליקציה עצמה דרך `javascript_tool` – מהיר ובטוח יותר מלחיצות:
  - כרטיס מוצר: `openProduct(catalog.products.find(p => p.n === "..."))`
  - השוואת סל: `openCompare()` · הגדרות: `openMenu()` · מסך בדיקת רשימה: `openMulti(multiRows("חלב לחם קוטג"))`
  - לגלול לאלמנט: `$("id").scrollIntoView({block:"center"})`
  - להסתיר את פס העגלה אם הוא מכסה: `$("cartBar").hidden = true`
- הקלדה אמיתית (כשצריך לראות את ההצעות): `find` על השדה ואז `computer` עם `left_click` + `type`.
- לדמות לקוח חדש בלי היסטוריה: `window.frequent = () => []` (מתאפס ברענון).
- **לא לשנות נתונים של התצוגה בלי להחזיר:** מוצרים זמניים להוסיף עם מזהים שנשמרים (`window.__tmp`) ולמחוק בסוף; לפני ניקוי localStorage לגבות ל-sessionStorage ולשחזר.

## 3. לצלם, לשמור ולשלוח
- `computer` → `screenshot` עם `scale: 0.6` (מספיק ברור וחוסך טוקנים). אם המסך באמצע אנימציה – לצלם שוב.
- להעתיק את הקובץ שהצילום החזיר (`source: ...jpg`) אל `screenshots/v<גרסה>-<מספר משימה>-<תיאור קצר>.jpg`.
- `SendUserFile` עם `display: "render"` וכיתוב קצר בעברית.
- בתשובה לבעלים: מה רואים בצילום, ולינק לקובץ – ואז "מאשר?".
- **לא** לעשות commit לתיקיית `screenshots/`.
