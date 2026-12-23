#!/usr/bin/env python3
"""Every Short of every 1k+ subscriber channel (SYMBIOZE survey, Dec 2026).

One runner = one part (channels where crc32(id) % NPARTS == PART). Per channel, two page-level
listings with yt-dlp's flat-playlist mode (no player request, so no bot wall):

  1. Shorts tab   /channel/<id>/shorts   -> which videos are Shorts, their order, title, biggest
                                            thumbnail link, and the view count shown on the tab
                                            (read from the raw pages, "4.9K views" / "4 thousand views").
  2. Uploads playlist UU<id>              -> every upload newest first, long videos and Shorts mixed,
                                            each with an approximate date ("3 weeks ago"),
                                            duration and views. Read only until every Short from
                                            step 1 has been found (early stop); skipped entirely
                                            for a channel with no Shorts.

Rows (gzipped JSONL), one per Short:
  k "s", v id, c channel id, ps position on the Shorts tab (0 = newest), pu position in the uploads
  playlist (0 = newest upload of any kind), ti title, d duration s, ts approximate upload time
  (unix, from yt-dlp's approximate_date), vc views from the playlist, vt views from the Shorts tab,
  th thumbnail link (biggest), at scrape time (unix, when the playlist row was read; the tab time
  for Shorts not found in the playlist).
And one row per channel, k "c": c, ns Shorts on the tab, nm Shorts matched in the playlist,
  nu playlist entries read, early (stopped early), st status, at scrape time, sec seconds taken.

A channel's rows are kept together and written only once the channel is complete, so a cut-off
channel is simply redone; it is never half saved.

Saving, every SAVE_SEC: rows -> one gzipped chunk uploaded as an asset of release shorts-p<N>-<k>
(a new release every 900 assets: GitHub caps a release at 1,000); then branch shorts-progress-p<N>
(progress.json + done.txt.gz) is force-pushed. Rows are stored before channels count as done.

Resume: a restart reads shorts-progress-p<N> and skips finished channels. A channel that errors
3 times (not a refusal) is shelved and recorded. Stops cleanly after STOP_AFTER refused channels in
a row, at the deadline, or before GitHub's 6 h limit; it always saves first.

Usage: shorts.py IDS_FILE PART NPARTS THREADS MINUTES     env: GH_TOKEN, REPO, PREFIX (default shorts)
Test mode: env SAVE_LOCAL=/dir writes chunks/progress there instead of GitHub.
"""
import glob, gzip, io, json, os, re, shutil, subprocess, sys, tempfile, threading, time, urllib.request, urllib.error, zlib

IDS_FILE, PART, NPARTS, THREADS, MINUTES = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), float(sys.argv[5])
P = PART + 1
PREFIX = os.environ.get("PREFIX", "shorts")
SAVE_SEC, STOP_AFTER, MAX_ERRORS = int(os.environ.get("SAVE_SEC", 120)), 25, 3
REPO, TOKEN, LOCAL = os.environ.get("REPO", ""), os.environ.get("GH_TOKEN", ""), os.environ.get("SAVE_LOCAL")
YTDLP = os.environ.get("YTDLP", "yt-dlp")
REFUSED = re.compile(r"Sign in to confirm|not a bot|HTTP Error 429|HTTP Error 403|Too Many Requests|rate.?limit", re.I)
NO_TAB = re.compile(r"does not have a shorts tab", re.I)
GONE = re.compile(r"This channel does not exist|channel (was|has been) (removed|terminated)|account has been terminated|"
                  r"This channel is not available|Channel not found|HTTP Error 404|The playlist does not exist|"
                  r"This playlist type is unviewable", re.I)
INIT = re.compile(r"var ytInitialData = (\{.*?\});</script>", re.S)
MULT = {"K": 1e3, "M": 1e6, "B": 1e9, "thousand": 1e3, "million": 1e6, "billion": 1e9}

# ---------- Shorts-tab view counts from the raw pages ----------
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

def biggest_thumb(e):
    th = [t for t in (e.get("thumbnails") or []) if t.get("url")]
    if not th: return None
    return max(th, key=lambda t: (t.get("width") or 0) * (t.get("height") or 0))["url"]

# ---------- storage ----------
def api(method, url, data=None, ctype="application/json"):
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json", "Content-Type": ctype})
    with urllib.request.urlopen(req, timeout=180) as r:
        b = r.read(); return json.loads(b) if b else {}

