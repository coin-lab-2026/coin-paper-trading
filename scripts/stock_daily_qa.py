#!/usr/bin/env python3
"""Daily STOCK LAB data QA and a conservative, explicitly diagnostic backtest."""
import gzip
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import mean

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
    out = []
    current = values[0]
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
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    def value(g, l):
        if l == 0:
            return 100.0 if g > 0 else 50.0
        return 100 - 100 / (1 + g / l)
    out[period] = value(avg_gain, avg_loss)
    for i in range(period + 1, len(values)):
        avg_gain = (avg_gain * (period - 1) + gains[i - 1]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i - 1]) / period
        out[i] = value(avg_gain, avg_loss)
    return out


def audit_stock(stock):
    rows = stock.get("rows") or []
    issues = []
    dates = []
    prev = None
    for n, row in enumerate(rows):
        d = row.get("date")
        try:
            parsed = date.fromisoformat(d)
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
        if v is not None and (not isinstance(v, (int, float)) or v < 0):
            issues.append("invalid_volume")
    if len(rows) < 60:
        issues.append("fewer_than_60_sessions")
    return rows, sorted(set(issues)), dates


def backtest(rows):
    """Diagnostic rule only: close>EMA20, RSI 45..70, positive 20-session momentum.
    Signal at close; entry next open. Exit on close<EMA20 or after 10 sessions,
    filled at next open; final open position is marked out at last close.
    """
    if len(rows) < 80:
        return []
    closes = [float(x["close"]) for x in rows]
    opens = [float(x["open"]) for x in rows]
    e20 = ema(closes, 20)
    rs = rsi(closes)
    trades, entry = [], None
    i = 60
    while i < len(rows) - 1:
        if entry is None:
            mom20 = closes[i] / closes[i - 20] - 1
            if closes[i] > e20[i] and rs[i] is not None and 45 <= rs[i] <= 70 and mom20 > 0:
                fill = opens[i + 1] * (1 + SLIPPAGE_SIDE)
                entry = {"index": i + 1, "price": fill, "date": rows[i + 1]["date"]}
                i += 1
                continue
        else:
            held = i - entry["index"] + 1
            exit_signal = closes[i] < e20[i] or held >= MAX_HOLD
            if exit_signal and i + 1 < len(rows):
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
    stocks = payload.get("stocks") or []
    universe = payload.get("universe") or []
    today = datetime.now(timezone.utc).date()
    success = failures = 0
    issue_counts = {}
    all_trades = []
    latest_dates = []
    valid_symbols = 0
    for stock in stocks:
        rows, issues, dates = audit_stock(stock)
        if rows and not stock.get("error"):
            success += 1
        else:
            failures += 1
        if rows and dates:
            latest_dates.append(dates[-1])
        if not issues and len(rows) >= 80:
            valid_symbols += 1
        for issue in issues:
            issue_counts[issue] = issue_counts.get(issue, 0) + 1
        if len(rows) >= 80 and not issues:
            for trade in backtest(rows):
                trade["code"] = stock.get("code")
                all_trades.append(trade)

    latest = max(latest_dates).isoformat() if latest_dates else None
    age_days = (today - max(latest_dates)).days if latest_dates else None
    returns = [x["net_return_pct"] for x in all_trades]
    wins = [x for x in returns if x > 0]
    losses = [x for x in returns if x < 0]
    gross_win, gross_loss = sum(wins), abs(sum(losses))
    compounded = math.prod(1 + x / 100 for x in returns) - 1 if returns else 0
    status = "PASS"
    warnings = []
    if not stocks or success == 0:
        status = "FAIL"
        warnings.append("No usable stock price data.")
    if age_days is None or age_days > 7:
        status = "FAIL"
        warnings.append("Latest market data is older than 7 calendar days or unavailable.")
    if stocks and failures / len(stocks) > 0.10:
        status = "WARN" if status != "FAIL" else status
        warnings.append("More than 10% of symbols failed data retrieval.")
    if len(all_trades) < 100:
        warnings.append("Diagnostic backtest has fewer than 100 trades; results are not decision-grade.")
    report = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "data_source": payload.get("source"),
        "market_data_generated_at": payload.get("generated_at"),
        "latest_session": latest,
        "latest_session_age_days": age_days,
        "universe_count": len(universe) or payload.get("universe_count"),
        "price_data_count": len(stocks),
        "retrieval_success_count": success,
        "retrieval_failure_count": failures,
        "symbols_with_60plus_clean_rows": valid_symbols,
        "data_issue_counts": issue_counts,
        "diagnostic_backtest": {
            "rule": "close>EMA20; RSI14 45-70; 20-session momentum positive; next-session open entry; exit next open after close<EMA20 or 10 sessions",
            "fee_each_side_pct": FEE_SIDE * 100,
            "slippage_each_side_pct": SLIPPAGE_SIDE * 100,
            "trade_count": len(returns),
            "win_rate_pct": round(len(wins) / len(returns) * 100, 2) if returns else None,
            "mean_trade_return_pct": round(mean(returns), 4) if returns else None,
            "compounded_trade_sequence_return_pct": round(compounded * 100, 4),
            "profit_factor": round(gross_win / gross_loss, 3) if gross_loss else (None if not gross_win else "infinity"),
            "warning": "This is a fixed diagnostic benchmark, not the app's three production strategies and not an investment recommendation."
        },
        "warnings": warnings,
        "sample_trades": all_trades[-30:]
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "latest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    dated = OUT / (today.isoformat() + ".json")
    dated.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# STOCK LAB daily data QA",
        "",
        f"- Status: **{status}**",
        f"- Latest session: {latest} (age: {age_days} days)",
        f"- Universe / data files: {report['universe_count']} / {len(stocks)}",
        f"- Retrieval success / failure: {success} / {failures}",
        f"- Clean symbols with 60+ sessions: {valid_symbols}",
        f"- Diagnostic trades: {len(returns)}",
        f"- Diagnostic win rate: {report['diagnostic_backtest']['win_rate_pct']}",
        f"- Diagnostic compounded trade-sequence return: {report['diagnostic_backtest']['compounded_trade_sequence_return_pct']}%",
        "",
        "## Warnings",
        *(["- " + x for x in warnings] or ["- None"]),
        "",
        "## Data issue counts",
        *(["- " + k + ": " + str(v) for k, v in sorted(issue_counts.items())] or ["- None"]),
        "",
        "> The diagnostic rule is separate from the app's production strategies. It is a monitoring baseline, not a validated strategy or financial advice."
    ]
    (OUT / "latest.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("status", "latest_session", "price_data_count", "retrieval_success_count", "retrieval_failure_count", "diagnostic_backtest", "warnings")}, ensure_ascii=False, indent=2))
    if status == "FAIL":
        raise SystemExit("Daily STOCK LAB data QA failed; see stock-lab/reports/latest.md")


if __name__ == "__main__":
    main()
