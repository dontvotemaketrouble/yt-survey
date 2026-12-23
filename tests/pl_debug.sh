#!/bin/bash
OUT=out; mkdir -p $OUT
for c in UCoOKJ1l4dnZJdXXMm90FjRw UCE4w8Xle0IPZHyUYDX5Jq2w UC62dBcmmSFIbnQqz6GEYkTQ UCgE8I50RouL5HIUng-8vJFQ UCPF5DXj9VfmvvMHTui1zIHg; do
  mkdir -p $OUT/$c; ( cd $OUT/$c
  yt-dlp -v --flat-playlist -j --write-pages --js-runtimes node --extractor-args youtubetab:approximate_date "https://www.youtube.com/playlist?list=UU${c:2}" > pl.jsonl 2> pl.err
  mkdir -p vt && cd vt && yt-dlp --flat-playlist -j --js-runtimes node --extractor-args youtubetab:approximate_date "https://www.youtube.com/channel/$c/videos" > ../videos.jsonl 2> ../videos.err; cd ..
  gzip -f *.dump 2>/dev/null; true )
  echo "$c playlist $(wc -l < $OUT/$c/pl.jsonl) videos-tab $(wc -l < $OUT/$c/videos.jsonl)" | tee -a $OUT/summary.txt
done
