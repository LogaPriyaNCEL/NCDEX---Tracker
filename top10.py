#!/usr/bin/env python3
"""Collect NCDEX anonymous Top 10 client OI disclosures."""
import datetime as dt, json, re
from pathlib import Path
import requests, pdfplumber
BASE="https://www.ncdex.com/downloads/Client_OI/pdf/Top%2010%20Trading%20Clients%20In%20Order%20Of%20Maximum%20OI_{date}.pdf"
TARGETS={"JEERA":"JEERA","TURMERIC":"TURMERIC","CORIANDER":"CORIANDER"}
# Every commodity heading in the NCDEX report must reset the active section.
# Otherwise rows from KAPAS (or another preceding commodity) can be labelled JEERA.
ALL_COMMODITIES=("CASTOR_SEED_NEW","CORIANDER","COTTON_CAKE","COTTON","GUARGUM5","GUARSEED10","JEERA","KAPAS","PEPPER","STEELSCRAP","TURMERIC","WEATHER_DERIVATIVES_RAINCHENNAI")
def parse_pdf(path):
    text="\n".join(p.extract_text() or "" for p in pdfplumber.open(path).pages)
    dm=re.search(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})",text)
    if not dm: return []
    report_date=dt.datetime.strptime(dm.group(0),"%d-%b-%Y").date().isoformat()
    rows=[]; commodity=None
    for line in text.splitlines():
        upper=line.upper()
        heading=re.match(r"^\s*([A-Z0-9_]+)\b",upper)
        if heading:
            name=heading.group(1)
            if name.startswith("WEATHER_DERIV"):
                # NCDEX PDF text extraction can wrap this heading across lines
                # (WEATHER_DERIV / ATIVES_RAINCHENNAI). Reset immediately so
                # its rank-1 row is never attributed to the preceding commodity.
                commodity=None
            elif name in ALL_COMMODITIES:
                commodity=name if name in TARGETS else None
        m=re.search(r"(?<!\d)(10|[1-9])\s+([\d,]+)\s+([\d,]+)\s*$",line)
        if m and commodity:
            rank=int(m.group(1)); long_qty=int(m.group(2).replace(",","")); short_qty=int(m.group(3).replace(",",""))
            rows.append({"_date":report_date,"_commodity":commodity,"rank":rank,"long_qty":long_qty,"short_qty":short_qty})
    # de-duplicate any repeated page extraction rows
    return list({(r["_date"],r["_commodity"],r["rank"]):r for r in rows}.values())
def update(output,days_back=0):
    output.parent.mkdir(parents=True,exist_ok=True)
    store=json.loads(output.read_text()) if output.exists() else {"name":"Top 10 client positions","rows":[]}
    index={(r["_date"],r["_commodity"],r["rank"]):r for r in store.get("rows",[])}
    today=dt.date.today(); session=requests.Session()
    for i in range(max(0,days_back)+1):
        day=today-dt.timedelta(days=i)
        if day.weekday()>=5: continue
        stamp=day.strftime("%d%m%Y")
        try:
            resp=session.get(BASE.format(date=stamp),headers={"User-Agent":"Mozilla/5.0"},timeout=45)
            if resp.status_code!=200 or not resp.content.startswith(b"%PDF"): continue
            tmp=output.parent/("top10_"+stamp+".pdf"); tmp.write_bytes(resp.content)
            parsed=parse_pdf(tmp); tmp.unlink(missing_ok=True)
            if parsed:
                report_date=parsed[0]["_date"]
                # Replace all target-commodity rows for this report date, including
                # previously misclassified values from older parser versions.
                index={k:v for k,v in index.items() if not (k[0]==report_date and k[1] in TARGETS)}
                for row in parsed:index[(row["_date"],row["_commodity"],row["rank"])]=row
            print(f"[top10] {day}: {len(parsed)} rows")
        except Exception as exc: print(f"[top10] {day}: {exc}")
    store["rows"]=sorted(index.values(),key=lambda r:(r["_date"],r["_commodity"],r["rank"]))
    store["updated"]=dt.datetime.now(dt.timezone.utc).isoformat()
    output.write_text(json.dumps(store,ensure_ascii=False))
    return store["rows"]
if __name__=="__main__": update(Path("data/top10.json"))
