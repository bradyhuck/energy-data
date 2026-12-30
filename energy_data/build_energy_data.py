#!/usr/bin/env python3
"""Energy Hub data job (public U.S. Energy Information Administration data).

Reads weekly petroleum and ethanol series from the EIA open data API (free key, read only from the
EIA_API_KEY environment variable, never written anywhere), checks them, and writes JSON into data/energy/:
  energy_weekly.json   all series, weekly, from 2010 on
  energy_status.json   last run time, latest week per series, warnings, EIA's own description of each series

Series marked required must load and pass the checks or nothing is written (exit 1). Optional series are
skipped with a warning when they fail, and the rest is still published. Exit codes: 0 = published or nothing new,
1 = check failed (nothing written), 2 = could not reach the EIA API or the key was refused.
Standard library only.
"""
import argparse, datetime as dt, json, os, re, sys, time
import urllib.error, urllib.request
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")
API = "https://api.eia.gov/v2/seriesid/PET.{sid}.W"
UA = {"User-Agent": "EmpowerAgEnergyHub/1.0 (public EIA data; contact empoweragtrading.com)"}
START = "2010-01-01"

# key, EIA series id, sector, kind, words that must appear in EIA's description, required
SERIES = [
    ("eth_prod",   "W_EPOOXE_YOP_NUS_MBBLD", "ethanol",  "production", ["ethanol"],   True),
    ("eth_stocks", "W_EPOOXE_SAE_NUS_MBBL",  "ethanol",  "stocks",     ["ethanol"],   True),
    ("dist_prod",  "WDIRPUS2",               "diesel",   "production", ["distillate"], False),
    ("dist_stocks","WDISTUS1",               "diesel",   "stocks",     ["distillate"], True),
    ("dist_price", "EMD_EPD2D_PTE_NUS_DPG",  "diesel",   "price",      ["diesel"],     False),
    ("gas_prod",   "WGFRPUS2",               "gasoline", "production", ["gasoline"],   False),
    ("gas_stocks", "WGTSTUS1",               "gasoline", "stocks",     ["gasoline"],   False),
    ("gas_supplied","WGFUPUS2",              "gasoline", "demand",     ["gasoline"],   False),
    ("gas_price",  "EMM_EPMR_PTE_NUS_DPG",   "gasoline", "price",      ["gasoline"],   False),
    ("crude_prod", "WCRFPUS2",               "crude",    "production", ["crude"],      False),
    ("crude_stocks","WCESTUS1",              "crude",    "stocks",     ["crude"],      False),
    ("crude_util", "WPULEUS3",               "crude",    "utilization",["utilization"],False),
    ("crude_price","RWTC",                   "crude",    "price",      ["wti", "cushing"], False),
]


class Fail(Exception):
    def __init__(self, msg, code=1):
        super().__init__(msg)
        self.code = code


def log(*a):
    print(*a, flush=True)


ROUTES = ["petroleum/sum/sndw", "petroleum/stoc/wstk", "petroleum/cons/wpsup", "petroleum/pnp/wiup", "petroleum/pri/gnd", "petroleum/pri/spt"]
UAS = [
    {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
     "Accept": "application/json,text/plain,*/*", "Accept-Language": "en-US,en;q=0.9"},
    UA,
]


def _fetch(url, key):
    """One URL, trying a browser-style header set first. Returns (status, json or None, body text)."""
    last = (0, None, "")
    for hdr in UAS:
        for i in range(3):
            try:
                req = urllib.request.Request(url, headers=hdr)
                with urllib.request.urlopen(req, timeout=60) as r:
                    txt = r.read().decode("utf-8", "replace")
                    return (200, json.loads(txt), txt)
            except urllib.error.HTTPError as e:
                try:
                    body = e.read().decode("utf-8", "replace")[:300].replace(key, "[key]")
                except Exception:
                    body = ""
                last = (e.code, None, body)
                if e.code in (400, 401, 403, 404):
                    break
                time.sleep(5 * (i + 1))
            except Exception as e:
                last = (0, None, type(e).__name__)
                time.sleep(5 * (i + 1))
    return last


