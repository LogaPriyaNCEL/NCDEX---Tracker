#!/usr/bin/env python3
"""Collect NCDEX futures (and later spot / clearing) data for Jeera (Unjha), Turmeric, Coriander.

Each run downloads the full table for every contract (expiry) and merges it into data/<dataset>.json,
so history builds up and re-running is always safe.

  python fetch.py
"""
import io, json, re, sys, time, html, datetime as dt
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
      "Accept-Language": "en-IN,en;q=0.9"}

# NCDEX field name -> column heading shown on the website (order = table order)
FIELDS = [("symbol", "Product Name"), ("expiry_date", "Expiry Date"), ("date", "Date"),
          ("prev_close", "Prev. Close Price"), ("price_open", "Open Price"), ("price_high", "High Price"),
          ("price_low", "Low Price"), ("price_close", "Close Price"), ("price_vol", "Volume"),
          ("open_int", "Open Interest"), ("tot_traded_value", "Traded Value"), ("mkt_type", "Delivery Center")]

def strip_tags(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", str(s)))).strip()

def parse_date(s):
    for f in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try: return dt.datetime.strptime(s.strip(), f).date()
        except Exception: pass
    return None

class Rejected(Exception):
    pass

def get_token(sess, page_url):
    r = sess.get(page_url, headers=UA, timeout=60)
    r.raise_for_status()
    m = (re.search(r'<meta[^>]+name=["\']csrf-token["\'][^>]+content=["\']([^"\']+)', r.text)
         or re.search(r'content=["\']([^"\']+)["\'][^>]+name=["\']csrf-token["\']', r.text)
         or re.search(r'name=["\']_token["\'][^>]+value=["\']([^"\']+)', r.text))
    if not m:
        raise RuntimeError("could not find the security token on " + page_url)
    return m.group(1)

def candidate_expiries(ds):
    """One group per month. NCDEX contracts expire on the 20th, or the working day before it when the
    20th is a weekend or holiday (for example 18-Dec-2026 or 19-Mar-2027), so each group lists those days."""
    today = dt.datetime.now(IST).date()
    groups, seen = [], set()
    for off in range(-ds.get("months_back", 12), ds.get("months_ahead", 8) + 1):
        y, m = divmod(today.year * 12 + today.month - 1 + off, 12)
        top = dt.date(y, m + 1, ds.get("expiry_day", 20))
        g = [(top - dt.timedelta(n)) for n in range(0, 8)]
        g = [d.strftime("%d-%b-%Y") for d in g if d.weekday() < 5]
        groups.append(g); seen.update(g)
    groups += [[e] for e in ds.get("extra_expiries", []) if e not in seen]
    return groups

def fetch_contract(sess, ds, token, symbol, expiry):
    keys = [k for k, _ in FIELDS]
    rows, start, length = [], 0, 500
    while True:
        form = {"draw": "1", "start": str(start), "length": str(length),
                "search[value]": "", "search[regex]": "false",
                "order[0][column]": "2", "order[0][dir]": "desc",
                "_token": token, "instr_name": ds["instr_name"], "symbol": symbol, "expiry_date": expiry}
        for i, k in enumerate(keys):
            form.update({f"columns[{i}][data]": k, f"columns[{i}][name]": "",
                         f"columns[{i}][searchable]": "true", f"columns[{i}][orderable]": "true",
                         f"columns[{i}][search][value]": "", f"columns[{i}][search][regex]": "false"})
        hdr = {**UA, "X-CSRF-TOKEN": token, "X-Requested-With": "XMLHttpRequest",
               "Referer": ds["page_url"], "Origin": "https://www.ncdex.com", "Accept": "application/json, text/javascript, */*; q=0.01"}
        r = sess.post(ds["post_url"], data=form, headers=hdr, timeout=60)
        if r.status_code == 419:
            raise PermissionError("token expired")
        if r.status_code >= 500 or r.status_code in (400, 401, 403, 404, 422):
            raise Rejected(f"HTTP {r.status_code}: {strip_tags(r.text)[:200] or '(empty reply)'}")
        r.raise_for_status()
        js = r.json()
        chunk = js.get("data", [])
        rows += chunk
        total = int(js.get("recordsFiltered", js.get("recordsTotal", len(rows))) or 0)
        start += length
        if not chunk or start >= total:
            return rows

def run_datatable(cfg, ds):
    sess = requests.Session()
    token = get_token(sess, ds["page_url"])
    out, errors, empty, rejected, shown, tried = [], 0, 0, 0, 0, 0
    groups = candidate_expiries(ds)
    for c in cfg["commodities"]:
        got, contracts = 0, []
        for group in groups:                       # one group per month: try each possible expiry day
            for exp in group:
                tried += 1
                recs = None
                for attempt in range(3):
                    try:
                        recs = fetch_contract(sess, ds, token, c["symbol"], exp)
                        break
                    except PermissionError:
                        token = get_token(sess, ds["page_url"])
                    except Rejected as e:          # NCDEX has no such contract: do not retry
                        rejected += 1
                        if shown < 3:
                            print(f"  {c['id']} {exp}: NCDEX said {e}", file=sys.stderr); shown += 1
                        break
                    except Exception as e:
                        print(f"  {c['id']} {exp}: {e}", file=sys.stderr); errors += 1; time.sleep(2)
                if not recs:
                    empty += 1; continue
                for rec in recs:
                    row = {"_commodity": c["id"]}
                    for k, label in FIELDS:
                        row[label] = strip_tags(rec.get(k, ""))
                    for k, v in rec.items():                 # keep any extra fields NCDEX adds
                        if k not in dict(FIELDS): row[k] = strip_tags(v)
                    d = parse_date(row.get("Date", ""))
                    row["_date"] = d.isoformat() if d else ""
                    out.append(row); got += 1
                contracts.append(exp)
                time.sleep(0.5)
                break                              # found this month's contract; skip the other days
        print(f"[{ds['id']}] {c['name']}: {got} rows, contracts: {', '.join(contracts) or 'none'}")
    print(f"[{ds['id']}] {len(out)} rows total, {empty} empty tries ({rejected} refused by NCDEX), {errors} errors")
    if not out and tried and rejected == tried:
        raise RuntimeError("NCDEX refused every request. The request format probably differs from the browser's; send the Payload 'View source' text.")
    return out

def run_file(cfg, ds):
    import pandas as pd
    if ds["url"] == "FILL-ME": return []
    r = requests.get(ds["url"], headers=UA, timeout=60); r.raise_for_status()
    df = pd.read_csv(io.BytesIO(r.content), dtype=str).fillna("")
    today = dt.datetime.now(IST).date().isoformat()
    out = []
    for rec in df.to_dict("records"):
        text = " ".join(rec.values()).upper()
        cid = next((c["id"] for c in cfg["commodities"] for k in c["keywords"] if k in text), None)
        if cid: out.append({"_commodity": cid, "_date": today, **rec})
    return out

def run_edd(cfg, ds):
    """EDD wise stock position PDFs: download (if a URL is set), then read every PDF found."""
    import edd
    folder = ROOT / ds.get("pdf_dir", "reports/edd"); folder.mkdir(parents=True, exist_ok=True)
    url = ds.get("url", "FILL-ME")
    if url and url != "FILL-ME":
        today = dt.datetime.now(IST).date()
        for back in range(int(ds.get("days_back", 4)) + 1):
            d = today - dt.timedelta(back)
            if d.weekday() >= 5: continue
            target = folder / f"EDD_wise_stock_position_{d:%d%m%Y}.pdf"
            if target.exists(): continue
            try:
                r = requests.get(url.replace("{DD}", f"{d:%d}").replace("{MM}", f"{d:%m}").replace("{YYYY}", f"{d:%Y}"),
                                 headers=UA, timeout=60)
                if r.status_code == 200 and r.content.startswith(b"%PDF"):
                    target.write_bytes(r.content); print(f"[{ds['id']}] downloaded {target.name}")
                else:
                    print(f"[{ds['id']}] {d}: not available (HTTP {r.status_code})")
            except requests.RequestException as e:
                print(f"[{ds['id']}] {d}: {e}", file=sys.stderr)
    pdfs = sorted(set(folder.glob("*.pdf")) | set(p for p in ROOT.glob("*.pdf")))
    out = []
    for p in pdfs:
        try:
            d, rows = edd.parse_pdf(p); out += rows
            print(f"[{ds['id']}] {p.name}: report date {d}, {len(rows)} rows")
        except Exception as e:
            print(f"[{ds['id']}] skipped {p.name}: {e}", file=sys.stderr)
    return out

def merge(path, name, new_rows):
    store = json.loads(path.read_text()) if path.exists() else {"columns": [], "rows": []}
    for r in new_rows:
        for k in r:
            if not k.startswith("_") and k not in store["columns"]: store["columns"].append(k)
    keys = ("_commodity", "_date", "Commodity", "Location", "EDD", "Expiry Date")
    ident = lambda r: json.dumps({k: r[k] for k in keys if k in r}, sort_keys=True) if "Expiry Date" in r or "EDD" in r else json.dumps(r, sort_keys=True)
    index = {ident(r): r for r in store["rows"]}
    before = len(index)
    for r in new_rows:
        index[ident(r)] = r                                  # newer data replaces older
    store["rows"] = list(index.values()); store["name"] = name
    path.write_text(json.dumps(store, ensure_ascii=False))
    return len(index) - before

def main():
    cfg = json.loads((ROOT / "sources.json").read_text()); DATA.mkdir(exist_ok=True)
    if "--backfill" in sys.argv:                      # e.g. python fetch.py --backfill 120
        try:
            n = int(sys.argv[sys.argv.index("--backfill") + 1])
            for ds in cfg["datasets"]:
                if ds.get("type") == "edd_pdf": ds["days_back"] = n
        except (ValueError, IndexError): pass
    failed = False
    for ds in cfg["datasets"]:
        if not ds.get("enabled"): continue
        if ds.get("type") == "news":
            try:
                import news
                news.update(cfg, ds, DATA / "news.json")
            except Exception as e:                    # news problems must never stop the price data
                print(f"[{ds['id']}] FAILED: {e}", file=sys.stderr)
            continue
        if ds.get("type") == "top10":
            try:
                import top10
                rows = top10.update(DATA / "top10.json", int(ds.get("days_back", 0)))
                print(f"[{ds['id']}] {len(rows)} rows available")
            except Exception as e:
                print(f"[{ds['id']}] FAILED: {e}", file=sys.stderr); failed = True
            continue
        try:
            rows = (run_datatable(cfg, ds) if ds.get("type") == "datatable" else
                    run_edd(cfg, ds) if ds.get("type") == "edd_pdf" else run_file(cfg, ds))
        except Exception as e:
            print(f"[{ds['id']}] FAILED: {e}", file=sys.stderr); failed = True; continue
        if rows:
            print(f"[{ds['id']}] +{merge(DATA / (ds['id'] + '.json'), ds['name'], rows)} new rows saved")
        else:
            print(f"[{ds['id']}] no rows returned")
    idx = {"updated": dt.datetime.now(IST).isoformat(timespec="seconds"),
           "commodities": [{"id": c["id"], "name": c["name"]} for c in cfg["commodities"]],
           "datasets": [{"id": p.stem, "name": json.loads(p.read_text()).get("name", p.stem)}
                        for p in sorted(DATA.glob("*.json")) if p.stem != "index"]}
    (DATA / "index.json").write_text(json.dumps(idx, indent=1))
    if failed: sys.exit(1)

if __name__ == "__main__":
    main()
