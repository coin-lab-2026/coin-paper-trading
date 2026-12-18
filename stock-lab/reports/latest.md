# STOCK LAB daily data QA

- Status: **WARN**
- Latest session: 2026-12-18 (age: 0 days)
- Universe / data files: 2671 / 2671
- Data retrieval success: 2665
- App scan-eligible symbols (60+ sessions): 2657
- Clean symbols tested: 2398
- Diagnostic trades: 40770
- Diagnostic trade win rate: 30.39
- Median per-symbol compounded return: -11.4913%

## Warnings
- OHLC/date/volume integrity issues detected; affected symbols were excluded from diagnostic backtesting.

## Data issue counts
- fewer_than_60_sessions: 14
- invalid_ohlc: 256
- ohlc_range_inconsistent: 2

> Returns are compounded independently per symbol. Invalid symbols are excluded. This benchmark is not the app's production strategies or investment advice.
