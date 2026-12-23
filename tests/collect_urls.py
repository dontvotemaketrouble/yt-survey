#!/usr/bin/env python3
"""Step 1: plain page fetch of each Short; keep page metadata + the format 18 link exactly as the page gives it."""
import json, re, sys, time, urllib.request, urllib.parse
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
     "Accept-Language": "en-US,en;q=0.9", "Cookie": "CONSENT=YES+1; SOCS=CAI"}
out = []
for vid in json.load(open("tests/dl10.json")):
    rec = {"id": vid}
    try:
        html = urllib.request.urlopen(urllib.request.Request(f"https://www.youtube.com/shorts/{vid}", headers=H), timeout=60).read().decode("utf-8", "replace")
        rec["player_js"] = (re.search(r'"jsUrl":"([^"]+)"', html) or [None, None])[1]
        m = re.search(r"var ytInitialPlayerResponse\s*=\s*(\{.*?\});\s*(?:var|</script>)", html, re.S)
        pr = json.loads(m.group(1)) if m else {}
        rec["playability"] = (pr.get("playabilityStatus") or {}).get("status")
        mf = (pr.get("microformat") or {}).get("playerMicroformatRenderer") or {}
        rec["meta"] = {"upload": mf.get("uploadDate"), "length_s": (pr.get("videoDetails") or {}).get("lengthSeconds")}
        f18 = next((f for f in (pr.get("streamingData") or {}).get("formats", []) if f.get("itag") == 18), {})
        rec["url"] = f18.get("url"); rec["contentLength"] = f18.get("contentLength"); rec["signatureCipher"] = f18.get("signatureCipher")
        rec["n_before"] = (urllib.parse.parse_qs(urllib.parse.urlparse(rec["url"]).query).get("n") or [None])[0] if rec["url"] else None
    except Exception as e:
        rec["err"] = repr(e)[:200]
    out.append(rec); print(vid, rec.get("playability"), bool(rec.get("url")), rec.get("player_js"), flush=True); time.sleep(2)
json.dump(out, open(sys.argv[1], "w"), indent=1)
