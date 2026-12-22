#!/usr/bin/env bash
# Shorts test (23 Dec 2026), 2 channels: everything we can get, kept raw, pushed every 30 s to branch test-shorts.
#  A) the catalogue runner itself (rows with Shorts views + position)
#  B) raw pages of every tab (--write-pages + full -J), kept as they are
#  C) RSS feed per channel (exact dates + views for the latest 15 uploads)
#  D) plain HTML of 5 Shorts pages + 2 normal watch pages: is there an upload date / view count in the page?
#  E) one full yt-dlp extraction of a Short (expected: bot wall)
set -u
OUT=$PWD/out; mkdir -p $OUT/{A,B,C,D,E}
CH="UCr3sd7mQwVFNfV6s5U6X_Vw UC6lpgmsTNlEbC6b4Cc7PFGg"
curl -s https://api.ipify.org > $OUT/ip.txt
push() {   # snapshot of out/ to branch test-shorts
  d=$(mktemp -d); cp -r $OUT/. $d/; ( cd $d && git init -q -b test-shorts && git add -A && git -c user.name=t -c user.email=t@users.noreply.github.com commit -qm "shorts test $(date -u +%T)" && git push -qf "https://x-access-token:${GH_TOKEN}@github.com/${REPO}.git" test-shorts ) >/dev/null 2>&1; rm -rf $d
}
( while true; do sleep 30; push; done ) & PUSHER=$!

echo "== A: runner"; printf '%s\n' $CH > ids2.txt
SAVE_LOCAL=$OUT/A SAVE_SEC=20 python3 catalog/run.py ids2.txt 0 1 2 30 2>&1 | tail -3

echo "== B: raw pages"
for c in $CH; do for t in videos shorts streams; do
  mkdir -p $OUT/B/$c/$t; ( cd $OUT/B/$c/$t && yt-dlp --flat-playlist -J --write-pages --js-runtimes node --extractor-args youtubetab:approximate_date "https://www.youtube.com/channel/$c/$t" > full.json 2> stderr.txt; gzip -f *.dump full.json 2>/dev/null; true )
done; done

echo "== C: RSS"
for c in $CH; do curl -s "https://www.youtube.com/feeds/videos.xml?channel_id=$c" -o $OUT/C/$c.xml -w "$c %{http_code}\n"; done

echo "== D: plain page HTML"
SH=$(python3 -c "
import json,gzip,glob
ids=[]
for f in glob.glob('$OUT/B/*/shorts/full.json.gz'):
    j=json.load(gzip.open(f)); ids+=[e['id'] for e in (j.get('entries') or [])[:3] if e]
print(' '.join(ids[:5]))")
VI=$(python3 -c "
import json,gzip,glob
ids=[]
for f in glob.glob('$OUT/B/*/videos/full.json.gz'):
    j=json.load(gzip.open(f)); ids+=[e['id'] for e in (j.get('entries') or [])[:1] if e]
print(' '.join(ids[:2]))")
for v in $SH; do curl -s -A "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36" -H "Accept-Language: en-US" "https://www.youtube.com/shorts/$v" -o $OUT/D/short-$v.html -w "short $v %{http_code}\n"; sleep 2; done
for v in $VI; do curl -s -A "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36" -H "Accept-Language: en-US" "https://www.youtube.com/watch?v=$v" -o $OUT/D/watch-$v.html -w "watch $v %{http_code}\n"; sleep 2; done
python3 - "$OUT/D" <<'PY' > $OUT/D/what_is_in_the_pages.txt
import re, sys, glob, os
for f in sorted(glob.glob(sys.argv[1] + "/*.html")):
    h = open(f, encoding="utf-8", errors="replace").read()
    pick = lambda p: (re.search(p, h) or [None, None])[1]
    print(os.path.basename(f), "| bytes", len(h),
          "| uploadDate", pick(r'itemprop="uploadDate" content="([^"]+)"') or pick(r'"uploadDate":"([^"]+)"'),
          "| publishDate", pick(r'"publishDate":"([^"]+)"'),
          "| interactionCount", pick(r'itemprop="interactionCount" content="([^"]+)"'),
          "| viewCount", pick(r'"viewCount":"(\d+)"'),
          "| playability", pick(r'"playabilityStatus":\{"status":"([A-Z_]+)"'),
          "| dateText", pick(r'"dateText":\{"simpleText":"([^"]+)"'))
PY
cat $OUT/D/what_is_in_the_pages.txt

echo "== E: full extraction of one Short"
v=$(echo $SH | cut -d' ' -f1); yt-dlp -v --js-runtimes node --skip-download --write-info-json -o "$OUT/E/%(id)s" "https://www.youtube.com/shorts/$v" > $OUT/E/log.txt 2>&1; grep -m2 -E "ERROR|Sign in" $OUT/E/log.txt

kill $PUSHER; push; echo "pushed final"
