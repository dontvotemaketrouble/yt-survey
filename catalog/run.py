#!/usr/bin/env python3
"""Full catalogue listing for every discovered channel (SYMBIOZE survey, Dec 2026).

One runner = one part (channels where crc32(id) % NPARTS == PART). For each channel, three tabs
(videos, shorts, streams) are listed with yt-dlp's flat-playlist mode: page-level requests only,
no player check. Entries are streamed (--lazy-playlist -j), so a giant channel's videos are kept
as they arrive, never lost to a timeout.

Shorts: the flat listing has no view counts for Shorts, but the Shorts tab page itself shows them
("1.2M views"). yt-dlp's --write-pages keeps the raw pages; we read the count from each
shortsLockupViewModel and attach it.

Saving, every SAVE_SEC: new rows -> one gzipped JSONL chunk uploaded as an asset of release
`catalog-p<N>`; then the progress branch `progress-p<N>` (progress.json + done.txt.gz, the
channels finished) is force-pushed. Order matters: rows are stored before a channel counts as
done, so a crash can repeat a channel (duplicates, removed at merge) but never lose one.

Resume: a restart reads progress-p<N> and skips the finished channels.
Stops cleanly after STOP_AFTER refused channels in a row (YouTube pushing back), at the deadline,
or when the job is about to hit GitHub's 6 h limit; it always saves first.

Row fields: v id, c channel, tab, pos (position in the tab, 0 = newest), ti title, d duration s, vc views (rounded as shown on YouTube),
ts upload time (approximate, from "3 years ago"), ls live status.

Usage: run.py IDS_FILE PART NPARTS THREADS MINUTES      env: GH_TOKEN, REPO
Test mode: env SAVE_LOCAL=/dir writes chunks/progress there instead of GitHub.
"""
import glob, gzip, io, json, os, re, shutil, subprocess, sys, tempfile, threading, time, urllib.request, zlib

IDS_FILE, PART, NPARTS, THREADS, MINUTES = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), float(sys.argv[5])
P = PART + 1
SAVE_SEC, STOP_AFTER = int(os.environ.get("SAVE_SEC", 120)), 25
REPO, TOKEN, LOCAL = os.environ.get("REPO", ""), os.environ.get("GH_TOKEN", ""), os.environ.get("SAVE_LOCAL")
YTDLP = os.environ.get("YTDLP", "yt-dlp")
TABS = ["videos", "shorts", "streams"]
REFUSED = re.compile(r"Sign in to confirm|not a bot|HTTP Error 429|HTTP Error 403|Too Many Requests", re.I)
NO_TAB = re.compile(r"does not have a (videos|shorts|streams|live) tab", re.I)
INIT = re.compile(r"var ytInitialData = (\{.*?\});</script>", re.S)
MULT = {"K": 1e3, "M": 1e6, "B": 1e9, "thousand": 1e3, "million": 1e6, "billion": 1e9}

# ---------- Shorts view counts from raw pages ----------
def short_views(text):
    if text and re.search(r"\bno views\b", text, re.I): return 0
    m = re.search(r"([\d][\d.,]*)\s*(thousand|million|billion|K|M|B)?\s+views?", text or "")
    if not m: return None
    return int(round(float(m.group(1).replace(",", "")) * MULT.get(m.group(2) or "", 1)))

def walk_shorts(o, out):
    if isinstance(o, dict):
        s = o.get("shortsLockupViewModel")
        if isinstance(s, dict):
            vid = (((s.get("onTap") or {}).get("innertubeCommand") or {}).get("reelWatchEndpoint") or {}).get("videoId")
            txt = ((s.get("overlayMetadata") or {}).get("secondaryText") or {}).get("content") or s.get("accessibilityText")
            v = short_views(txt)
            if vid and v is not None: out[vid] = v
        for x in o.values(): walk_shorts(x, out)
    elif isinstance(o, list):
        for x in o: walk_shorts(x, out)

def shorts_views_from_dumps(folder):
    out = {}
    for f in glob.glob(os.path.join(folder, "*.dump")):
        t = open(f, encoding="utf-8", errors="replace").read()
        try:
            if t.lstrip().startswith("{"): walk_shorts(json.loads(t), out)
            else:
                m = INIT.search(t)
                if m: walk_shorts(json.loads(m.group(1)), out)
        except Exception: pass
    return out

# ---------- storage ----------
def api(method, url, data=None, ctype="application/json"):
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json", "Content-Type": ctype})
    with urllib.request.urlopen(req, timeout=120) as r:
        b = r.read(); return json.loads(b) if b else {}

