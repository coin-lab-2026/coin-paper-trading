#!/usr/bin/env python3
"""Daily STOCK LAB data QA and per-symbol diagnostic backtest."""
import gzip
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import mean, median

DATA = Path("stock-lab/data/history-1y.json.gz")
OUT = Path("stock-lab/reports")
FEE_SIDE = 0.0005
SLIPPAGE_SIDE = 0.001
MAX_HOLD = 10


def load_payload():
    with gzip.open(DATA, "rt", encoding="utf-8") as f:
        return json.load(f)


def ema(values, period):
    alpha = 2 / (period + 1)
    out, current = [], values[0]
    for value in values:
        current = value * alpha + current * (1 - alpha)
        out.append(current)
    return out


def rsi(values, period=14):
    out = [None] * len(values)
    if len(values) <= period:
        return out
    gains = [max(values[i] - values[i - 1], 0) for i in range(1, len(values))]
    losses = [max(values[i - 1] - values[i], 0) for i in range(1, len(values))]
    avg_gain, avg_loss = sum(gains[:period]) / period, sum(losses[:period]) / period

    def value(gain, loss):
        if loss == 0:
            return 100.0 if gain > 0 else 50.0
        return 100 - 100 / (1 + gain / loss)

    out[period] = value(avg_gain, avg_loss)
    for i in range(period + 1, len(values)):
        avg_gain = (avg_gain * (period - 1) + gains[i - 1]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i - 1]) / period
        out[i] = value(avg_gain, avg_loss)
    return out


def audit_stock(stock):
    rows = stock.get("rows") or []
    issues, dates = [], []
    prev = None
    for row in rows:
        try:
            parsed = date.fromisoformat(row.get("date", ""))
        except Exception:
            issues.append("invalid_date")
            continue
        dates.append(parsed)
        if prev and parsed <= prev:
            issues.append("dates_not_strictly_increasing")
        prev = parsed
        o, h, l, c = (row.get(k) for k in ("open", "high", "low", "close"))
        v = row.get("volume")
        if any(not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0 for x in (o, h, l, c)):
            issues.append("invalid_ohlc")
            continue
        if h < max(o, c, l) or l > min(o, c, h):
            issues.append("ohlc_range_inconsistent")
        if v is not None and (not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0):
            issues.append("invalid_volume")
    if len(rows) < 60:
        issues.append("fewer_than_60_sessions")
    return rows, sorted(set(issues)), dates


def backtest(rows):
    """Independent single-symbol benchmark; signals at close, fills next open."""
    if len(rows) < 80:
        return []
    closes = [float(x["close"]) for x in rows]
    opens = [float(x["open"]) for x in rows]
    e20, rs = ema(closes, 20), rsi(closes)
    trades, entry = [], None
    i = 60
    while i < len(rows) - 1:
        if entry is None:
            momentum = closes[i] / closes[i - 20] - 1
            if closes[i] > e20[i] and rs[i] is not None and 45 <= rs[i] <= 70 and momentum > 0:
                entry = {"index": i + 1, "price": opens[i + 1] * (1 + SLIPPAGE_SIDE), "date": rows[i + 1]["date"]}
                i += 1
                continue
        else:
            held = i - entry["index"] + 1
            if closes[i] < e20[i] or held >= MAX_HOLD:
                exit_price = opens[i + 1] * (1 - SLIPPAGE_SIDE)
                net = (exit_price * (1 - FEE_SIDE)) / (entry["price"] * (1 + FEE_SIDE)) - 1
                trades.append({"entry_date": entry["date"], "exit_date": rows[i + 1]["date"], "net_return_pct": round(net * 100, 4), "holding_sessions": held})
                entry = None
                i += 1
                continue
        i += 1
    if entry is not None:
        exit_price = closes[-1] * (1 - SLIPPAGE_SIDE)
        net = (exit_price * (1 - FEE_SIDE)) / (entry["price"] * (1 + FEE_SIDE)) - 1
        trades.append({"entry_date": entry["date"], "exit_date": rows[-1]["date"], "net_return_pct": round(net * 100, 4), "holding_sessions": len(rows) - entry["index"]})
    return trades


