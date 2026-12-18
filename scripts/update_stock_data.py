#!/usr/bin/env python3
"""Build a same-origin daily OHLCV cache for STOCK LAB."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import FinanceDataReader as fdr

UNIVERSE = [
    ("005930", "삼성전자", "KOSPI"), ("000660", "SK하이닉스", "KOSPI"),
    ("005380", "현대차", "KOSPI"), ("035420", "NAVER", "KOSPI"),
    ("000270", "기아", "KOSPI"), ("051910", "LG화학", "KOSPI"),
    ("006400", "삼성SDI", "KOSPI"), ("035720", "카카오", "KOSPI"),
    ("105560", "KB금융", "KOSPI"), ("055550", "신한지주", "KOSPI"),
    ("005490", "POSCO홀딩스", "KOSPI"), ("028260", "삼성물산", "KOSPI"),
    ("012330", "현대모비스", "KOSPI"), ("066570", "LG전자", "KOSPI"),
    ("003550", "LG", "KOSPI"), ("034730", "SK", "KOSPI"),
    ("068270", "셀트리온", "KOSPI"), ("247540", "에코프로비엠", "KOSDAQ"),
    ("086520", "에코프로", "KOSDAQ"), ("293490", "카카오게임즈", "KOSDAQ"),
]

# Collect the full KOSPI + KOSDAQ common-stock universe first.
# Daily price histories remain limited to the 20-stock validation set for now.
universe = []
listing_error = None
try:
    listing = fdr.StockListing("KRX")
    required = {"Symbol", "Name", "Market"}
    if not required.issubset(set(listing.columns)):
        raise RuntimeError("Unexpected KRX listing columns: " + str(list(listing.columns)))
    for _, row in listing.iterrows():
        code = str(row["Symbol"]).strip().zfill(6)
        market = str(row["Market"]).strip().upper()
        name = str(row["Name"]).strip()
        if market not in {"KOSPI", "KOSDAQ"} or len(code) != 6 or not code.isdigit() or not name:
            continue
        universe.append({"code": code, "name": name, "market": market})
    universe = list({(x["market"], x["code"]): x for x in universe}.values())
    universe.sort(key=lambda x: (x["market"], x["code"]))
    if not universe:
        raise RuntimeError("KOSPI/KOSDAQ listing returned no eligible common stocks")
except Exception as exc:
    listing_error = str(exc)[:240]
    raise RuntimeError("Failed to collect full KOSPI/KOSDAQ listing: " + listing_error) from exc

start = (datetime.now(timezone.utc).date() - timedelta(days=260)).isoformat()
stocks = []
for code, name, market in UNIVERSE:
    item = {"code": code, "name": name, "market": market, "rows": [], "error": None}
    try:
        frame = fdr.DataReader(code, start=start)
        if frame is None or frame.empty or "Close" not in frame:
            raise RuntimeError("일봉 데이터가 비어 있습니다")
        frame = frame[["Close"]].dropna().tail(180)
        item["rows"] = [
            {"date": idx.strftime("%Y-%m-%d"), "close": round(float(row["Close"]), 4)}
            for idx, row in frame.iterrows()
            if float(row["Close"]) > 0
        ]
        if len(item["rows"]) < 30:
            raise RuntimeError("분석 가능한 일봉 데이터가 30개 미만입니다")
    except Exception as exc:
        item["error"] = str(exc)[:180]
    stocks.append(item)

success = sum(bool(x["rows"]) and not x["error"] for x in stocks)
payload = {
    "schema_version": 1,
    "source": "FinanceDataReader / Naver Finance daily",
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "requested_from": start,
    "success_count": success,
    "failure_count": len(stocks) - success,
    "universe_count": len(universe),
    "universe_market_counts": {
        "KOSPI": sum(x["market"] == "KOSPI" for x in universe),
        "KOSDAQ": sum(x["market"] == "KOSDAQ" for x in universe),
    },
    "universe": universe,
    "universe_error": listing_error,
    "stocks": stocks,
}
out = Path("stock-lab/data/daily.json")
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
print(f"Saved {out}: {success}/{len(stocks)} stocks")
if success == 0:
    raise SystemExit("No stock data could be retrieved")
