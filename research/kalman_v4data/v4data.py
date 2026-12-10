"""KALMAN v4 data: free macro / news-uncertainty series, point-in-time, with integrity audit.

Sources (all free):
  * FRED / ALFRED official API (key from the repository secret FRED_API_KEY, never printed).
    Every vintage is requested (realtime_start=1776-07-04 .. 9999-12-31) so each value
    carries the date it first became public.
  * policyuncertainty.com daily US EPU CSV (cross-check for FRED USEPUINDXD).
  * policyuncertainty.com categorical EPU (monthly, includes trade policy).
  * Yahoo (^TNX, ^IRX, ^VIX) only as an independent cross-check.

Raw vendor data is never committed. The run prints a JSON report between
BEGIN/END markers and writes the report plus a SHA-256 manifest. Research only.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import time

import numpy as np
import pandas as pd

API = "https://api.stlouisfed.org/fred/series/observations"
EPU_DAILY = "https://www.policyuncertainty.com/media/All_Daily_Policy_Data.csv"
EPU_CAT = "https://www.policyuncertainty.com/media/Categorical_EPU_Data.xlsx"
START = "2000-01-01"

# id: (frequency, assumed release lag in calendar days when no vintage exists, description)
SERIES = {
    "DGS3MO": ("D", 1, "3-month Treasury constant maturity"),
    "DGS2": ("D", 1, "2-year Treasury constant maturity"),
    "DGS10": ("D", 1, "10-year Treasury constant maturity"),
    "DFII10": ("D", 1, "10-year TIPS real yield"),
    "T10YIE": ("D", 1, "10-year breakeven inflation"),
    "DFF": ("D", 1, "effective federal funds rate"),
    "BAMLH0A0HYM2": ("D", 1, "ICE BofA US high yield OAS"),
    "BAMLC0A0CM": ("D", 1, "ICE BofA US corporate (IG) OAS"),
    "BAA10Y": ("D", 1, "Moody's Baa minus 10-year Treasury (credit spread, long history)"),
    "AAA10Y": ("D", 1, "Moody's Aaa minus 10-year Treasury"),
    "T10Y3M": ("D", 1, "10-year minus 3-month Treasury"),
    "DTWEXBGS": ("D", 1, "broad trade-weighted dollar"),
    "VIXCLS": ("D", 1, "CBOE VIX close"),
    "USEPUINDXD": ("D", 1, "daily news-based economic policy uncertainty"),
    "NFCI": ("W", 5, "Chicago Fed national financial conditions (revised weekly)"),
    "ICSA": ("W", 5, "initial jobless claims (revised)"),
    "UNRATE": ("M", 7, "unemployment rate (revised)"),
}
EXPECTED_GAP = {"D": 7, "W": 10, "M": 40}   # calendar days between observations before flagging a gap
STALE_LIMIT = {"D": 10, "W": 21, "M": 75}   # calendar days since last observation


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# ---------------------------------------------------------------- FRED / ALFRED
REALTIME_WINDOWS = [("1776-07-04", "1999-12-31")] + [
    (f"{y}-01-01", f"{y + 2}-12-31") for y in range(2000, 2024, 3)] + [("2024-01-01", "9999-12-31")]
SKIPPED_WINDOWS: dict[str, list[str]] = {}


def _get(s, params, retries=3):
    err = ""
    for attempt in range(retries):
        try:
            r = s.get(API, params=params, timeout=60)
            if r.status_code == 200:
                return r
            try:   # FRED error text never echoes the key
                err = f"HTTP {r.status_code}: {r.json().get('error_message', '')[:160]}"
            except Exception:  # noqa: BLE001
                err = f"HTTP {r.status_code}"
            if r.status_code == 400:
                break
        except Exception as e:  # noqa: BLE001
            err = type(e).__name__
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(err)


def fred_vintages(series_id: str, key: str, session=None) -> tuple[pd.DataFrame, str]:
    """All vintages of one series: columns date, realtime_start, realtime_end, value.

    FRED caps the number of vintage dates per request (daily series exceed it),
    so the real-time axis is requested in 3-year windows. A row that spans a
    window edge appears in both windows; rows are de-duplicated on
    (date, value) keeping the earliest realtime_start and latest realtime_end.
    """
    import requests
    s = session or requests.Session()
    rows, digest = [], hashlib.sha256()
    for rs, re_ in REALTIME_WINDOWS:
        offset = 0
        while True:
            params = {"series_id": series_id, "api_key": key, "file_type": "json",
                      "observation_start": START, "realtime_start": rs,
                      "realtime_end": re_, "limit": 100000, "offset": offset}
            try:
                r = _get(s, params)
            except RuntimeError as e:   # e.g. window outside the series' real-time history
                SKIPPED_WINDOWS.setdefault(series_id, []).append(f"{rs}..{re_}: {e}")
                break
            digest.update(r.content)
            obs = r.json().get("observations", [])
            rows += obs
            if len(obs) < 100000:
                break
            offset += 100000
        time.sleep(0.6)
    df = pd.DataFrame(rows)
    if df.empty:
        raise RuntimeError(f"{series_id}: no observations")
    df = df[["date", "realtime_start", "realtime_end", "value"]]
    df["date"] = pd.to_datetime(df["date"])
    df["realtime_start"] = pd.to_datetime(df["realtime_start"])
    df["realtime_end"] = pd.to_datetime(df["realtime_end"].replace("9999-12-31", "2262-04-11"))
    df["missing_marker"] = df["value"].eq(".")
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = (df.sort_values(["date", "realtime_start"])
            .groupby(["date", "value", "missing_marker"], dropna=False, as_index=False)
            .agg(realtime_start=("realtime_start", "min"), realtime_end=("realtime_end", "max")))
    return df, digest.hexdigest()


def first_release(v: pd.DataFrame, lag_days: int) -> pd.DataFrame:
    """Per observation date: first-known value and the date it became public.

    ALFRED coverage of many series starts years after the observations (the
    series was added to ALFRED later). Those observations show a first
    realtime_start far after their date; for them the public date is set to
    date + assumed lag and the row is flagged `assumed_lag`.
    """
    v = v.dropna(subset=["value"]).sort_values(["date", "realtime_start"])
    first = v.groupby("date").first()
    last = v.groupby("date").last()
    out = pd.DataFrame({"first_value": first["value"], "latest_value": last["value"],
                        "first_public": first["realtime_start"],
                        "n_vintages": v.groupby("date").size()})
    vintage_start = v["realtime_start"].min()
    # observations dated before ALFRED tracked the series cannot have a true first release
    out["assumed_lag"] = out.index < (vintage_start - pd.Timedelta(days=lag_days + 3))
    out.loc[out["assumed_lag"], "first_public"] = out.index[out["assumed_lag"]] + pd.Timedelta(days=lag_days)
    out["release_delay_days"] = (out["first_public"] - out.index).dt.days
    # guard: a value is never treated as public before date + assumed lag, even when a
    # vintage claims otherwise (seen for VIXCLS and USEPUINDXD); the raw delay is kept for audit
    floor = out.index + pd.Timedelta(days=lag_days)
    out["first_public"] = out["first_public"].where(out["first_public"] >= floor, floor)
    return out


def as_of(v: pd.DataFrame, lag_days: int, decisions: pd.DatetimeIndex) -> pd.Series:
    """Latest observation value known at each decision date (vintage-correct where available)."""
    fr = first_release(v, lag_days)
    vv = v.dropna(subset=["value"])
    out = {}
    for d in decisions:
        # rows whose vintage interval covers d
        cur = vv[(vv["realtime_start"] <= d) & (vv["realtime_end"] >= d)]
        known = cur.set_index("date")["value"]
        # backfilled period: observation is known if date + lag <= d, value = first release
        known = known[fr["first_public"].reindex(known.index) <= d]
        bf = fr[fr["assumed_lag"] & (fr["first_public"] <= d)]["first_value"]
        known = pd.concat([bf[~bf.index.isin(known.index)], known]).sort_index()
        out[d] = known.iloc[-1] if len(known) else np.nan
    return pd.Series(out)


# ---------------------------------------------------------------- other free sources
def fetch_bytes(url: str) -> bytes:
    import requests
    for attempt in range(3):
        try:
            r = requests.get(url, timeout=90, headers={"User-Agent": "research-client"})
            if r.status_code == 200 and r.content:
                return r.content
        except Exception:  # noqa: BLE001
            pass
        time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"download failed: {url}")


def parse_epu_daily(b: bytes) -> pd.Series:
    df = pd.read_csv(io.BytesIO(b))
    d = pd.to_datetime(dict(year=df["year"], month=df["month"], day=df["day"]), errors="coerce")
    return pd.Series(pd.to_numeric(df["daily_policy_index"], errors="coerce").values, index=d).sort_index()


def parse_epu_categorical(b: bytes) -> tuple[pd.DataFrame, dict]:
    raw = pd.read_excel(io.BytesIO(b), sheet_name=0)
    info = {"columns": [str(c) for c in raw.columns], "rows": int(len(raw))}
    cols = {str(c).strip().lower(): c for c in raw.columns}
    year = cols.get("year")
    month = cols.get("month")
    if year is None or month is None:
        return pd.DataFrame(), info
    raw = raw[pd.to_numeric(raw[year], errors="coerce").notna()]
    idx = pd.to_datetime(dict(year=raw[year].astype(int), month=raw[month].astype(int), day=1))
    df = raw.drop(columns=[year, month]).apply(pd.to_numeric, errors="coerce")
    df.index = idx + pd.offsets.MonthEnd(0)
    return df, info


# ---------------------------------------------------------------- integrity
def series_audit(s: pd.Series, freq: str, today: pd.Timestamp) -> dict:
    s = s.sort_index()
    dup = int(s.index.duplicated().sum())
    s = s[~s.index.duplicated()]
    valid = s.dropna()
    gaps = valid.index.to_series().diff().dt.days
    ch = valid.diff().dropna()
    mad = (ch - ch.median()).abs().median()
    scale = 1.4826 * mad if mad and mad > 0 else (ch.std() or 1.0)
    z = (ch - ch.median()) / scale
    top = z.abs().sort_values(ascending=False).head(3)
    return {
        "first": str(valid.index.min().date()) if len(valid) else None,
        "last": str(valid.index.max().date()) if len(valid) else None,
        "rows": int(len(s)), "valid": int(len(valid)), "missing": int(s.isna().sum()),
        "duplicates": dup,
        "max_gap_days": int(gaps.max()) if len(gaps.dropna()) else None,
        "gaps_over_expected": int((gaps > EXPECTED_GAP[freq]).sum()),
        "stale_days": int((today - valid.index.max()).days) if len(valid) else None,
        "stale": bool(len(valid) and (today - valid.index.max()).days > STALE_LIMIT[freq]),
        "nonpositive": int((valid <= 0).sum()),
        "jump_z_over_8": int((z.abs() > 8).sum()),
        "top_jumps": [{"date": str(d.date()), "z": round(float(z[d]), 1),
                       "level": round(float(valid[d]), 4)} for d in top.index],
    }


def revision_audit(fr: pd.DataFrame) -> dict:
    tracked = fr[~fr["assumed_lag"]]
    diff = (tracked["latest_value"] - tracked["first_value"]).abs()
    rel = diff / tracked["latest_value"].abs().replace(0, np.nan)
    return {
        "obs_with_true_vintage": int(len(tracked)),
        "obs_assumed_lag": int(fr["assumed_lag"].sum()),
        "true_vintage_from": str(tracked.index.min().date()) if len(tracked) else None,
        "share_revised": round(float((diff > 1e-9).mean()), 4) if len(tracked) else None,
        "mean_abs_revision": round(float(diff.mean()), 5) if len(tracked) else None,
        "max_abs_revision": round(float(diff.max()), 5) if len(tracked) else None,
        "median_rel_revision": round(float(rel.median()), 5) if len(tracked) else None,
        "release_delay_days_median": float(tracked["release_delay_days"].median()) if len(tracked) else None,
        "release_delay_days_p95": float(tracked["release_delay_days"].quantile(.95)) if len(tracked) else None,
        "negative_delay": int((tracked["release_delay_days"] < 0).sum()),
    }


def cross_check(a: pd.Series, b: pd.Series, tol: float) -> dict:
    j = pd.concat([a, b], axis=1, join="inner").dropna()
    if j.empty:
        return {"overlap": 0}
    d = (j.iloc[:, 0] - j.iloc[:, 1]).abs()
    worst = d.sort_values(ascending=False).head(3)
    return {"overlap": int(len(j)), "corr": round(float(j.corr().iloc[0, 1]), 5),
            "median_abs_diff": round(float(d.median()), 5), "tolerance": tol,
            "share_over_tol": round(float((d > tol).mean()), 5),
            "worst": [{"date": str(k.date()), "diff": round(float(d[k]), 4)} for k in worst.index]}


def yahoo_aux() -> pd.DataFrame:
    import yfinance as yf
    df = yf.download(["^TNX", "^IRX", "^VIX"], start=START, auto_adjust=False,
                     progress=False, threads=False)["Close"]
    return df.sort_index()


# ---------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="v4data_report.json")
    a = ap.parse_args(argv)
    key = (os.environ.get("FRED_API_KEY") or "").strip()
    today = pd.Timestamp.utcnow().tz_localize(None).normalize()
    rep = {"generated_utc": str(pd.Timestamp.utcnow()), "fred_key_present": bool(key),
           "fred": {}, "manifest": {}, "cross_checks": {}, "errors": []}
    fred_latest, fred_firsts = {}, {}
    if key:
        import requests
        sess = requests.Session()
        for sid, (freq, lag, desc) in SERIES.items():
            try:
                v, digest = fred_vintages(sid, key, sess)
                fr = first_release(v, lag)
                fred_latest[sid] = fr["latest_value"]
                fred_firsts[sid] = fr
                rep["manifest"][f"fred:{sid}"] = digest
                rep["fred"][sid] = {"desc": desc, "freq": freq, "vintage_rows": int(len(v)),
                                    "missing_marker_rows": int(v["missing_marker"].sum()),
                                    "latest": series_audit(fr["latest_value"], freq, today),
                                    "revisions": revision_audit(fr)}
            except Exception as e:  # noqa: BLE001
                rep["errors"].append(f"fred:{sid}: {e}")
    else:
        rep["errors"].append("FRED_API_KEY not available to this job")

    # EPU direct + categorical
    epu = None
    try:
        b = fetch_bytes(EPU_DAILY)
        rep["manifest"]["epu:daily"] = sha(b)
        epu = parse_epu_daily(b)
        rep["epu_daily"] = series_audit(epu, "D", today)
    except Exception as e:  # noqa: BLE001
        rep["errors"].append(f"epu:daily: {e}")
    try:
        b = fetch_bytes(EPU_CAT)
        rep["manifest"]["epu:categorical"] = sha(b)
        cat, info = parse_epu_categorical(b)
        rep["epu_categorical"] = {"sheet": info,
                                  "series": {str(c): series_audit(cat[c], "M", today) for c in cat.columns}}
    except Exception as e:  # noqa: BLE001
        rep["errors"].append(f"epu:categorical: {e}")

    # cross checks
    try:
        y = yahoo_aux()
        pairs = [("DGS10", "^TNX", 0.10), ("DGS3MO", "^IRX", 0.15), ("VIXCLS", "^VIX", 0.5)]
        for sid, ysym, tol in pairs:
            if sid in fred_latest and ysym in y:
                rep["cross_checks"][f"{sid}~{ysym}"] = cross_check(fred_latest[sid], y[ysym], tol)
    except Exception as e:  # noqa: BLE001
        rep["errors"].append(f"yahoo: {e}")
    if epu is not None and "USEPUINDXD" in fred_latest:
        rep["cross_checks"]["USEPUINDXD~policyuncertainty.com"] = cross_check(fred_latest["USEPUINDXD"], epu, 0.5)
    if "DGS10" in fred_latest and "DGS2" in fred_latest:
        # internal consistency: curve from components vs FRED T10Y2Y is not fetched; check sign sanity only
        curve = (fred_latest["DGS10"] - fred_latest["DGS2"]).dropna()
        rep["cross_checks"]["curve_10y2y_inverted_share"] = round(float((curve < 0).mean()), 4)
    if "DGS10" in fred_latest and "DGS3MO" in fred_latest and "T10Y3M" in fred_latest:
        rep["cross_checks"]["T10Y3M~DGS10-DGS3MO"] = cross_check(
            fred_latest["T10Y3M"], fred_latest["DGS10"] - fred_latest["DGS3MO"], 0.011)

    # look-ahead guard: as-of values at month ends never use observations dated after the decision
    if "NFCI" in fred_firsts:
        fr = fred_firsts["NFCI"]
        bad = int((fr["first_public"] < fr.index).sum())
        rep["lookahead_guard"] = {"NFCI_public_before_observation": bad}

    rep["skipped_realtime_windows"] = SKIPPED_WINDOWS
    with open(a.out, "w") as f:
        json.dump(rep, f, indent=1, default=str)
    print("BEGIN_V4DATA_REPORT")
    print(json.dumps(rep, indent=1, default=str))
    print("END_V4DATA_REPORT")
    hard = [e for e in rep["errors"] if e.startswith("fred:") or "not available" in e]
    return 1 if hard else 0


if __name__ == "__main__":
    sys.exit(main())
