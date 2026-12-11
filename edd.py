"""Reader for the NCCL 'EDD wise stock position' PDF (Jeera, Turmeric, Coriander only)."""
import re, datetime as dt
from pathlib import Path
import pdfplumber

MONTHS = {m: i for i, m in enumerate(["jan","feb","mar","apr","may","jun","jul","aug","sep","oct","nov","dec"], 1)}

def group(name):
    n = name.upper().strip()
    if n.startswith("JEERA"): return "JEERA"
    if n.startswith("CORIANDER"): return "CORIANDER"
    if n.startswith("TURMERIC"): return "TURMERIC"
    return None

def parse_edd_date(s):
    m = re.match(r"(\d{1,2})-([A-Za-z]{3})-(\d{2,4})$", s.strip())
    if not m: return None
    y = int(m.group(3)); y = y + 2000 if y < 100 else y
    try: return dt.date(y, MONTHS[m.group(2).lower()], int(m.group(1)))
    except Exception: return None

def report_date(text, filename=""):
    m = re.search(r"as on\s+([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", text or "")
    if m:
        mon = MONTHS.get(m.group(1)[:3].lower())
        if mon: return dt.date(int(m.group(3)), mon, int(m.group(2)))
    m = re.search(r"(\d{2})(\d{2})(\d{4})", filename)
    if m:
        try: return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except Exception: pass
    return None

def num(s):
    try: return float(str(s).replace(",", "").strip())
    except Exception: return None

def parse_pdf(path):
    """Return (report_date, rows). Each row is ready to store."""
    path = Path(path)
    rows_raw, text_all = [], ""
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            text_all += (page.extract_text() or "") + "\n"
            for t in page.extract_tables() or []:
                for r in t:
                    r = [(c or "").strip() for c in r]
                    if len(r) >= 5: rows_raw.append(r[:5])
    if not rows_raw:                                  # fallback: read the text lines
        for line in text_all.splitlines():
            m = re.match(r"^(.*?)\s+(\S+)\s+(\d{1,2}-[A-Za-z]{3}-\d{2,4})\s+(\w+)\s+([\d,\.]+)$", line.strip())
            if m: rows_raw.append(list(m.groups()))
    d = report_date(text_all, path.name)
    if not d: raise ValueError(f"{path.name}: could not find the report date")
    out = []
    for com, loc, edd, unit, qty in rows_raw:
        g = group(com)
        e = parse_edd_date(edd)
        q = num(qty)
        if not g or not e or q is None or "total" in com.lower(): continue
        out.append({"_commodity": g, "_date": d.isoformat(), "Commodity": com, "Location": loc,
                    "EDD": edd, "_edd": e.isoformat(), "Unit": unit, "Quantity": f"{q:g}"})
    return d, out