def probe():
    """Only after a refusal: report which EIA web addresses this runner can reach (no key used)."""
    for u in ["https://api.eia.gov/v2/", "https://www.eia.gov/opendata/bulk/PET.zip", "https://www.eia.gov/dnav/pet/hist_xls/WCESTUS1w.xls",
              "https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?n=PET&s=WCESTUS1&f=W", "https://www.eia.gov/petroleum/supply/weekly/"]:
        for hdr in UAS:
            try:
                req = urllib.request.Request(u, headers=hdr, method="GET")
                with urllib.request.urlopen(req, timeout=30) as r:
                    r.read(2000)
                    log("PROBE", u, "->", r.status)
            except urllib.error.HTTPError as e:
                log("PROBE", u, "->", e.code)
            except Exception as e:
                log("PROBE", u, "->", type(e).__name__)
            break


def api_get(sid, key, local_dir):
    if local_dir:
        p = os.path.join(local_dir, f"PET_{sid}_W.json")
        if not os.path.exists(p):
            return None
        return json.load(open(p))
    st, js, body = _fetch(API.format(sid=sid) + "?api_key=" + key + "&length=5000", key)
    if st == 200 and js is not None:
        return js
    first = (st, body)
    # fallback: the standard v2 routes, which use the same series ids
    for route in ROUTES:
        url = ("https://api.eia.gov/v2/" + route + "/data/?api_key=" + key + "&frequency=weekly&data[0]=value&facets[series][]=" + sid
               + "&sort[0][column]=period&sort[0][direction]=desc&length=5000")
        st2, js2, body2 = _fetch(url, key)
        if st2 == 200 and js2 and (js2.get("response", {}).get("data") or []):
            log(f"{sid}: read from {route} (the seriesid route returned HTTP {first[0]})")
            return js2
    if first[0] in (401, 403):
        probe()
        raise Fail(f"EIA API refused the request (HTTP {first[0]}) for {sid}; key length {len(key)}; EIA said: {first[1]}", 2)
    if first[0] == 404:
        return None
    raise Fail(f"EIA API error HTTP {first[0]} for {sid}", 2)


def parse(sid, payload):
    """Return (description, units, [(date, value)...]) sorted by date, or raise Fail."""
    if not isinstance(payload, dict) or "response" not in payload:
        raise Fail(f"{sid}: unexpected EIA response")
    rows = payload["response"].get("data") or []
    out, desc, units = {}, "", ""
    for r in rows:
        p = str(r.get("period", ""))[:10]
        v = r.get("value")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", p) or v in (None, "", "NA", "-", "--"):
            continue
        try:
            fv = float(v)
        except ValueError:
            continue
        out[p] = fv
        desc = desc or str(r.get("series-description") or r.get("seriesDescription") or "")
        units = units or str(r.get("units") or "")
    if not out:
        raise Fail(f"{sid}: no data rows")
    return desc, units, sorted(out.items())


def check(key, sid, words, desc, rows):
    if desc and not all(w.lower() in desc.lower() for w in words[:1]) and not any(w.lower() in desc.lower() for w in words):
        raise Fail(f"{key} ({sid}): EIA describes this series as '{desc}', which does not match what was expected ({'/'.join(words)})")
    ds = [dt.date.fromisoformat(d) for d, _ in rows]
    if len(set(ds)) != len(ds):
        raise Fail(f"{key}: duplicate dates")
    if any((b - a).days < 1 for a, b in zip(ds, ds[1:])):
        raise Fail(f"{key}: dates out of order")
    gaps = [(a, b) for a, b in zip(ds, ds[1:]) if (b - a).days > 14]
    if gaps:
        raise Fail(f"{key}: a gap of more than two weeks between {gaps[-1][0]} and {gaps[-1][1]}")
    if any(v < 0 for _, v in rows) and key != "gas_supplied":
        raise Fail(f"{key}: negative value")


