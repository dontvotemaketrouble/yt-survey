#!/usr/bin/env python3
"""Step 2b: get a PO token for each Short from the bgutil server (BotGuard, run locally on the runner),
bound to the video ID, and add it to the already n-solved link as &pot=."""
import json, sys, urllib.request, urllib.parse
d = json.load(open(sys.argv[1]))
for r in d["rows"]:
    if not r.get("deciphered"): continue
    try:
        req = urllib.request.Request("http://127.0.0.1:4416/get_pot", data=json.dumps({"content_binding": r["id"]}).encode(),
                                     headers={"Content-Type": "application/json"})
        j = json.loads(urllib.request.urlopen(req, timeout=120).read())
        tok = j.get("poToken") or j.get("po_token")
        r["pot_len"] = len(tok) if tok else 0; r["pot_err"] = None if tok else str(j)[:200]
        if tok: r["deciphered"] = r["deciphered"] + "&pot=" + urllib.parse.quote(tok, safe="")
    except Exception as e:
        r["pot_len"] = 0; r["pot_err"] = repr(e)[:200]
    print(r["id"], "pot length", r.get("pot_len"), r.get("pot_err") or "", flush=True)
d["log"]["pot"] = "bgutil get_pot, content_binding = video id"
json.dump(d, open(sys.argv[2], "w"), indent=1)
