# yt-survey

Public YouTube channel and video statistics, gathered by automated jobs for a research survey. No personal data.

### Catalogue run (`catalog/run.py`, workflow `catalog`)
- Lists every video of every discovered channel from the channel's own Videos, Shorts and Live tabs (yt-dlp flat-playlist: page-level requests, no video downloads).
- 10 parts; a channel belongs to part k when crc32(channel id) mod 10 = k. Channel list: branch `ids`, file `ids.txt`.
- Saves every 2 minutes: rows to release `catalog-p<N>` as gzipped JSONL chunks; progress to branch `progress-p<N>` (`progress.json`, `done.txt.gz`). A restart resumes. Rows are stored before a channel counts as done, so a crash can repeat a channel (duplicates removed at merge by video id) but never lose one.
- Row fields: `v` video id, `c` channel id, `tab`, `pos` (position in the tab, 0 = newest), `ti` title, `d` duration (s), `vc` views (rounded as YouTube shows them; Shorts counts read from the Shorts tab page), `ts` upload time (approximate, from "3 years ago"), `ls` live status.
- Stops cleanly after 25 refused channels in a row, at its time budget, or before GitHub's 6 h job limit; always saves first.
- Manual start only (Actions → catalog → Run workflow).
