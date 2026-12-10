#!/usr/bin/env python3
"""Download NCDEX PDF reports for a date and convert EVERYTHING in them to JSON.

Usage:  python scripts/fetch_and_parse.py            # today (IST), weekdays only
        python scripts/fetch_and_parse.py --date 2026-12-09   # backfill a day
"""
import argparse, json, re, sys, time, datetime as dt
from pathlib import Path
from urllib.parse import urljoin
import requests, pdfplumber

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
    "Accept": "application/pdf,text/html,*/*",
    "Referer": "https://ncdex.com/",
}
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

def fmt(tpl, d):
    return (tpl.replace("{DD}", f"{d:%d}").replace("{MM}", f"{d:%m}")
               .replace("{YYYY}", f"{d:%Y}").replace("{YY}", f"{d:%y}")
               .replace("{MON}", f"{d:%b}").replace("{mon}", f"{d:%b}".lower()))

def get(url, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, headers=HEADERS, timeout=60)
            if r.status_code == 200:
                return r
            if r.status_code in (404, 403):
                return None
        except requests.RequestException as e:
            print(f"  network error: {e}", file=sys.stderr)
        time.sleep(3 * (i + 1))
    return None

def resolve_urls(rep, d):
    if rep.get("url"):
        return [fmt(rep["url"], d)]
    page = get(rep["listing_page"])
    if not page:
        return []
    links = re.findall(rep.get("link_regex", r'href="([^"]+\.pdf)"'), page.text, re.I)
    wanted = [fmt(x, d) for x in rep.get("must_contain_date_formats", [])]
    out = []
    for l in links:
        if not wanted or any(w.lower() in l.lower() for w in wanted):
            out.append(urljoin(rep["listing_page"], l))
    return out

def clean(cell):
    return re.sub(r"\s+", " ", cell).strip() if isinstance(cell, str) else ""

def parse_pdf(path):
    pages = []
    with pdfplumber.open(path) as pdf:
        for n, page in enumerate(pdf.pages, 1):
            tables = []
            for t in page.extract_tables() or []:
                rows = [[clean(c) for c in row] for row in t if any(clean(c) for c in row)]
                if rows:
                    tables.append(rows)
            if not tables:  # fallback: text-aligned tables
                for t in page.extract_tables({"vertical_strategy": "text", "horizontal_strategy": "text"}) or []:
                    rows = [[clean(c) for c in row] for row in t if any(clean(c) for c in row)]
                    if len(rows) > 1:
                        tables.append(rows)
            pages.append({"page": n, "text": page.extract_text() or "", "tables": tables})
    return pages

def rebuild_index():
    idx = {"updated": dt.datetime.now(IST).isoformat(timespec="seconds"), "dates": {}, "reports": {}}
    cfg = json.loads((ROOT / "config/reports.json").read_text())
    for r in cfg["reports"]:
        idx["reports"][r["id"]] = r["name"]
    for day in sorted(DATA.glob("20??-??-??")):
        files = sorted(p.stem for p in day.glob("*.json"))
        if files:
            idx["dates"][day.name] = files
            for f in files:  # keep names for reports removed from config
                idx["reports"].setdefault(f, f)
    (DATA / "index.json").write_text(json.dumps(idx, indent=1))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    a = ap.parse_args()
    d = dt.date.fromisoformat(a.date) if a.date else dt.datetime.now(IST).date()
    if d.weekday() >= 5:
        print(f"{d} is a weekend - nothing to do."); rebuild_index(); return
    cfg = json.loads((ROOT / "config/reports.json").read_text())
    out = DATA / d.isoformat(); out.mkdir(parents=True, exist_ok=True)
    got = 0
    for rep in cfg["reports"]:
        if rep.get("enabled") is False or "REPLACE-WITH" in rep.get("url", ""):
            continue
        target = out / f"{rep['id']}.json"
        if target.exists():
            continue
        urls = resolve_urls(rep, d)
        if not urls:
            print(f"[{rep['id']}] not published yet / not found for {d}")
            continue
        for i, url in enumerate(urls):
            r = get(url)
            if not r or not r.content.startswith(b"%PDF"):
                print(f"[{rep['id']}] no PDF at {url}"); continue
            suffix = "" if i == 0 else f"-{i+1}"
            pdf_path = out / f"{rep['id']}{suffix}.pdf"
            pdf_path.write_bytes(r.content)
            try:
                pages = parse_pdf(pdf_path)
            except Exception as e:
                print(f"[{rep['id']}] parse failed: {e}", file=sys.stderr); continue
            (out / f"{rep['id']}{suffix}.json").write_text(json.dumps({
                "id": rep["id"] + suffix, "name": rep["name"], "date": d.isoformat(),
                "source_url": url, "pdf": f"data/{d.isoformat()}/{pdf_path.name}",
                "fetched_at": dt.datetime.now(IST).isoformat(timespec="seconds"),
                "pages": pages}, ensure_ascii=False))
            got += 1; print(f"[{rep['id']}] saved {len(pages)} pages")
    if not any(out.iterdir()):
        out.rmdir()
    rebuild_index()
    print(f"done: {got} report(s) for {d}")

if __name__ == "__main__":
    main()
