#!/usr/bin/env python3
"""Download NCDEX futures / spot / clearing data for Jeera (Unjha), Turmeric, Coriander.
Keeps only rows for those commodities and appends them to data/<dataset>.json.

  python fetch.py                    # today (IST), weekdays only
  python fetch.py --date 2026-12-09  # one past day
  python fetch.py --days 30          # backfill the last 30 days
"""
import argparse, io, json, re, sys, time, datetime as dt
from pathlib import Path
import requests, pandas as pd

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
           "Referer": "https://www.ncdex.com/"}

def fmt(s, d, symbol=""):
    return (s.replace("{DD}", f"{d:%d}").replace("{MM}", f"{d:%m}").replace("{YYYY}", f"{d:%Y}")
             .replace("{YY}", f"{d:%y}").replace("{MON}", f"{d:%b}").replace("{SYMBOL}", symbol))

def download(ds, d, symbol=""):
    url = fmt(ds["url"], d, symbol)
    form = {k: fmt(v, d, symbol) for k, v in ds.get("form", {}).items()}
    for i in range(3):
        try:
            if ds.get("method", "GET").upper() == "POST":
                r = requests.post(url, data=form, headers=HEADERS, timeout=60)
            else:
                r = requests.get(url, headers=HEADERS, timeout=60)
            if r.status_code == 200 and r.content:
                return r
            if r.status_code in (403, 404):
                print(f"  {r.status_code} for {url}"); return None
        except requests.RequestException as e:
            print(f"  network error: {e}", file=sys.stderr)
        time.sleep(3 * (i + 1))
    return None

def to_frames(content, fmt_):
    if fmt_ == "csv":
        for enc in ("utf-8-sig", "latin-1"):
            try: return [pd.read_csv(io.BytesIO(content), dtype=str, encoding=enc, skip_blank_lines=True)]
            except Exception: pass
        return []
    if fmt_ in ("xls", "xlsx"):
        return list(pd.read_excel(io.BytesIO(content), dtype=str, sheet_name=None).values())
    if fmt_ == "html":
        return pd.read_html(io.StringIO(content.decode("utf-8", "ignore")))
    if fmt_ == "pdf":
        import pdfplumber
        out = []
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages:
                for t in page.extract_tables() or []:
                    rows = [[(c or "").strip() for c in r] for r in t if any(c for c in r)]
                    if len(rows) > 1: out.append(pd.DataFrame(rows[1:], columns=rows[0]))
        return out
    return []

def match_commodity(row_text, commodities):
    text = row_text.upper()
    pairs = sorted(((k.upper(), c["id"]) for c in commodities for k in c["keywords"]), key=lambda x: -len(x[0]))
    for k, cid in pairs:
        if k in text: return cid
    return None

def clean(df):
    df = df.copy()
    df.columns = [re.sub(r"\s+", " ", str(c)).strip() for c in df.columns]
    df = df.loc[:, ~df.columns.str.match(r"^Unnamed")]
    return df.fillna("").astype(str).apply(lambda s: s.str.strip())

def load_store(path):
    return json.loads(path.read_text()) if path.exists() else {"columns": [], "rows": []}

def run_day(cfg, d):
    for ds in cfg["datasets"]:
        if not ds.get("enabled") or ds["url"] == "FILL-ME":
            continue
        per_symbol = "{SYMBOL}" in ds["url"] or "{SYMBOL}" in json.dumps(ds.get("form", {}))
        targets = cfg["commodities"] if per_symbol else [None]
        new_rows, cols = [], []
        for c in targets:
            r = download(ds, d, c["symbol"] if c else "")
            if not r:
                print(f"[{ds['id']}] nothing for {d} {c['id'] if c else ''}"); continue
            for df in to_frames(r.content, ds.get("format", "csv")):
                df = clean(df)
                for rec in df.to_dict("records"):
                    cid = c["id"] if c else match_commodity(" ".join(rec.values()), cfg["commodities"])
                    if not cid: continue
                    row = {"_commodity": cid, "_date": d.isoformat(), **rec}
                    new_rows.append(row)
                    for k in rec:
                        if k not in cols: cols.append(k)
        if not new_rows:
            continue
        path = DATA / f"{ds['id']}.json"
        store = load_store(path)
        for k in cols:
            if k not in store["columns"]: store["columns"].append(k)
        seen = {json.dumps(r, sort_keys=True) for r in store["rows"]}
        added = 0
        for r in new_rows:
            key = json.dumps(r, sort_keys=True)
            if key not in seen: store["rows"].append(r); seen.add(key); added += 1
        store["name"] = ds["name"]
        path.write_text(json.dumps(store, ensure_ascii=False))
        print(f"[{ds['id']}] {d}: +{added} rows")

def write_index(cfg):
    idx = {"updated": dt.datetime.now(IST).isoformat(timespec="seconds"),
           "commodities": [{"id": c["id"], "name": c["name"]} for c in cfg["commodities"]],
           "datasets": [{"id": p.stem, "name": load_store(p).get("name", p.stem)}
                        for p in sorted(DATA.glob("*.json")) if p.stem != "index"]}
    (DATA / "index.json").write_text(json.dumps(idx, indent=1))

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--date"); ap.add_argument("--days", type=int)
    a = ap.parse_args()
    cfg = json.loads((ROOT / "sources.json").read_text()); DATA.mkdir(exist_ok=True)
    today = dt.datetime.now(IST).date()
    days = [dt.date.fromisoformat(a.date)] if a.date else [today - dt.timedelta(n) for n in range(a.days or 1)][::-1]
    for d in days:
        if d.weekday() >= 5: print(f"{d}: weekend, skipped"); continue
        run_day(cfg, d)
    write_index(cfg)

if __name__ == "__main__":
    main()