def run(args):
    today = dt.date.fromisoformat(args.today) if args.today else dt.datetime.now(CT).date()
    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)
    key = os.environ.get("EIA_API_KEY", "").strip().strip("\"'")
    if not key and not args.api_dir:
        raise Fail("EIA_API_KEY is not set (add it as a GitHub Actions secret)", 2)
    prev = None
    pp = os.path.join(out_dir, "energy_status.json")
    if os.path.exists(pp):
        prev = json.load(open(pp))
    warnings, built, info = [], {}, {}
    for k, sid, sector, kind, words, required in SERIES:
        try:
            payload = api_get(sid, key, args.api_dir)
            if payload is None:
                raise Fail(f"{k} ({sid}): series not found")
            desc, units, rows = parse(sid, payload)
            rows = [(d, v) for d, v in rows if d >= START]
            if not rows:
                raise Fail(f"{k}: no rows since {START}")
            check(k, sid, words, desc, rows)
            if (today - dt.date.fromisoformat(rows[-1][0])).days > 45:
                raise Fail(f"{k}: latest week {rows[-1][0]} is more than 45 days old")
        except Fail as e:
            if e.code == 2 and "refused" in str(e):
                raise
            if required:
                raise
            warnings.append(f"{k}: skipped ({e})")
            continue
        built[k] = rows
        info[k] = {"eia_series": sid, "sector": sector, "kind": kind, "description": desc, "units": units,
                   "latest": rows[-1][0], "latest_value": rows[-1][1], "weeks": len(rows)}
    if not any(v["sector"] == "ethanol" for v in info.values()):
        raise Fail("no ethanol data")
    latest = {k: v["latest"] for k, v in info.items()}
    if prev and not args.force and prev.get("latest") == latest:
        log("nothing new")
        return 0
    if prev and prev.get("latest"):
        for k, d in latest.items():
            if k in prev["latest"] and d < prev["latest"][k]:
                raise Fail(f"{k}: latest week {d} is older than published {prev['latest'][k]}")
        # published weeks must not disappear and recent values should not jump
        old = None
        op = os.path.join(out_dir, "energy_weekly.json")
        if os.path.exists(op):
            old = json.load(open(op))
        if old:
            for k, s in old.get("series", {}).items():
                if k not in built:
                    continue
                newm = dict(built[k])
                oldm = dict(zip(s["dates"], s["vals"]))
                for d in list(oldm)[-12:]:
                    if d not in newm:
                        raise Fail(f"{k}: published week {d} disappeared")
                    if oldm[d] and abs(newm[d] / oldm[d] - 1) > 0.25:
                        warnings.append(f"{k}: {d} changed by more than 25% since the last run ({oldm[d]} to {newm[d]})")
    now = dt.datetime.now(CT).isoformat(timespec="seconds")
    weekly = {"updated": now, "updated_zone": "America/Chicago", "source": "U.S. Energy Information Administration (EIA)",
              "series": {k: {"eia_series": info[k]["eia_series"], "sector": info[k]["sector"], "kind": info[k]["kind"],
                             "units": info[k]["units"], "dates": [d for d, _ in rows], "vals": [v for _, v in rows]}
                         for k, rows in built.items()}}
    status = {"last_published": now, "warnings": warnings, "latest": latest, "series": info,
              "checks": "dates ascending and no gap over two weeks; description matches the series; latest week not older than published; recent weeks not removed"}
    json.dump(weekly, open(os.path.join(out_dir, "energy_weekly.json"), "w"), separators=(",", ":"))
    json.dump(status, open(os.path.join(out_dir, "energy_status.json"), "w"), indent=1)
    log(f"published {len(built)} series; latest {max(latest.values())}; warnings: {len(warnings)}")
    for w in warnings:
        log("WARNING:", w)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/energy")
    ap.add_argument("--api-dir", default=None, help="read PET_<id>_W.json from here instead of the API (tests)")
    ap.add_argument("--today", default=None)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    try:
        sys.exit(run(args))
    except Fail as e:
        print("FAILED:", e, file=sys.stderr)
        sys.exit(e.code)


if __name__ == "__main__":
    main()
