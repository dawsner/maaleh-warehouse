#!/bin/bash
# דיפלוי לשרת Cloudways — מגבה, מעדכן, מסנכרן מלאי, מפעיל מחדש ובודק.
# הפעלה (מהמק):
#   ssh dawnser@207.154.221.193 'cd ~/private_html/maaleh-warehouse && git stash; git pull && bash deploy/deploy_server.sh'
set -u
APP=~/private_html/maaleh-warehouse
BK=~/private_html/backups
STAMP=$(date +%Y%m%d-%H%M%S)
mkdir -p "$BK"
cd "$APP" || exit 1

echo "=== 1. גיבוי מסד הנתונים ==="
cp backend/warehouse.db "$BK/warehouse-$STAMP.db" && echo "נשמר: $BK/warehouse-$STAMP.db"
PREV=$(git rev-parse HEAD@{1} 2>/dev/null || git rev-parse HEAD~1)
echo "גרסה קודמת: $PREV"

echo "=== 2. קבצי הממשק ==="
mkdir -p frontend/dist && cp index.html frontend/dist/ && cp -r assets frontend/dist/ && echo "הועתקו"

echo "=== 3. סנכרון מלאי (לא מוחק כלום) ==="
bash deploy/sync_inventory_2026.sh || { echo "!!! הסנכרון נכשל — המסד לא השתנה"; }

echo "=== 4. הפעלה מחדש ==="
pkill -f "[u]vicorn main"
# מחכים שהתהליך הישן באמת ייסגר (סגירה מסודרת יכולה לקחת כמה שניות)
for i in $(seq 1 15); do pgrep -f "[u]vicorn main" >/dev/null || break; sleep 1; done
pgrep -f "[u]vicorn main" >/dev/null && pkill -9 -f "[u]vicorn main" && sleep 1
if [ -x ~/private_html/watchdog.sh ]; then
  ~/private_html/watchdog.sh
else
  (cd backend && PYTHONPATH=$HOME/private_html/pylibs nohup python3 -m uvicorn main:app --host 0.0.0.0 --port 8000 >> ~/private_html/uvicorn.log 2>&1 < /dev/null &)
fi
OK=""
for i in $(seq 1 30); do
  if curl -s localhost:8000/health | grep -q ok; then OK=1; break; fi
  sleep 1
done

echo "=== 5. בדיקות ==="
if [ -z "$OK" ]; then
  echo "!!! השרת לא עלה. 30 שורות אחרונות מהלוג:"
  tail -30 ~/private_html/uvicorn.log
else
  echo "שרת: תקין ✓"
  curl -s -o /dev/null -w "דף הבית: HTTP %{http_code}, %{time_total} שניות
" "localhost:8000/"
fi
grep -E "\[migration\]|\[seed\]" ~/private_html/uvicorn.log | tail -10

echo
echo "=== אם משהו לא בסדר — חזרה לגרסה הקודמת: ==="
echo "cd $APP && git checkout $PREV -- . && cp $BK/warehouse-$STAMP.db backend/warehouse.db && mkdir -p frontend/dist && cp index.html frontend/dist/ && cp -r assets frontend/dist/ && pkill -f '[u]vicorn main'; sleep 2; ~/private_html/watchdog.sh"