_rel = {}
def release_for(chunk_no):
    k = chunk_no // 900 + 1                      # GitHub allows 1,000 assets per release
    if _rel.get("k") == k: return _rel["id"]
    tag = f"{PREFIX}-p{P}-{k:03d}"
    try: rid = api("GET", f"https://api.github.com/repos/{REPO}/releases/tags/{tag}")["id"]
    except urllib.error.HTTPError:
        rid = api("POST", f"https://api.github.com/repos/{REPO}/releases",
                  json.dumps({"tag_name": tag, "name": tag, "body": "Shorts rows (gzipped JSONL chunks)."}).encode())["id"]
    _rel.update(k=k, id=rid); return rid

def store_chunk(chunk_no, blob):
    name = f"{PREFIX}-p{P}-{chunk_no:06d}.jsonl.gz"
    if LOCAL:
        os.makedirs(f"{LOCAL}/chunks", exist_ok=True); open(f"{LOCAL}/chunks/{name}", "wb").write(blob); return
    for attempt in range(5):
        try:
            api("POST", f"https://uploads.github.com/repos/{REPO}/releases/{release_for(chunk_no)}/assets?name={name}", blob, "application/gzip"); return
        except urllib.error.HTTPError as e:
            if e.code == 422:          # same name already uploaded by an earlier, cut-off attempt: keep the new one under another name
                name = name.replace(".jsonl.gz", f"-{int(time.time())}.jsonl.gz")
            print("chunk upload retry", attempt, e.code, flush=True); time.sleep(10 * (attempt + 1))
        except Exception as e:
            print("chunk upload retry", attempt, repr(e)[:120], flush=True); time.sleep(10 * (attempt + 1))
    raise RuntimeError("chunk upload failed")

def git(*a, cwd=None):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, timeout=180)

BRANCH = f"{PREFIX}-progress-p{P}"
def store_progress(prog, done):
    blob_done = "\n".join(sorted(done))
    if LOCAL:
        os.makedirs(LOCAL, exist_ok=True); json.dump(prog, open(f"{LOCAL}/progress.json", "w"))
        with gzip.open(f"{LOCAL}/done.txt.gz", "wt") as f: f.write(blob_done)
        return
    d = tempfile.mkdtemp()
    json.dump(prog, open(f"{d}/progress.json", "w"))
    with gzip.open(f"{d}/done.txt.gz", "wt") as f: f.write(blob_done)
    url = f"https://x-access-token:{TOKEN}@github.com/{REPO}.git"
    git("init", "-q", "-b", BRANCH, cwd=d); git("add", "-A", cwd=d)
    git("-c", "user.name=catalog", "-c", "user.email=catalog@users.noreply.github.com", "commit", "-qm", f"p{P}: {prog['done']}/{prog['total']}", cwd=d)
    for attempt in range(4):
        if git("push", "-qf", url, BRANCH, cwd=d).returncode == 0: break
        time.sleep(5 * (attempt + 1))
    shutil.rmtree(d, ignore_errors=True)

def load_progress():
    if LOCAL:
        try: return json.load(open(f"{LOCAL}/progress.json")), set(gzip.open(f"{LOCAL}/done.txt.gz", "rt").read().split())
        except Exception: return {}, set()
    d = tempfile.mkdtemp(); url = f"https://x-access-token:{TOKEN}@github.com/{REPO}.git"
    if git("clone", "-q", "--depth=1", "-b", BRANCH, url, d).returncode != 0:
        shutil.rmtree(d, ignore_errors=True); return {}, set()
    try: return json.load(open(f"{d}/progress.json")), set(gzip.open(f"{d}/done.txt.gz", "rt").read().split())
    finally: shutil.rmtree(d, ignore_errors=True)

# ---------- listing ----------
def errs(stderr):
    """Lines that mean the listing may be incomplete: ERROR lines, and 'Incomplete data ... giving up' warnings."""
    return "\n".join(l for l in stderr.splitlines() if l.startswith("ERROR") or re.search(r"incomplete.*giv(e|ing) up", l, re.I))

