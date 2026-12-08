#!/usr/bin/env bash
# Probe free, keyless endpoints. Prints status, size, first and last lines. No credentials.
set -u
probe() {
  local name="$1" url="$2"
  local f; f=$(mktemp)
  local code; code=$(curl -sSL -m 60 -A "research-probe" -o "$f" -w "%{http_code}" "$url" 2>/dev/null || echo ERR)
  echo "### $name | $code | $(wc -c <"$f") bytes | $url"
  head -n 3 "$f" | cut -c1-200
  echo "..."; tail -n 2 "$f" | cut -c1-200
  rm -f "$f"
}
F="https://fred.stlouisfed.org/graph/fredgraph.csv?id="
for s in DGS3MO DGS2 DGS10 DFII10 T10YIE DFF BAMLH0A0HYM2 BAMLC0A0CM DTWEXBGS VIXCLS NFCI ICSA USEPUINDXD EPUTRADE T10Y2Y; do probe "fred:$s" "$F$s"; done
probe "alfred:vintage NFCI 2015-06-30" "https://alfred.stlouisfed.org/graph/alfredgraph.csv?id=NFCI&vintage_date=2015-06-30"
probe "alfred:fredgraph vintage NFCI" "https://fred.stlouisfed.org/graph/fredgraph.csv?id=NFCI&vintage_date=2015-06-30"
probe "alfred:ICSA 2010-03-31" "https://alfred.stlouisfed.org/graph/alfredgraph.csv?id=ICSA&vintage_date=2010-03-31"
probe "alfred:USEPUINDXD 2020-03-31" "https://alfred.stlouisfed.org/graph/alfredgraph.csv?id=USEPUINDXD&vintage_date=2020-03-31"
probe "epu:daily" "https://www.policyuncertainty.com/media/All_Daily_Policy_Data.csv"
probe "epu:monthly-categorical" "https://www.policyuncertainty.com/media/Categorical_EPU_Data.xlsx"
probe "tpu:iacoviello" "https://www.matteoiacoviello.com/tpu_files/tpu_web_latest.xlsx"
probe "gdelt:doc timelinetone" "https://api.gdeltproject.org/api/v2/doc/doc?query=%22stock%20market%22%20sourcecountry:US&mode=timelinetone&format=csv&startdatetime=20170101000000&enddatetime=20171231000000"
probe "gdelt:v1 events index" "http://data.gdeltproject.org/events/index.html"
