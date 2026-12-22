#!/bin/bash
# העלאת גרסה של SmartSal: מעלה את מספר הגרסה ואת VERSION של sw.js, בודק, שומר, מעלה ומחכה שהאתר החי יתעדכן.
# שימוש: release.sh <גרסה חדשה, למשל 4.25> "<תיאור ה-commit>" [קבצים נוספים לשמור...]
# app/index.html ו-app/sw.js נשמרים תמיד. רק אחרי אישור מפורש של הבעלים!
set -e
new="$1"; msg="$2"; shift 2 || { echo "שימוש: release.sh 4.25 \"תיאור\" [קבצים]"; exit 1; }
[[ "$new" =~ ^[0-9]+\.[0-9]+$ ]] || { echo "גרסה לא תקינה: $new"; exit 1; }
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
here="$(dirname "$0")"

bash "$here/check.sh"   # קודם בודקים – אם משהו שבור, לא משנים כלום
node tests/run.mjs      # פותח את האפליקציה ועושה מה שמשתמש עושה; נכשל = לא מעלים

old=$(grep -o 'name="app-version" content="[^"]*"' app/index.html | head -1 | cut -d'"' -f4)
sw=$(grep -o 'const VERSION = "v[0-9]*"' app/sw.js | grep -o '[0-9]*')
[ "$old" != "$new" ] || { echo "הגרסה כבר $new"; exit 1; }
sed -i '' "s/name=\"app-version\" content=\"$old\"/name=\"app-version\" content=\"$new\"/" app/index.html
sed -i '' "s/const VERSION = \"v$sw\"/const VERSION = \"v$((sw + 1))\"/" app/sw.js
echo "גרסה $old → $new · sw v$sw → v$((sw + 1))"

git add app/index.html app/sw.js "$@"
git commit -q -m "$msg ($new)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git pull --rebase -q
git push -q
git log --oneline -1

url="https://nehoray878-ai.github.io/shopping-list/"
for i in $(seq 1 30); do
  if curl -s "$url?nc=$i$RANDOM" | grep -q "app-version\" content=\"$new\""; then echo "✓ באוויר: $new"; exit 0; fi
  sleep 10
done
echo "⚠ עלה ל-GitHub, אבל האתר עוד לא מגיש את $new אחרי 5 דקות – לבדוק את ה-Actions"
exit 1
