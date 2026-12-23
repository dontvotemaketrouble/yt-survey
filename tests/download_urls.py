#!/usr/bin/env python3
"""Step 3: download each deciphered format 18 link whole and in 1 MB &range= pieces; ffprobe each file."""
import json, os, subprocess, sys, time, urllib.request
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
data = json.load(open(sys.argv[1])); OUT = sys.argv[2]; os.makedirs(f"{OUT}/files", exist_ok=True)
def get(url, timeout=120):
    t = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=H), timeout=timeout) as r: b = r.read(); return r.status, b, time.time() - t, None
    except urllib.error.HTTPError as e: return e.code, b"", time.time() - t, str(e)
    except Exception as e: return 0, b"", time.time() - t, repr(e)[:150]
def probe(p):
    q = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height:format=duration", "-of", "json", p], capture_output=True, text=True)
    try:
        s = json.loads(q.stdout).get("streams", [])
        return {"playable": q.returncode == 0 and bool(s), "video": any(x.get("codec_type") == "video" for x in s), "audio": any(x.get("codec_type") == "audio" for x in s),
                "duration": (json.loads(q.stdout).get("format") or {}).get("duration"), "codecs": [x.get("codec_name") for x in s]}
    except Exception: return {"playable": False, "err": q.stderr[:200]}
res = {"log": data["log"], "videos": []}
for r in data["rows"]:
    rec = {k: r.get(k) for k in ("id", "playability", "meta", "n_before", "n_after", "n_changed", "decipher_err", "contentLength", "pot_len", "pot_err")}
    u = r.get("deciphered")
    if u:
        st, b, s, e = get(u); p = f"{OUT}/files/{r['id']}.whole.mp4"; open(p, "wb").write(b)
        rec["whole"] = {"status": st, "bytes": len(b), "secs": round(s, 2), "MB_per_s": round(len(b) / 1e6 / max(s, 1e-3), 2), "err": e, "ffprobe": probe(p) if b else None}
        total = int(r.get("contentLength") or len(b) or 0); buf = bytearray(); t0 = time.time(); bad = None; pos = 0; statuses = set(); pieces = 0
        if total == 0: bad = "no file size in the page; ranges not tried"
        while pos < total:
            end = min(pos + 1048576, total) - 1; st2, b2, _, e2 = get(u + f"&range={pos}-{end}", 60); statuses.add(st2); pieces += 1
            if st2 not in (200, 206) or not b2: bad = e2 or f"status {st2}"; break
            buf += b2; pos = end + 1
        el = time.time() - t0; p2 = f"{OUT}/files/{r['id']}.ranged.mp4"; open(p2, "wb").write(buf)
        rec["ranged"] = {"pieces": pieces, "all_ok": bad is None and total > 0, "first_problem": bad, "bytes": len(buf), "expected": total, "secs": round(el, 2),
                         "MB_per_s": round(len(buf) / 1e6 / max(el, 1e-3), 2), "statuses": sorted(statuses), "ffprobe": probe(p2) if buf else None}
    res["videos"].append(rec); json.dump(res, open(f"{OUT}/results.json", "w"), indent=1)
    print(r["id"], "n changed", r.get("n_changed"), "| whole", (rec.get("whole") or {}).get("status"), (rec.get("whole") or {}).get("bytes"),
          "| ranged", (rec.get("ranged") or {}).get("all_ok"), flush=True)
    time.sleep(2)