def main():
    payload = load_payload()
    stocks, universe = payload.get("stocks") or [], payload.get("universe") or []
    today = datetime.now(timezone.utc).date()
    issue_counts, latest_dates, all_trades, per_symbol = {}, [], [], []
    retrieval_success = 0
    rejected_ohlc_rows = sum(int(x.get("invalid_ohlc_rows") or 0) for x in stocks)
    scanner_eligible = 0
    clean_backtest_symbols = 0

    for stock in stocks:
        rows, issues, dates = audit_stock(stock)
        if rows and not stock.get("error"):
            retrieval_success += 1
        if dates:
            latest_dates.append(dates[-1])
        for issue in issues:
            issue_counts[issue] = issue_counts.get(issue, 0) + 1
        # Match the app's minimum history rule for scan eligibility.
        if len(rows) >= 60 and not stock.get("error"):
            scanner_eligible += 1
        # Exclude the entire symbol from strategy testing if any OHLC/date
        # integrity issue exists; do not silently trade through bad candles.
        if len(rows) >= 80 and not issues and not stock.get("error"):
            trades = backtest(rows)
            clean_backtest_symbols += 1
            if trades:
                returns = [t["net_return_pct"] for t in trades]
                per_symbol.append({
                    "code": stock.get("code"),
                    "name": stock.get("name"),
                    "trade_count": len(returns),
                    "win_rate_pct": round(sum(x > 0 for x in returns) / len(returns) * 100, 2),
                    "mean_trade_return_pct": round(mean(returns), 4),
                    "symbol_compounded_return_pct": round((math.prod(1 + x / 100 for x in returns) - 1) * 100, 4),
                })
                for trade in trades:
                    all_trades.append({**trade, "code": stock.get("code")})

    latest_date = max(latest_dates) if latest_dates else None
    latest = latest_date.isoformat() if latest_date else None
    age_days = (today - latest_date).days if latest_date else None
    returns = [x["net_return_pct"] for x in all_trades]
    wins, losses = [x for x in returns if x > 0], [x for x in returns if x < 0]
    gross_win, gross_loss = sum(wins), abs(sum(losses))
    symbol_returns = [x["symbol_compounded_return_pct"] for x in per_symbol]

    status, warnings = "PASS", []
    if not stocks or retrieval_success == 0:
        status = "FAIL"
        warnings.append("No usable stock price data.")
    if age_days is None or age_days > 7:
        status = "FAIL"
        warnings.append("Latest market data is older than 7 calendar days or unavailable.")
    if stocks and (len(stocks) - scanner_eligible) / len(stocks) > 0.10:
        status = "WARN" if status != "FAIL" else status
        warnings.append("More than 10% of symbols are not eligible for the app's 60-session scan.")
    integrity_issues = sum(v for k, v in issue_counts.items() if k not in ("fewer_than_60_sessions",))
    if integrity_issues:
        status = "WARN" if status != "FAIL" else status
        warnings.append("OHLC/date/volume integrity issues detected; affected symbols were excluded from diagnostic backtesting.")
    if rejected_ohlc_rows:
        status = "WARN" if status != "FAIL" else status
        warnings.append("Malformed OHLC rows were rejected during ingestion; remaining clean rows are retained for analysis.")
    if len(returns) < 100:
        warnings.append("Diagnostic benchmark has fewer than 100 trades; results are not decision-grade.")
    if len(per_symbol) < 30:
        warnings.append("Fewer than 30 symbols produced clean diagnostic trades; cross-sectional conclusions are limited.")

    benchmark = {
        "rule": "close>EMA20; RSI14 45-70; 20-session momentum positive; next-session open entry; exit next open after close<EMA20 or 10 sessions",
        "fee_each_side_pct": FEE_SIDE * 100,
        "slippage_each_side_pct": SLIPPAGE_SIDE * 100,
        "trade_count": len(returns),
        "symbols_tested_with_trades": len(per_symbol),
        "win_rate_pct": round(len(wins) / len(returns) * 100, 2) if returns else None,
        "mean_trade_return_pct": round(mean(returns), 4) if returns else None,
        "profit_factor": round(gross_win / gross_loss, 3) if gross_loss else (None if not gross_win else "infinity"),
        "median_per_symbol_compounded_return_pct": round(median(symbol_returns), 4) if symbol_returns else None,
        "mean_per_symbol_compounded_return_pct": round(mean(symbol_returns), 4) if symbol_returns else None,
        "best_per_symbol_compounded_return_pct": round(max(symbol_returns), 4) if symbol_returns else None,
        "worst_per_symbol_compounded_return_pct": round(min(symbol_returns), 4) if symbol_returns else None,
        "warning": "Per-symbol sequences are compounded independently; no cross-symbol trade concatenation. This is a diagnostic benchmark, not the app's production strategies."
    }
    report = {
        "schema_version": 2,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "data_source": payload.get("source"),
        "market_data_generated_at": payload.get("generated_at"),
        "latest_session": latest,
        "latest_session_age_days": age_days,
        "universe_count": len(universe) or payload.get("universe_count"),
        "price_data_count": len(stocks),
        "retrieval_success_count": retrieval_success,
        "retrieval_failure_count": len(stocks) - retrieval_success,
        "rejected_ohlc_rows_at_ingestion": rejected_ohlc_rows,
        "rejected_ohlc_symbols_at_ingestion": sum(bool(x.get("invalid_ohlc_rows")) for x in stocks),
        "rejected_ohlc_rows_by_symbol": [
            {"code": x.get("code"), "name": x.get("name"), "rejected_rows": int(x.get("invalid_ohlc_rows") or 0)}
            for x in stocks if int(x.get("invalid_ohlc_rows") or 0) > 0
        ],
        "app_scan_eligible_count_60plus": scanner_eligible,
        "clean_symbols_tested": clean_backtest_symbols,
        "data_issue_counts": issue_counts,
        "diagnostic_backtest": benchmark,
        "warnings": warnings,
        "per_symbol_results": sorted(per_symbol, key=lambda x: x["symbol_compounded_return_pct"], reverse=True),
        "sample_trades": all_trades[-30:]
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "latest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / (today.isoformat() + ".json")).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# STOCK LAB daily data QA", "",
        f"- Status: **{status}**",
        f"- Latest session: {latest} (age: {age_days} days)",
        f"- Universe / data files: {report['universe_count']} / {len(stocks)}",
        f"- Data retrieval success: {retrieval_success}",
        f"- Invalid OHLC rows rejected during ingestion: {rejected_ohlc_rows}",
        f"- Symbols with rejected OHLC rows: {report['rejected_ohlc_symbols_at_ingestion']}",
        f"- App scan-eligible symbols (60+ sessions): {scanner_eligible}",
        f"- Clean symbols tested: {clean_backtest_symbols}",
        f"- Diagnostic trades: {len(returns)}",
        f"- Diagnostic trade win rate: {benchmark['win_rate_pct']}",
        f"- Median per-symbol compounded return: {benchmark['median_per_symbol_compounded_return_pct']}%",
        "", "## Warnings",
        *(["- " + x for x in warnings] or ["- None"]),
        "", "## Data issue counts",
        *(["- " + k + ": " + str(v) for k, v in sorted(issue_counts.items())] or ["- None"]),
        "", "> Returns are compounded independently per symbol. Invalid symbols are excluded. This benchmark is not the app's production strategies or investment advice."
    ]
    (OUT / "latest.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": status, "latest_session": latest, "price_data_count": len(stocks),
        "retrieval_success_count": retrieval_success, "app_scan_eligible_count_60plus": scanner_eligible,
        "rejected_ohlc_rows_at_ingestion": rejected_ohlc_rows,
        "rejected_ohlc_symbols_at_ingestion": report["rejected_ohlc_symbols_at_ingestion"],
        "data_issue_counts": issue_counts, "diagnostic_backtest": benchmark, "warnings": warnings
    }, ensure_ascii=False, indent=2))
    if status == "FAIL":
        raise SystemExit("Daily STOCK LAB data QA failed; see stock-lab/reports/latest.md")


if __name__ == "__main__":
    main()
