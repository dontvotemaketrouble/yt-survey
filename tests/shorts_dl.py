#!/usr/bin/env python3
"""Shorts direct-download test (23 Dec 2026): no yt-dlp, no cookies, no sign-in.
For each Short: open youtube.com/shorts/<id> as plain HTML, read the player data embedded in the page,
take format 18 (360p MP4, video + sound in one file), download it (a) whole in one request and
(b) in 1 MB pieces with &range=. Record status, size, seconds, speed and an ffprobe check.
Results + files pushed to branch test-shorts-dl every 30 s."""
import json, os, re, subprocess, tempfile, threading, time, urllib.parse, urllib.request
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
H = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9", "Cookie": "CONSENT=YES+1; SOCS=CAI"}
OUT = os.path.abspath("out"); os.makedirs(f"{OUT}/files", exist_ok=True)
ids = json.load(open("tests/dl10.json"))
res = []; lock = threading.Lock(); stop = threading.Event()

def push():
    d = tempfile.mkdtemp()
    with lock: json.dump(res, open(f"{OUT}/results.json", "w"), indent=1)
    subprocess.run(f"cp -r {OUT}/. {d}/ && cd {d} && git init -q -b test-shorts-dl && git add -A && "
                   f"git -c user.name=t -c user.email=t@users.noreply.github.com commit -qm 'dl test {time.strftime('%H:%M:%S')}' && "
                   f"git push -qf https://x-access-token:{os.environ['GH_TOKEN']}@github.com/{os.environ['REPO']}.git test-shorts-dl",
                   shell=True, capture_output=True)
    subprocess.run(["rm", "-rf", d])

def pusher():
    while not stop.wait(30): push()

def get(url, timeout=60):
    t = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=H), timeout=timeout) as r:
            b = r.read(); return r.status, b, time.time() - t, None
    except urllib.error.HTTPError as e: return e.code, b"", time.time() - t, str(e)
    except Exception as e: return 0, b"", time.time() - t, repr(e)[:150]

def probe(path):
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height:format=duration",
                        "-of", "json", path], capture_output=True, text=True)
    try:
        j = json.loads(p.stdout); s = j.get("streams", [])
        return {"playable": p.returncode == 0 and bool(s), "video": any(x.get("codec_type") == "video" for x in s),
                "audio": any(x.get("codec_type") == "audio" for x in s), "duration": (j.get("format") or {}).get("duration"),
                "codecs": [x.get("codec_name") for x in s], "size": [f"{x.get('width')}x{x.get('height')}" for x in s if x.get("width")]}
    except Exception: return {"playable": False, "err": p.stderr[:200]}

threading.Thread(target=pusher, daemon=True).start()
with lock: res.append({"runner_ip": get("https://api.ipify.org")[1].decode(errors="replace")})
for vid in ids:
    rec = {"id": vid}
    st, body, secs, err = get(f"https://www.youtube.com/shorts/{vid}")
    html = body.decode("utf-8", "replace")
    rec["page"] = {"status": st, "bytes": len(body), "secs": round(secs, 2), "err": err}
    m = re.search(r"var ytInitialPlayerResponse\s*=\s*(\{.*?\});\s*(?:var|</script>)", html, re.S)
    pr = None
    if m:
        try: pr = json.loads(m.group(1))
        except Exception as e: rec["player_json_err"] = repr(e)[:120]
    rec["player_data_found"] = bool(pr)
    if pr:
        rec["playability"] = (pr.get("playabilityStatus") or {}).get("status")
        vd = pr.get("videoDetails") or {}; mf = (pr.get("microformat") or {}).get("playerMicroformatRenderer") or {}
        rec["meta"] = {"title": vd.get("title"), "views": vd.get("viewCount"), "length_s": vd.get("lengthSeconds"),
                       "publish": mf.get("publishDate"), "upload": mf.get("uploadDate"), "category": mf.get("category")}
        sd = pr.get("streamingData") or {}
        rec["formats_listed"] = [f.get("itag") for f in sd.get("formats", [])]
        rec["adaptive_listed"] = len(sd.get("adaptiveFormats", []))
        rec["sabr_url_present"] = bool(sd.get("serverAbrStreamingUrl"))
        f18 = next((f for f in sd.get("formats", []) if f.get("itag") == 18), None)
        rec["f18"] = None
        if f18:
            url = f18.get("url")
            rec["f18"] = {"has_direct_url": bool(url), "has_signatureCipher": bool(f18.get("signatureCipher")),
                          "contentLength": f18.get("contentLength"),
                          "has_n_param": bool(url and "n" in urllib.parse.parse_qs(urllib.parse.urlparse(url).query))}
            if not url:
                rec["f18"]["note"] = "link is enciphered; decoding needs the player's JavaScript (not attempted, no yt-dlp in this test)"
            else:
                st, b, secs, err = get(url, timeout=120)
                p = f"{OUT}/files/{vid}.whole.mp4"; open(p, "wb").write(b)
                rec["whole"] = {"status": st, "bytes": len(b), "secs": round(secs, 2), "MB_per_s": round(len(b) / 1e6 / max(secs, 1e-3), 2),
                                "err": err, "ffprobe": probe(p) if b else None}
                total = int(f18.get("contentLength") or len(b) or 0); parts = []; buf = bytearray(); t0 = time.time(); bad = None; pos = 0
                while pos < total:
                    end = min(pos + 1048576, total) - 1
                    st2, b2, s2, e2 = get(url + f"&range={pos}-{end}", timeout=60)
                    parts.append({"range": f"{pos}-{end}", "status": st2, "bytes": len(b2), "secs": round(s2, 2)})
                    if st2 not in (200, 206) or not b2: bad = e2 or f"status {st2}"; break
                    buf += b2; pos = end + 1
                el = time.time() - t0; p2 = f"{OUT}/files/{vid}.ranged.mp4"; open(p2, "wb").write(buf)
                rec["ranged"] = {"pieces": len(parts), "all_ok": bad is None, "first_problem": bad, "bytes": len(buf), "expected": total,
                                 "secs": round(el, 2), "MB_per_s": round(len(buf) / 1e6 / max(el, 1e-3), 2),
                                 "statuses": sorted({x["status"] for x in parts}), "ffprobe": probe(p2) if buf else None}
    else:
        rec["page_snippet"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))[:300]
    with lock: res.append(rec)
    print(vid, rec.get("playability"), rec.get("formats_listed"), "| whole", (rec.get("whole") or {}).get("status"),
          (rec.get("whole") or {}).get("bytes"), "| ranged", (rec.get("ranged") or {}).get("all_ok"), flush=True)
    time.sleep(2)
stop.set(); push(); print("pushed final")