_release = {}
def release_id():
    if "id" in _release: return _release["id"]
    tag = f"catalog-p{P}"
    try: _release["id"] = api("GET", f"https://api.github.com/repos/{REPO}/releases/tags/{tag}")["id"]
    except urllib.error.HTTPError:
        _release["id"] = api("POST", f"https://api.github.com/repos/{REPO}/releases",
                             json.dumps({"tag_name": tag, "name": tag, "body": "Catalogue rows (gzipped JSONL chunks)."}).encode())["id"]
    return _release["id"]

def store_chunk(name, blob):
    if LOCAL:
        os.makedirs(f"{LOCAL}/chunks", exist_ok=True); open(f"{LOCAL}/chunks/{name}", "wb").write(blob); return
    for attempt in range(4):
        try:
            api("POST", f"https://uploads.github.com/repos/{REPO}/releases/{release_id()}/assets?name={name}", blob, "application/gzip"); return
        except Exception as e:
            print("chunk upload retry", attempt, repr(e)[:120], flush=True); time.sleep(10 * (attempt + 1))
    raise RuntimeError("chunk upload failed")

def git(*a, cwd=None):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, timeout=180)

def store_progress(prog, done):
    if LOCAL:
        os.makedirs(LOCAL, exist_ok=True); json.dump(prog, open(f"{LOCAL}/progress.json", "w"))
        with gzip.open(f"{LOCAL}/done.txt.gz", "wt") as f: f.write("\n".join(sorted(done))); return
    d = tempfile.mkdtemp()
    json.dump(prog, open(f"{d}/progress.json", "w"))
    with gzip.open(f"{d}/done.txt.gz", "wt") as f: f.write("\n".join(sorted(done)))
    br = f"progress-p{P}"; url = f"https://x-access-token:{TOKEN}@github.com/{REPO}.git"
    git("init", "-q", "-b", br, cwd=d); git("add", "-A", cwd=d)
    git("-c", "user.name=catalog", "-c", "user.email=catalog@users.noreply.github.com", "commit", "-qm", f"p{P}: {prog['done']}/{prog['total']}", cwd=d)
    for attempt in range(3):
        if git("push", "-qf", url, br, cwd=d).returncode == 0: break
        time.sleep(5)
    shutil.rmtree(d, ignore_errors=True)

def load_progress():
    if LOCAL:
        try: return json.load(open(f"{LOCAL}/progress.json")), set(gzip.open(f"{LOCAL}/done.txt.gz", "rt").read().split())
        except Exception: return {}, set()
    d = tempfile.mkdtemp(); url = f"https://x-access-token:{TOKEN}@github.com/{REPO}.git"
    if git("clone", "-q", "--depth=1", "-b", f"progress-p{P}", url, d).returncode != 0: return {}, set()
    try: return json.load(open(f"{d}/progress.json")), set(gzip.open(f"{d}/done.txt.gz", "rt").read().split())
    finally: shutil.rmtree(d, ignore_errors=True)

# ---------- work ----------
try: IP = urllib.request.urlopen("https://api.ipify.org", timeout=10).read().decode().strip()
except Exception: IP = None
prev, done = load_progress()
ids = [l.strip() for l in open(IDS_FILE) if l.strip()]
mine = [c for c in ids if zlib.crc32(c.encode()) % NPARTS == PART]
todo = [c for c in mine if c not in done]
print(f"runner IP {IP}; part {P}/{NPARTS}: {len(mine)} channels, {len(done)} already done, {len(todo)} to do", flush=True)

lock = threading.Lock()
start = time.time(); deadline = start + MINUTES * 60; hard_stop = start + 340 * 60   # GitHub kills jobs at 6 h
rows, st = [], {"active": 0, "refused_row": 0, "stop": None, "rows_new": 0, "by_tab": dict(prev.get("by_tab") or {}),
                "shorts_with_views": prev.get("shorts_with_views", 0), "refused": 0, "chunk": prev.get("chunks", 0),
                "rows_total": prev.get("rows_total", 0), "missing_tab": 0}
q = list(todo)