def run_listing(args, work, on_entry):
    """Stream a yt-dlp flat listing; on_entry(e) returns False to stop early. Returns (stderr, stopped_early)."""
    err_lines, early = [], False
    p = subprocess.Popen(args, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    te = threading.Thread(target=lambda: err_lines.extend(p.stderr), daemon=True); te.start()
    for line in p.stdout:
        try: e = json.loads(line)
        except Exception: continue
        if not e.get("id"): continue
        if on_entry(e) is False: early = True; p.kill(); break
        if time.time() > hard_stop: p.kill(); raise TimeoutError("hard stop")
    try: p.wait(timeout=60)
    except subprocess.TimeoutExpired: p.kill()
    te.join(timeout=5)
    return "".join(err_lines), early


# ---------- fallback: the uploads playlist as the Android app sees it ----------
# For Shorts-heavy channels YouTube's web page shows the uploads playlist as a Shorts grid:
# no dates, no durations, and no next page after 100 (a known YouTube limit, noted in yt-dlp's own tests).
# The Android app gets the normal list: exact duration, "5.4K views • 12 hours ago", 20 per page, with a next page.
ANDROID = {"clientName": "ANDROID", "clientVersion": "20.10.38", "androidSdkVersion": 30, "hl": "en", "gl": "US"}
AGO = re.compile(r"(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago", re.I)
SEC = {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 7 * 86400, "month": 30 * 86400, "year": 365 * 86400}

def _find(o, k, out):
    if isinstance(o, dict):
        if k in o: out.append(o[k])
        for v in o.values(): _find(v, k, out)
    elif isinstance(o, list):
        for v in o: _find(v, k, out)
    return out

def _txt(x):
    if not x: return ""
    if "simpleText" in x: return x["simpleText"]
    return "".join(r.get("text", "") for r in x.get("runs", []))

def _browse(body):
    body = dict(body, context={"client": ANDROID})
    last = None
    for attempt in range(4):
        req = urllib.request.Request("https://www.youtube.com/youtubei/v1/browse?prettyPrint=false", data=json.dumps(body).encode(),
              headers={"Content-Type": "application/json", "User-Agent": "com.google.android.youtube/20.10.38 (Linux; U; Android 11) gzip"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r: return json.loads(r.read())
        except urllib.error.HTTPError as e:
            last = f"HTTP Error {e.code}"
            if e.code in (403, 429): raise RuntimeError("refused " + last)
        except Exception as e: last = repr(e)[:100]
        time.sleep(3 * (attempt + 1))
    raise RuntimeError("android browse failed: " + str(last))

def android_playlist(cid, on_entry):
    """Walk the uploads playlist with the Android layout. on_entry(dict) returns False to stop. Returns stopped_early."""
    j = _browse({"browseId": "VLUU" + cid[2:]}); pages = 0
    while True:
        pages += 1
        for pv in _find(j, "playlistVideoRenderer", []):
            vid = pv.get("videoId")
            if not vid: continue
            info = _txt(pv.get("videoInfo")); m = AGO.search(info); now = int(time.time())
            vm = re.search(r"([\d][\d.,]*)\s*(K|M|B)?\s+views?", info); vc = None
            if re.search(r"\bno views\b", info, re.I): vc = 0
            elif vm: vc = int(round(float(vm.group(1).replace(",", "")) * MULT.get(vm.group(2) or "", 1)))
            e = {"id": vid, "title": _txt(pv.get("title")), "duration": int(pv["lengthSeconds"]) if str(pv.get("lengthSeconds", "")).isdigit() else None,
                 "timestamp": now - int(m.group(1)) * SEC[m.group(2).lower()] if m else None, "view_count": vc, "date_text": m.group(0) if m else None}
            if on_entry(e) is False: return True
            if time.time() > hard_stop: raise TimeoutError("hard stop")
        toks = [c.get("continuation") for c in _find(j, "nextContinuationData", [])] + [c.get("token") for c in _find(j, "continuationCommand", [])]
        toks = [t for t in toks if t]
        if not toks or pages > 20000: return False
        j = _browse({"continuation": toks[0]})

BASE = [YTDLP, "--flat-playlist", "--lazy-playlist", "-j", "--js-runtimes", "node", "--socket-timeout", "30",
        "--retries", "5", "--extractor-retries", "3", "--extractor-args", "youtubetab:approximate_date"]

def channel(cid):
    """Returns (status, rows). status: ok | refused | error:<msg>"""
    t0 = time.time(); work = tempfile.mkdtemp()
    try:
        # 1. Shorts tab
        shorts = []
        def on_short(e):
            shorts.append({"v": e["id"], "ti": e.get("title"), "th": biggest_thumb(e)})
        err, _ = run_listing(BASE[:1] + ["--write-pages"] + BASE[1:] + [f"https://www.youtube.com/channel/{cid}/shorts"], work, on_short)
        tab_at = int(time.time())
        bad = errs(err)
        if bad:
            if not shorts and (NO_TAB.search(bad) or GONE.search(bad)): pass          # no Shorts tab / channel gone: a real answer
            elif REFUSED.search(bad): return "refused", []                          # refused, even part-way: redo, never save a cut list
            else: return "error:" + bad.strip().splitlines()[-1][:160], []
        tabviews = shorts_views_from_dumps(work) if shorts else {}
        for f in glob.glob(os.path.join(work, "*.dump")): os.remove(f)
        seen, uniq = set(), []
        for s in shorts:                                   # a tab can repeat an item across pages: keep the first
            if s["v"] not in seen: seen.add(s["v"]); uniq.append(s)
        shorts = uniq
        status = "gone" if GONE.search(bad) and not shorts else ("no_shorts" if not shorts else "ok")
        # 2. Uploads playlist, until every Short is found
        found, n_up, early, fell_back = {}, 0, False, False
        if shorts:
            want = {s["v"] for s in shorts}
            def on_upload(e):
                nonlocal n_up
                pos = n_up; n_up += 1
                if e["id"] in want and e["id"] not in found:
                    found[e["id"]] = {"pu": pos, "d": e.get("duration"), "ts": e.get("timestamp"), "vc": e.get("view_count"),
                                      "ti": e.get("title"), "at": int(time.time())}
                    if len(found) == len(want): return False
            err2, early = run_listing(BASE + [f"https://www.youtube.com/playlist?list=UU{cid[2:]}"], work, on_upload)
            bad2 = "" if early else errs(err2)                                      # killed on purpose = no error
            if bad2:
                if REFUSED.search(bad2): return "refused", []
                return "error:playlist " + bad2.strip().splitlines()[-1][:150], []
            undated = sum(1 for f in found.values() if f["ts"] is None)
            if (not early and len(found) < len(want)) or undated:              # Shorts grid (no dates / cut at 100): Android layout
                found2, n2 = {}, 0
                def on_android(e):
                    nonlocal n2
                    pos = n2; n2 += 1
                    if e["id"] in want and e["id"] not in found2:
                        found2[e["id"]] = {"pu": pos, "d": e["duration"], "ts": e["timestamp"], "vc": e["view_count"], "ti": e["title"],
                                           "at": int(time.time()), "dt": e["date_text"], "src": "android"}
                        if len(found2) == len(want): return False
                try: early2 = android_playlist(cid, on_android)
                except RuntimeError as ex:
                    if "refused" in str(ex): return "refused", []
                    return "error:android " + str(ex)[:150], []
                if len(found2) >= len(found):
                    found, early, n_up, fell_back = found2, early2, n2, True
            if len(found) < len(want) and not early: status = "ok_partial"     # some Shorts not in the playlist
        rows = []
        for i, s in enumerate(shorts):
            f = found.get(s["v"], {})
            rows.append({"k": "s", "v": s["v"], "c": cid, "ps": i, "pu": f.get("pu"), "ti": s["ti"] or f.get("ti"),
                         "d": f.get("d"), "ts": f.get("ts"), "vc": f.get("vc"), "vt": tabviews.get(s["v"]),
                         "th": s["th"], "at": f.get("at") or tab_at, **({"src": "android", "dt": f.get("dt")} if f.get("src") else {})})
        rows.append({"k": "c", "c": cid, "ns": len(shorts), "nm": len(found), "nu": n_up, "early": early, "st": status, "android": fell_back,
                     "at": tab_at, "sec": round(time.time() - t0, 1)})
        return "ok", rows
    finally:
        shutil.rmtree(work, ignore_errors=True)

# ---------- main ----------
try: IP = urllib.request.urlopen("https://api.ipify.org", timeout=10).read().decode().strip()
except Exception: IP = None
prev, done = load_progress()
ids = [l.strip() for l in open(IDS_FILE) if l.strip()]
mine = [c for c in ids if zlib.crc32(c.encode()) % NPARTS == PART]
errors = dict(prev.get("errors") or {})                       # channel -> error count
shelved = set(prev.get("shelved") or [])
todo = [c for c in mine if c not in done and c not in shelved]
print(f"runner IP {IP}; part {P}/{NPARTS}: {len(mine)} channels, {len(done)} done, {len(shelved)} shelved, {len(todo)} to do", flush=True)

lock = threading.Lock()
RUN = os.environ.get("GITHUB_RUN_ID", str(int(time.time())))
start = time.time(); deadline = start + MINUTES * 60; hard_stop = start + 340 * 60
rows, done_pending = [], set()
st = {"active": 0, "refused_row": 0, "stop": None, "refused": prev.get("refused", 0), "chunk": prev.get("chunks", 0),
      "shorts": prev.get("shorts", 0), "matched": prev.get("matched", 0), "with_vt": prev.get("with_vt", 0),
      "uploads_read": prev.get("uploads_read", 0), "status": dict(prev.get("status") or {}), "rows_now": 0, "chan_now": 0}
q = list(todo)

def worker(cid):
    try: res = channel(cid)
    except TimeoutError: res = None
    except Exception as e: res = ("error:" + repr(e)[:150], [])
    with lock:
        st["active"] -= 1
        if res is None: return                                 # cut off at the 6 h limit: redone next run
        status, out = res
        if status == "ok":
            rows.extend(out); done_pending.add(cid); st["refused_row"] = 0; st["chan_now"] += 1
            c = out[-1]; st["shorts"] += c["ns"]; st["matched"] += c["nm"]; st["uploads_read"] += c["nu"]
            st["with_vt"] += sum(1 for r in out if r["k"] == "s" and r["vt"] is not None)
            st["status"][c["st"]] = st["status"].get(c["st"], 0) + 1; st["rows_now"] += len(out) - 1
        elif status == "refused":
            st["refused"] += 1; st["refused_row"] += 1
            if st["refused_row"] >= STOP_AFTER and not st["stop"]:
                st["stop"] = f"{STOP_AFTER} refused channels in a row"; print("STOP:", st["stop"], flush=True)
        else:
            errors[cid] = errors.get(cid, 0) + 1; print("error", cid, status, flush=True)
            if errors[cid] >= MAX_ERRORS:
                shelved.add(cid); rows.append({"k": "c", "c": cid, "ns": None, "nm": None, "nu": None, "early": False,
                                               "st": "shelved", "err": status[:200], "at": int(time.time()), "sec": None})
            else: q.append(cid)                                # retry later in this run

hist = list(prev.get("history") or [])[-300:]
ips = [x for x in (prev.get("ip_history") or []) if x] + ([IP] if IP else [])

def save(final=False):
    with lock:
        batch, rows[:] = list(rows), []
        newly = set(done_pending); done_pending.clear()
        s = json.loads(json.dumps({k: v for k, v in st.items()}))
        sh, er = sorted(shelved), dict(errors)
    if batch:
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb") as g:
            for r in batch: g.write((json.dumps(r, ensure_ascii=False) + "\n").encode())
        store_chunk(st["chunk"] + 1, buf.getvalue())          # rows first ...
        st["chunk"] += 1
    done.update(newly)                                         # ... then mark channels done
    el = max(time.time() - start, 1)
    hist.append({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "done": len(done), "shorts": s["shorts"], "run": RUN})
    left = len(mine) - len(done) - len(sh)
    state = ("stopped: " + s["stop"]) if s["stop"] else ("finished" if left <= 0 else ("ended" if final else "running"))
    prog = {"saved_at": hist[-1]["t"], "run_started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(start)),
            "run_elapsed_min": round(el / 60, 1), "first_started_at": prev.get("first_started_at") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(start)),
            "runs": (prev.get("runs") or 0) + (1 if not hist[:-1] or hist[-2].get("run") != RUN else 0), "part": f"{P}/{NPARTS}", "total": len(mine), "done": len(done), "left": left,
            "shelved": sh, "errors": er, "refused": s["refused"], "shorts": s["shorts"], "matched": s["matched"],
            "with_vt": s["with_vt"], "uploads_read": s["uploads_read"], "status": s["status"],
            "channels_per_hour": round(s["chan_now"] / el * 3600), "shorts_per_hour": round(s["rows_now"] / el * 3600),
            "threads": THREADS, "ip": IP, "ip_history": ips[-50:], "chunks": st["chunk"], "state": state, "history": hist}
    store_progress(prog, done)
    print(json.dumps({k: v for k, v in prog.items() if k not in ("history", "errors", "shelved")}), flush=True)

ths, last = [], time.time()
while True:
    with lock:
        go = bool(q) and not st["stop"] and time.time() < deadline and time.time() < hard_stop - 20 * 60 and st["active"] < THREADS
        if go: cid = q.pop(0); st["active"] += 1
        busy = st["active"] > 0
    if go:
        t = threading.Thread(target=worker, args=(cid,), daemon=True); t.start(); ths.append(t)
    else:
        time.sleep(0.5)
        with lock: finished = not st["active"] and (not q or st["stop"] or time.time() >= deadline or time.time() >= hard_stop - 20 * 60)
        if finished: break
    if time.time() - last >= SAVE_SEC: save(); last = time.time()
    if time.time() > hard_stop + 60: break
save(final=True)
