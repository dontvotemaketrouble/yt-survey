#!/bin/bash
OUT=out; mkdir -p $OUT
for c in UCoOKJ1l4dnZJdXXMm90FjRw UCE4w8Xle0IPZHyUYDX5Jq2w UC62dBcmmSFIbnQqz6GEYkTQ UCgE8I50RouL5HIUng-8vJFQ UCPF5DXj9VfmvvMHTui1zIHg UC6lpgmsTNlEbC6b4Cc7PFGg; do
  mkdir -p $OUT/$c; cd $OUT/$c
  yt-dlp --flat-playlist -j --js-runtimes node --extractor-args "youtubetab:approximate_date,skip=webpage" "https://www.youtube.com/playlist?list=UU${c:2}" > a_skipweb.jsonl 2> a.err
  yt-dlp --flat-playlist -j --js-runtimes node --extractor-args "youtubetab:approximate_date" "https://www.youtube.com/playlist?list=UUSH${c:2}" > b_uush.jsonl 2> b.err
  yt-dlp --flat-playlist -j --js-runtimes node --extractor-args "youtubetab:approximate_date,skip=webpage" "https://www.youtube.com/playlist?list=UUSH${c:2}" > c_uush_skipweb.jsonl 2> c.err
  python3 - "$c" >> ../summary.txt <<'PY'
import json,sys
c=sys.argv[1]
for f in ['a_skipweb','b_uush','c_uush_skipweb']:
    E=[json.loads(l) for l in open(f+'.jsonl') if l.strip()]
    print(c, f, 'n', len(E), 'with ts', sum(e.get('timestamp') is not None for e in E), 'with dur', sum(e.get('duration') is not None for e in E), 'count', E[0].get('playlist_count') if E else None)
PY
  cd - >/dev/null
done
cat $OUT/summary.txt