def list_tab(cid, tab, work):
    """Stream one tab's entries; returns (rows, refused)."""
    out, err_lines = [], []
    args = [YTDLP, "--flat-playlist", "--lazy-playlist", "-j", "--js-runtimes", "node", "--socket-timeout", "30",
            "--retries", "3", "--extractor-args", "youtubetab:approximate_date", f"https://www.youtube.com/channel/{cid}/{tab}"]
    if tab == "shorts": args.insert(1, "--write-pages")
    pos = -1   # position in the tab (newest first): gives order even where there is no date
    p = subprocess.Popen(args, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    def read_err():
        for l in p.stderr: err_lines.append(l)
    te = threading.Thread(target=read_err, daemon=True); te.start()
    for line in p.stdout:
        try: e = json.loads(line)
        except Exception: continue
        if not e.get("id"): continue
        pos += 1
        r = {"v": e["id"], "c": cid, "tab": tab, "pos": pos, "ti": e.get("title"), "d": e.get("duration"), "vc": e.get("view_count"),
             "ts": e.get("timestamp"), "ls": e.get("live_status")}
        out.append(r)
        if tab != "shorts" and len(out) % 500 == 0:          # hand big tabs over in pieces so they are saved as they go
            with lock:
                rows.extend(out); st["rows_new"] += len(out); st["by_tab"][tab] = st["by_tab"].get(tab, 0) + len(out)
            out = []
        if time.time() > hard_stop: p.kill(); break
    p.wait(); te.join(timeout=5)
    err = "".join(err_lines)
    if tab == "shorts" and out:
        views = shorts_views_from_dumps(work)
        for r in out:
            if r["vc"] is None and r["v"] in views: r["vc"] = views[r["v"]]
        with lock: st["shorts_with_views"] += sum(1 for r in out if r["vc"] is not None)
    for f in glob.glob(os.path.join(work, "*.dump")): os.remove(f)
    if NO_TAB.search(err):
        with lock: st["missing_tab"] += 1
    return out, bool(REFUSED.search(err)) and not out

def channel(cid):
    work = tempfile.mkdtemp(); refused = False; n = 0
    try:
        for tab in TABS:
            out, ref = list_tab(cid, tab, work)
            n += len(out)
            with lock:
                rows.extend(out); st["rows_new"] += len(out)
                st["by_tab"][tab] = st["by_tab"].get(tab, 0) + len(out)
            if ref: refused = True; break
            if time.time() > hard_stop: return None   # cut off: not done, redone next run
    finally: shutil.rmtree(work, ignore_errors=True)
    return (not refused), n

def worker(cid):
    try: res = channel(cid)
    except Exception as e: res = (False, 0); print("error", cid, repr(e)[:150], flush=True)
    with lock:
        st["active"] -= 1
        if res is None: return
        ok, n = res
        if ok:
            done_pending.add(cid); st["refused_row"] = 0
        else:
            st["refused"] += 1; st["refused_row"] += 1
            if st["refused_row"] >= STOP_AFTER and not st["stop"]:
                st["stop"] = f"{STOP_AFTER} refused channels in a row"; print("STOP:", st["stop"], flush=True)

done_pending = set()
hist = list(prev.get("history") or [])[-300:]
ips = [x for x in (prev.get("ip_history") or []) if x] + ([IP] if IP else [])

def save(final=False):
    with lock:
        batch, rows[:] = list(rows), []
        newly = set(done_pending); done_pending.clear()
        s = dict(st)
    if batch:
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb") as g:
            for r in batch: g.write((json.dumps(r, ensure_ascii=False) + "\n").encode())
        st["chunk"] += 1
        store_chunk(f"p{P}-{st['chunk']:06d}.jsonl.gz", buf.getvalue())   # rows first ...
        st["rows_total"] += len(batch)
    done.update(newly)                                                     # ... then mark channels done
    el = max(time.time() - start, 1)
    hist.append({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "done": len(done), "rows": st["rows_total"]})
    left = len(mine) - len(done)
    state = ("stopped: " + s["stop"]) if s["stop"] else ("finished" if left == 0 else ("ended" if final else "running"))
    prog = {"saved_at": hist[-1]["t"], "part": f"{PART}/{NPARTS}", "total": len(mine), "done": len(done), "left": left,
            "rows_total": st["rows_total"], "by_tab": s["by_tab"], "shorts_with_views": s["shorts_with_views"],
            "missing_tabs": s["missing_tab"], "refused": s["refused"], "channels_per_hour_now": round(len(newly) / max(SAVE_SEC, 1) * 3600) if not final else None,
            "rows_per_hour_now": round(s["rows_new"] / el * 3600), "threads": THREADS, "ip": IP, "ip_history": ips,
            "chunks": st["chunk"], "state": state, "history": hist}
    store_progress(prog, done)
    print(json.dumps({k: v for k, v in prog.items() if k not in ("history",)}), flush=True)

ths, last = [], time.time()
while (q or any(t.is_alive() for t in ths)):
    with lock:
        go = q and not st["stop"] and time.time() < deadline and time.time() < hard_stop - 20 * 60 and st["active"] < THREADS
        if go: cid = q.pop(0); st["active"] += 1
    if go:
        t = threading.Thread(target=worker, args=(cid,), daemon=True); t.start(); ths.append(t)
    else:
        time.sleep(0.5)
        if not q or st["stop"] or time.time() >= deadline:
            if not any(t.is_alive() for t in ths): break
    if time.time() - last >= SAVE_SEC: save(); last = time.time()
    if time.time() > hard_stop + 60: break
save(final=True)
