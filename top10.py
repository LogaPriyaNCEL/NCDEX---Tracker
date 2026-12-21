#!/usr/bin/env python3
"""Collect NCDEX's anonymous Top 10 client OI disclosure PDFs."""
import datetime as dt
import json
import re
from pathlib import Path
import requests
import pdfplumber

BASE = "https://www.ncdex.com/downloads/Client_OI/pdf/Top%2010%20Trading%20Clients%20In%20Order%20Of%20Maximum%20OI_{date}.pdf"
UA = {"User-Agent": "Mozilla/5.0"}
MAP = {
    "JEERA": "JEERA", "TURMERIC": "TURMERIC",
    "CORIANDER": "CORIANDER", "PEPPER": "PEPPER"
}

def parse_pdf(path):
    rows = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            for table in (page.extract_tables() or []):
                commodity = None
                for raw in table:
                    cells = [(c or "").strip() for c in raw]
                    line = " ".join(cells).upper()
                    found = next((k for k in MAP if re.search(r"\\b"+k+r"\\b", line)), None)
                    if found:
                        commodity = found
                    nums = [re.sub(r"[^0-9]", "", c) for c in cells]
                    nums = [n for n in nums if n]
                    rank_idx = next((i for i,n in enumerate(nums) if n.isdigit() and 1 <= int(n) <= 10), None)
                    if not commodity or rank_idx is None or len(nums) < rank_idx+3:
                        continue
                    rank = int(nums[rank_idx])
                    long_qty, short_qty = int(nums[-2]), int(nums[-1])
                    if long_qty < 0 or short_qty < 0:
                        continue
                    rows.append({"_date": path.stem[-8:][4:8]+"-"+path.stem[-8:][2:4]+"-"+path.stem[-8:][:2],
                                 "_commodity": commodity, "rank": rank,
                                 "long_qty": long_qty, "short_qty": short_qty})
    return rows

def update(output, days_back=0):
    output.parent.mkdir(parents=True, exist_ok=True)
    store = json.loads(output.read_text()) if output.exists() else {"name":"Top 10 trading clients – position movement","rows":[]}
    by_key = {(r["_date"],r["_commodity"],r["rank"]):r for r in store.get("rows",[])}
    today = dt.date.today()
    dates = [today-dt.timedelta(days=i) for i in range(max(0,days_back)+1)]
    session = requests.Session()
    for day in dates:
        if day.weekday() >= 5:
            continue
        stamp = day.strftime("%d%m%Y")
        url = BASE.format(date=stamp)
        try:
            resp = session.get(url, headers=UA, timeout=45)
            if resp.status_code != 200 or not resp.content.startswith(b"%PDF"):
                continue
            tmp = output.parent / ("Top10_"+stamp+".pdf")
            tmp.write_bytes(resp.content)
            parsed = parse_pdf(tmp)
            tmp.unlink(missing_ok=True)
            for row in parsed:
                by_key[(row["_date"],row["_commodity"],row["rank"])] = row
            print(f"[top10] {day}: {len(parsed)} spice rows")
        except Exception as exc:
            print(f"[top10] {day}: {exc}")
    store["rows"] = sorted(by_key.values(), key=lambda r:(r["_date"],r["_commodity"],r["rank"]))
    store["updated"] = dt.datetime.now(dt.timezone.utc).isoformat()
    output.write_text(json.dumps(store, ensure_ascii=False))
    return store["rows"]

if __name__ == "__main__":
    update(Path("data/top10.json"), 0)
