#!/bin/bash
# Uploads playlist (UU...) of the two test channels: does it hold every Short, in date order, with any date text?
OUT=out; mkdir -p $OUT; curl -s https://api.ipify.org > $OUT/runner_ip.txt
for c in UC6lpgmsTNlEbC6b4Cc7PFGg UCr3sd7mQwVFNfV6s5U6X_Vw; do
  u="UU${c:2}"; mkdir -p $OUT/$c; ( cd $OUT/$c && yt-dlp --flat-playlist -j --write-pages --js-runtimes node --extractor-args youtubetab:approximate_date "https://www.youtube.com/playlist?list=$u" > entries.jsonl 2> stderr.txt; gzip -f *.dump 2>/dev/null; true )
  echo "$c $(wc -l < $OUT/$c/entries.jsonl) entries" | tee -a $OUT/summary.txt
done
