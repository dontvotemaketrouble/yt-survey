#!/usr/bin/env python3
"""Grey-zone check (TubeCensus validation): read the channel page of each sampled niche-named handle
(missed by our discovery, plus a sample of found ones) for subscribers, videos, title, description, country.
Page-level only. Saves every 60 s to branch grey-results (results.jsonl + progress.json). Resumes. Stops after 25 refusals in a row."""
import json, os, re, subprocess, tempfile, threading, time, urllib.request, urllib.error, shutil
REPO, TOKEN = os.environ["REPO"], os.environ["GH_TOKEN"]
MULT = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "K": 1e3, "M": 1e6, "B": 1e9}
LABEL = re.compile(r'"accessibilityLabel":\s*"([^"]*\b(?:subscribers?|videos?)\b[^"]*)"')
SUB_RE = re.compile(r"([0-9][0-9.,]*)\s*(thousand|million|billion|K|M|B)?\s+subscribers?")
VID_RE = re.compile(r"([0-9][0-9.,]*)\s*(thousand|million|billion|K|M|B)?\s+videos?")
INIT = re.compile(r"var ytInitialData = (\{.*?\});</script>", re.S)
HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
       "Accept-Language": "en-US,en;q=0.9", "Cookie": "CONSENT=YES+1; SOCS=CAI"}
def to_num(m): return None if not m else int(round(float(m.group(1).replace(",", "")) * MULT.get(m.group(2) or "", 1)))

def read(handle):
    url = "https://www.youtube.com/@" + urllib.request.quote(handle)
    for attempt in range(3):
        try:
            html = urllib.request.urlopen(urllib.request.Request(url, headers=HDR), timeout=30).read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404: return {"st": "gone"}
            if e.code in (403, 429): return {"st": "refused", "code": e.code}
            time.sleep(3); continue
        except Exception: time.sleep(3); continue
        m = INIT.search(html)
        if not m: time.sleep(2); continue
        try: d = json.loads(m.group(1))
        except Exception: time.sleep(2); continue
        hdr = json.dumps(d.get("header", {})); subs = vids = None
        for lab in LABEL.findall(hdr):
            s, v = to_num(SUB_RE.search(lab)), to_num(VID_RE.search(lab))
            if s is not None or v is not None: subs, vids = s, v; break
        md = (d.get("metadata") or {}).get("channelMetadataRenderer") or {}
        tabs = re.findall(r'"title":"(Shorts|Videos|Live)"', json.dumps(d.get("contents", {}))[:200000])
        return {"st": "ok", "cid": md.get("externalId"), "title": md.get("title"), "desc": (md.get("description") or "")[:1500],
                "kw": (md.get("keywords") or "")[:500], "country": None, "subs": subs, "vids": vids, "tabs": sorted(set(tabs))}
    return {"st": "error"}

S = json.load(open("validation/grey_sample.json"))
items = [dict(r, set="missed") for r in S["missed"]] + [dict(r, set="found") for r in S["found_sample"]]
BR = "grey-results"; url = f"https://x-access-token:{TOKEN}@github.com/{REPO}.git"
work = tempfile.mkdtemp()
if subprocess.run(["git", "clone", "-q", "--depth=1", "-b", BR, url, work]).returncode != 0:
    subprocess.run(["git", "init", "-q", "-b", BR, work])
res_path = os.path.join(work, "results.jsonl")
done = {json.loads(l)["h"] for l in open(res_path)} if os.path.exists(res_path) else set()
todo = [r for r in items if r["h"] not in done]
print(len(items), "items,", len(done), "done,", len(todo), "to do", flush=True)
lock = threading.Lock(); out = []; st = {"refused_row": 0, "stop": False, "n": len(done)}
def worker():
    while True:
        with lock:
            if not todo or st["stop"]: return
            r = todo.pop(0)
        x = read(r["h"]); row = dict(r, **x, at=int(time.time()))
        with lock:
            if x["st"] == "refused":
                st["refused_row"] += 1; todo.append(r)
                if st["refused_row"] >= 25: st["stop"] = True
            else:
                st["refused_row"] = 0; out.append(row); st["n"] += 1
def save(final=False):
    with lock: batch, out[:] = list(out), []
    with open(res_path, "a") as f:
        for r in batch: f.write(json.dumps(r, ensure_ascii=False) + "\n")
    json.dump({"saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "done": st["n"], "total": len(items),
               "state": "stopped: refused" if st["stop"] else ("finished" if st["n"] >= len(items) else "running")}, open(os.path.join(work, "progress.json"), "w"))
    subprocess.run(["git", "add", "-A"], cwd=work)
    subprocess.run(["git", "-c", "user.name=grey", "-c", "user.email=grey@users.noreply.github.com", "commit", "-qm", f"grey {st['n']}/{len(items)}"], cwd=work)
    for a in range(4):
        if subprocess.run(["git", "push", "-qf", url, BR], cwd=work).returncode == 0: break
        time.sleep(5)
ths = [threading.Thread(target=worker, daemon=True) for _ in range(16)]
for t in ths: t.start()
last = time.time()
while any(t.is_alive() for t in ths):
    time.sleep(1)
    if time.time() - last > 60: save(); last = time.time()
save(final=True); print("done", st, flush=True)
