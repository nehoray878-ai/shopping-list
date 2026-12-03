#!/bin/bash
# בדיקת תקינות לפני העלאה: התחביר של כל הסקריפטים ב-index.html, של sw.js ושל המעדכן. יוצא עם 1 אם משהו שבור.
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)" || exit 1
tmp="$(mktemp -d)"
python3 - "$tmp/app.js" <<'PY' || exit 1
import re, sys
s = open("app/index.html", encoding="utf-8").read()
js = re.findall(r'<script(?![^>]*src)[^>]*>(.*?)</script>', s, re.S)
open(sys.argv[1], "w", encoding="utf-8").write("\n;\n".join(js))
PY
ok=1
node --check "$tmp/app.js" || ok=0
node --check app/sw.js || ok=0
python3 -m py_compile scripts/update_catalog.py scripts/sources.py || ok=0
v=$(grep -o 'name="app-version" content="[^"]*"' app/index.html | head -1 | cut -d'"' -f4)
sw=$(grep -o 'const VERSION = "[^"]*"' app/sw.js | cut -d'"' -f2)
echo "גרסה: $v · sw: $sw"
[ "$ok" = 1 ] && echo "✓ הקוד תקין" || { echo "✗ יש שגיאה – לא להעלות"; exit 1; }
