"""Collect headlines and links about Jeera, Turmeric and Coriander from public news feeds.

Only the headline, the publisher's name, the date and the link are stored. Nothing is copied from the articles.
"""
import json, re, sys, time, datetime as dt
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote
import xml.etree.ElementTree as ET
import requests

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
ANALYSIS = re.compile(r"outlook|forecast|analysis|analyst|view\b|report|technical|weekly|daily|trend|expected|estimate|survey|demand|supply|crop|output|production|acreage|sowing|export|stocks?\b", re.I)

def google_url(q, days):
    return f"https://news.google.com/rss/search?q={quote(q + f' when:{days}d')}&hl=en-IN&gl=IN&ceid=IN:en"

def parse_feed(xml_text):
    out = []
    root = ET.fromstring(xml_text)
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        src = it.find("source")
        source = (src.text or "").strip() if src is not None else ""
        if source and title.endswith(" - " + source):          # Google appends " - Publisher"
            title = title[: -(len(source) + 3)].strip()
        try:
            when = parsedate_to_datetime(it.findtext("pubDate")).astimezone(dt.timezone.utc)
        except Exception:
            continue
        if title and link.startswith("http"):
            out.append({"title": title, "link": link, "source": source or re.sub(r"^https?://(www\.)?", "", link).split("/")[0],
                        "published": when.isoformat(timespec="seconds")})
    return out

def get(url, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=45)
            if r.status_code == 200 and r.text.strip():
                return r.text
            if r.status_code in (403, 404):
                print(f"  HTTP {r.status_code}: {url[:90]}", file=sys.stderr); return None
        except requests.RequestException as e:
            print(f"  network error: {e}", file=sys.stderr)
        time.sleep(2 * (i + 1))
    return None

def update(cfg, ds, path):
    path = Path(path)
    days = int(ds.get("max_age_days", 90))
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    trusted = [t.lower() for t in ds.get("trusted", [])]
    kw = {c["id"]: [k.lower() for k in ds["keywords"][c["id"]]] for c in cfg["commodities"] if c["id"] in ds.get("keywords", {})}
    old = json.loads(path.read_text()) if path.exists() else {"items": []}
    items = {(i["link"], i["commodity"]): i for i in old.get("items", [])}
    fetched = 0
    recent = int(ds.get("recent_days", 2))             # a second, very recent search, so today's stories are not crowded out
    jobs = []
    for cid, qs in ds.get("queries", {}).items():
        for q in qs:
            jobs.append((cid, google_url(q, min(days, 90))))
            if recent and recent < days:
                jobs.append((cid, google_url(q, recent)))
    jobs += [(None, u) for u in ds.get("extra_feeds", [])]
    for cid, url in jobs:
        text = get(url)
        if not text:
            continue
        try:
            found = parse_feed(text)
        except ET.ParseError as e:
            print(f"  could not read feed: {e}", file=sys.stderr); continue
        for it in found:
            low = it["title"].lower()
            ids = [c for c, ks in kw.items() if any(k in low for k in ks)]     # headline must name the commodity
            if not ids:
                continue
            for c in ([cid] if cid in ids else ids):
                rec = items.get((it["link"], c), {})
                rec.update(it); rec["commodity"] = c
                rec["trusted"] = any(t in it["source"].lower() for t in trusted)
                rec["kind"] = "Analysis" if ANALYSIS.search(it["title"]) else "News"
                items[(it["link"], c)] = rec
                fetched += 1
        time.sleep(1)
    keep = [i for i in items.values() if dt.datetime.fromisoformat(i["published"]) >= cutoff]
    keep.sort(key=lambda i: i["published"], reverse=True)
    keep = keep[: int(ds.get("max_items", 500))]
    path.write_text(json.dumps({"name": ds["name"], "kind": "news", "updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                                "items": keep}, ensure_ascii=False))
    print(f"[{ds['id']}] {fetched} matching headlines seen, {len(keep)} kept")
    return len(keep)
