"""Free point-in-time S&P 500 universe + price coverage audit (research only).

Sources (all free):
- Membership: fja05680/sp500 "S&P 500 Historical Components & Changes
  (Updated).csv" (MIT license), one row per change date with the full list of
  tickers valid on that date. SHA-256 of the downloaded file is recorded.
- Current list cross-check: Wikipedia "List of S&P 500 companies".
- Prices: yfinance adjusted daily closes (Yahoo keeps only currently listed
  symbols, so delisted members are expected to be missing).

Outputs a JSON report of membership QC, cross-check differences, and how much
of the historical member-month universe has usable prices, i.e. the size of
the survivorship gap. Raw prices are not written to Git (project policy).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import urllib.request

import numpy as np
import pandas as pd

HIST_URL = ("https://raw.githubusercontent.com/fja05680/sp500/master/"
            "S%26P%20500%20Historical%20Components%20%26%20Changes%20(Updated).csv")
WIKI_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
START = "2005-01-01"


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "KalmanResearch/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def load_membership(raw: bytes) -> pd.Series:
    df = pd.read_csv(io.BytesIO(raw), parse_dates=["date"]).sort_values("date")
    if df["date"].duplicated().any():
        raise SystemExit("duplicate membership dates")
    return pd.Series([frozenset(t.split(",")) for t in df["tickers"]], index=df["date"])


def members_on(membership: pd.Series, dates: pd.DatetimeIndex) -> dict:
    """Members valid at each date = last membership row on or before it."""
    pos = membership.index.searchsorted(dates, side="right") - 1
    return {d: (membership.iloc[p] if p >= 0 else frozenset()) for d, p in zip(dates, pos)}


def yahoo_symbol(t: str) -> str:
    return t.replace(".", "-")


def reuse_suspects(membership: pd.Series) -> list:
    """Tickers that left and later re-entered: may be a different company."""
    out = []
    tickers = set().union(*membership.loc[START:])
    for t in sorted(tickers):
        inside = membership.map(lambda s: t in s)
        runs = (inside != inside.shift()).cumsum()[inside]
        if runs.nunique() > 1:
            out.append(t)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--membership-csv")
    ap.add_argument("--skip-prices", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args()

    raw = open(args.membership_csv, "rb").read() if args.membership_csv else fetch(HIST_URL)
    membership = load_membership(raw)
    rep = {"membership_source": {"url": HIST_URL, "sha256": hashlib.sha256(raw).hexdigest(),
                                 "first": str(membership.index[0].date()),
                                 "last_change": str(membership.index[-1].date())}}
    sizes = membership.map(len)
    rep["membership_qc"] = {"min_size_since_2005": int(sizes.loc[START:].min()),
                            "max_size_since_2005": int(sizes.loc[START:].max()),
                            "change_rows_since_2005": int(len(sizes.loc[START:]))}

    latest = membership.iloc[-1]
    try:
        tables = pd.read_html(io.BytesIO(fetch(WIKI_URL)))
        wiki = {str(s).strip() for s in tables[0]["Symbol"]}
        rep["wikipedia_crosscheck"] = {
            "wiki_count": len(wiki), "fja_latest_count": len(latest),
            "in_wiki_not_fja": sorted(wiki - latest), "in_fja_not_wiki": sorted(latest - wiki)}
    except Exception as exc:  # recorded, never silently ignored
        rep["wikipedia_crosscheck"] = {"status": "UNAVAILABLE", "error": repr(exc)[:300]}

    month_ends = pd.date_range(START, pd.Timestamp.today().normalize(), freq="BME")
    pit = members_on(membership, month_ends)
    ever = sorted(set().union(*pit.values()))
    suspects = reuse_suspects(membership)
    rep["universe"] = {"month_ends": len(month_ends), "tickers_ever_member": len(ever),
                       "tickers_current": len(latest),
                       "tickers_no_longer_member": len(set(ever) - latest),
                       "reentry_ticker_suspects": suspects}

    if not args.skip_prices:
        import yfinance as yf
        syms = [yahoo_symbol(t) for t in ever]
        px = yf.download(syms, start=START, auto_adjust=True, progress=False,
                         threads=True, group_by="column")["Close"]
        first = px.apply(lambda c: c.first_valid_index())
        last = px.apply(lambda c: c.last_valid_index())
        have = {t: (pd.notna(first.get(yahoo_symbol(t)))) for t in ever}
        # member-month coverage: price exists at that month end
        cov_rows = []
        for d, mem in pit.items():
            n = len(mem)
            ok = 0
            for t in mem:
                s = yahoo_symbol(t)
                if have.get(t) and first[s] <= d <= last[s] + pd.Timedelta(days=5):
                    ok += 1
            cov_rows.append((d.year, n, ok))
        cov = pd.DataFrame(cov_rows, columns=["year", "members", "priced"]).groupby("year").sum()
        cov["coverage"] = (cov["priced"] / cov["members"]).round(3)
        rep["price_coverage_by_year"] = cov["coverage"].to_dict()
        rep["price_coverage_overall"] = round(float(cov["priced"].sum() / cov["members"].sum()), 4)
        former = sorted(set(ever) - latest)
        rep["former_members_with_any_price"] = int(sum(have[t] for t in former))
        rep["former_members_without_price"] = int(sum(not have[t] for t in former))
        # price history starting after first membership = likely reused/renamed symbol
        first_member = {}
        for d, mem in pit.items():
            for t in mem:
                first_member.setdefault(t, d)
        late = [t for t in ever if have[t] and first[yahoo_symbol(t)] > first_member[t] + pd.Timedelta(days=40)]
        rep["price_starts_after_membership"] = {"count": len(late), "examples": late[:40]}

    text = json.dumps(rep, indent=1, default=str)
    print("KALMAN_UNIVERSE_REPORT_BEGIN")
    print(text)
    print("KALMAN_UNIVERSE_REPORT_END")
    if args.out:
        open(args.out, "w").write(text)


if __name__ == "__main__":
    main()
