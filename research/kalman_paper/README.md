# KALMAN candidate — monthly paper weights

This is research output only. It places no orders and does not touch any broker, gateway or live system.

- `weights.py` computes the frozen candidate's target weights from free yfinance data. The candidate is `research/kalman_robust` BASE: 1/3 Kalman-252 trend, 1/3 macro vote, 1/3 inverse-vol risk parity.
- **What it reports:**
  - the latest complete month-end decision, traded at the next close, with its components and macro signals;
  - a non-binding preview at the latest close;
  - a 24-month history with turnover;
  - a "no macro leg" variant, for information only.
- **When it refuses to produce weights** (exit code 2):
  - data is stale (more than 5 business days old);
  - an input is missing at the decision date;
  - a price moved more than 25% in one day within the last 260 sessions;
  - the weights come out negative or levered.
- **How to run it:** Actions → "Kalman Candidate Paper Weights" → Run workflow. The table appears in the run summary and as an artifact. It has no schedule; a scheduled run would only work from the default branch, and that is the owner's decision.
