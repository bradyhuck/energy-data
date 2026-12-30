#!/usr/bin/env python3
"""Reads USDA's monthly WASDE text file and updates data/energy/wasde_ethanol.json
(corn used for ethanol, current marketing year). Same method as the export sales job:
same USDA text file, column matched by marketing-year label, release date from the
'Approved by the World Agricultural Outlook Board' line, previous value kept with a warning
if the number cannot be read. Public USDA data only. No keys. Keeps gal_per_bu and denaturant_share."""
import argparse, datetime as dt, json, os, re, sys, time, urllib.error, urllib.request

WASDE_URL = "https://www.usda.gov/oce/commodity/wasde/wasde{mm}{yy}.txt"
UA = {"User-Agent": "EmpowerAgEnergyHub/1.0 (public USDA data; contact empoweragtrading.com)"}
RANGE = (3500, 8000)


def fetch(url, tries=3):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return r.read().decode("latin-1")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            last = e
        except Exception as e:
            last = e
        time.sleep(5 * (i + 1))
    raise RuntimeError(f"download failed: {url}: {last}")


def my_label(today):
    y = today.year if today.month >= 9 else today.year - 1
    return f"{y}/{(y + 1) % 100:02d}"


def parse(text, label):
    m = re.search(r"U\.S\. Feed Grains? and Corn Supply and Use", text)
    if not m:
        raise ValueError("corn table not found")
    seg = text[m.end():m.end() + 12000]
    lines = seg.splitlines()
    hdr = next((re.findall(r"\d{4}/\d{2}", l) for l in lines[:14] if len(re.findall(r"\d{4}/\d{2}", l)) >= 3), None)
    if not hdr:
        raise ValueError("marketing-year header not found")
    if label not in hdr:
        raise ValueError(f"{label} not in the table header {hdr}")
    for l in lines:
        mm = re.match(r"^\s*Ethanol\s*&\s*by-products\s*\d?/?\s+((?:[\d,]+\s+)*[\d,]+)\s*$", l)
        if mm:
            toks = mm.group(1).split()
            if len(toks) != len(hdr):
                raise ValueError(f"row has {len(toks)} numbers but header has {len(hdr)} columns")
            idx = [i for i, y in enumerate(hdr) if y == label][-1]
            return int(toks[idx].replace(",", ""))
    raise ValueError("'Ethanol & by-products' row not found")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/energy/wasde_ethanol.json")
    ap.add_argument("--today", default=None)
    ap.add_argument("--file", default=None, help="read this text file instead of USDA (tests)")
    ap.add_argument("--month", default=None, help="MM/YY label for --file")
    a = ap.parse_args()
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    label = my_label(today)
    old = json.load(open(a.out)) if os.path.exists(a.out) else {}
    try:
        if a.file:
            text = open(a.file, encoding="latin-1").read(); mm, yy = a.month.split("/")
        else:
            text, d = None, today.replace(day=1)
            for _ in range(3):
                mm, yy = f"{d.month:02d}", f"{d.year % 100:02d}"
                text = fetch(WASDE_URL.format(mm=mm, yy=yy))
                if text:
                    break
                d = (d - dt.timedelta(days=1)).replace(day=1)
            if not text:
                raise RuntimeError("WASDE text file not found for the last three months")
        bu = parse(text, label)
        if not RANGE[0] <= bu <= RANGE[1]:
            raise ValueError(f"value {bu} outside the expected range {RANGE}")
        if old.get("marketing_year") == label and old.get("corn_for_ethanol_mil_bu") and abs(bu / old["corn_for_ethanol_mil_bu"] - 1) > 0.12:
            raise ValueError(f"value {bu} is more than 12% from the published {old['corn_for_ethanol_mil_bu']}")
    except (ValueError, RuntimeError) as e:
        print(f"WARNING: WASDE ethanol not updated, kept previous value ({e})")
        return
    months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
    month_name = f"{months[int(mm) - 1]} 20{yy}"
    rel = re.search(r"Approved by the World Agricultural Outlook Board\s+([A-Z][a-z]+ \d{1,2}, \d{4})", text)
    note = f"USDA WASDE, approved {rel.group(1)}" if rel else f"USDA WASDE, {month_name}"
    new = dict(old)
    new.update({"source": note, "marketing_year": label, "marketing_year_start": f"{label[:4]}-09-01",
                "wasde_month": month_name, "corn_for_ethanol_mil_bu": bu,
                "gal_per_bu": old.get("gal_per_bu", 2.9), "denaturant_share": old.get("denaturant_share", 0.025)})
    keys = ["source", "marketing_year", "wasde_month", "corn_for_ethanol_mil_bu", "marketing_year_start", "gal_per_bu", "denaturant_share"]
    if all(old.get(k) == new[k] for k in keys):
        print("WASDE ethanol: nothing new"); return
    new["updated"] = today.isoformat()
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(new, f, indent=2); f.write("\n")
    print(f"WASDE ethanol: {month_name}, {label}, {bu} million bu")


if __name__ == "__main__":
    main()
