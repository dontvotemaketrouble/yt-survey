# yt-survey

Public listing data for a research survey of YouTube Shorts (SYMBIOZE). Page-level reads only: no downloads, no login, no cookies.

## Running now: every Short of every channel with 1k+ subscribers
- `catalog/shorts.py`: per channel, the Shorts tab (which videos are Shorts, order, title, thumbnail, tab views) + the uploads playlist until every Short is found (approx date, duration, views). Falls back to the Android app layout when the web serves the date-less Shorts grid.
- `.github/workflows/shorts.yml`: 18 parts; each relaunches itself until done. `shorts-watchdog.yml`: restarts stopped parts every 20 min. Both act only while `catalog/watchdog_on` exists.
- Output: releases `shorts-p<N>-<k>` (gzipped JSONL), progress on branches `shorts-progress-p<N>`. Channel list on branch `ids`.

Row fields (k "s"): v id, c channel, ps Shorts-tab position, pu uploads position, ti title, d duration s, ts approx upload time, vc views (playlist), vt views (tab), th thumbnail, at scrape time; src/dt for Android-layout rows. Channel rows (k "c"): ns, nm, nu, early, st, android, at, sec.
