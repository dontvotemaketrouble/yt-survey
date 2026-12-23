#!/usr/bin/env python3
"""Ask YouTube's browse API for an uploads playlist as different apps; report items, date texts, next-page tokens."""
import json, re, urllib.request, os
CH = ["UCoOKJ1l4dnZJdXXMm90FjRw", "UCE4w8Xle0IPZHyUYDX5Jq2w", "UC62dBcmmSFIbnQqz6GEYkTQ", "UC6lpgmsTNlEbC6b4Cc7PFGg"]
CLIENTS = {
  "WEB": {"clientName": "WEB", "clientVersion": "2.20251219.01.00"},
  "MWEB": {"clientName": "MWEB", "clientVersion": "2.20251219.01.00"},
  "ANDROID": {"clientName": "ANDROID", "clientVersion": "20.10.38", "androidSdkVersion": 30},
  "IOS": {"clientName": "IOS", "clientVersion": "20.10.4", "deviceModel": "iPhone16,2"},
  "TVHTML5": {"clientName": "TVHTML5", "clientVersion": "7.20251217.19.00"},
  "WEB_EMBEDDED_PLAYER": {"clientName": "WEB_EMBEDDED_PLAYER", "clientVersion": "1.20251217.01.00"},
}
os.makedirs("out", exist_ok=True); out = []
for c in CH:
    for name, cl in CLIENTS.items():
        body = {"context": {"client": dict(cl, hl="en", gl="US")}, "browseId": "VLUU" + c[2:]}
        req = urllib.request.Request("https://www.youtube.com/youtubei/v1/browse?prettyPrint=false", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
        try:
            t = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace"); err = None
        except Exception as e: t, err = "", repr(e)[:120]
        ids = set(re.findall(r'"videoId":"([\w-]{11})"', t))
        ago = len(re.findall(r'\d+ (?:second|minute|hour|day|week|month|year)s? ago', t))
        tok = len(re.findall(r'"continuationCommand"|"nextContinuationData"|"continuations"', t))
        kinds = sorted(set(re.findall(r'"(\w+(?:Renderer|ViewModel))"', t)) & {"playlistVideoRenderer", "shortsLockupViewModel", "compactVideoRenderer", "tileRenderer", "lockupViewModel", "videoWithContextRenderer", "reelItemRenderer", "playlistPanelVideoRenderer"})
        row = dict(ch=c, client=name, bytes=len(t), ids=len(ids), ago_texts=ago, next_tokens=tok, kinds=kinds, err=err)
        print(json.dumps(row), flush=True); out.append(row)
        open(f"out/{c}_{name}.json", "w").write(t)
json.dump(out, open("out/summary.json", "w"), indent=1)
