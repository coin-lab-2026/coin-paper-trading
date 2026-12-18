#!/usr/bin/env python3
"""Build a same-origin daily OHLCV cache for STOCK LAB V2.2."""
import json
import gzip
from datetime import datetime, timedelta, timezone
from pathlib import Path

import FinanceDataReader as fdr
import pandas as pd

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

# Collect the full KOSPI + KOSDAQ universe from FinanceDataReader's
# public GitHub cache. The live KRX endpoint can deny cloud-runner requests.
universe = []
listing_error = None
listing_date = None
try:
    import re
    import requests
    cache_api = "https://api.github.com/repos/FinanceData/fdr_krx_data_cache/contents/data/listing/krx?per_page=100"
    response = requests.get(cache_api, timeout=30, headers={"Accept": "application/vnd.github+json"})
    response.raise_for_status()
    files = response.json()
    dated_files = [
        (item["name"][:-4], item["download_url"])
        for item in files
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.csv", item.get("name", ""))
    ]
    if not dated_files:
        raise RuntimeError("No dated KRX listing cache files found")
    listing_date, listing_url = max(dated_files, key=lambda x: x[0])
    listing = pd.read_csv(listing_url, dtype={"Code": str}, encoding="utf-8-sig")
    required = {"Code", "Name", "MarketId"}
    if not required.issubset(set(listing.columns)):
        raise RuntimeError("Unexpected cached KRX listing columns: " + str(list(listing.columns)))
    for _, row in listing.iterrows():
        code = str(row["Code"]).strip().zfill(6)
        market_id = str(row["MarketId"]).strip().upper()
        name = str(row["Name"]).strip()
        market = {"STK": "KOSPI", "KSQ": "KOSDAQ"}.get(market_id)
        if market and len(code) == 6 and code.isdigit() and name:
            universe.append({"code": code, "name": name, "market": market})
    universe = list({(x["market"], x["code"]): x for x in universe}.values())
    universe.sort(key=lambda x: (x["market"], x["code"]))
    if not universe:
        raise RuntimeError("Cached KRX listing returned no eligible KOSPI/KOSDAQ symbols")
except Exception as exc:
    listing_error = str(exc)[:240]
    # GitHub's unauthenticated API has a low shared rate limit. Reuse the
    # last successfully published full listing when the cache API is throttled.
    data_dir = Path(__file__).resolve().parents[1] / "stock-lab" / "data"
    compressed_cache = data_dir / "daily.json.gz"
    legacy_cache = data_dir / "daily.json"
    previous_universe = []
    try:
        if compressed_cache.exists():
            with gzip.open(compressed_cache, "rt", encoding="utf-8") as handle:
                previous = json.load(handle)
        elif legacy_cache.exists():
            previous = json.loads(legacy_cache.read_text(encoding="utf-8"))
        else:
            previous = {}
        previous_universe = previous.get("universe", [])
        listing_date = previous.get("universe_as_of")
    except Exception:
        previous_universe = []
    if previous_universe:
        universe = previous_universe
        print(f"Listing API unavailable ({listing_error}); reusing {len(universe)} cached KRX symbols.")
    else:
        raise RuntimeError("Failed to collect KOSPI/KOSDAQ listing and no prior listing cache exists: " + listing_error) from exc

# Fetch enough history for a genuine three-year test window plus warm-up.
# 1,500 calendar days normally cover ~900 trading sessions.
start = (datetime.now(timezone.utc).date() - timedelta(days=1500)).isoformat()
from concurrent.futures import ThreadPoolExecutor, as_completed
import time

def fetch_one(stock):
    code, name, market = stock["code"], stock["name"], stock["market"]
    item = {"code": code, "name": name, "market": market, "rows": [], "error": None}
    last_error = None
    for attempt in range(3):
        try:
            frame = fdr.DataReader(code, start=start)
            if frame is None or frame.empty or "Close" not in frame:
                raise RuntimeError("일봉 데이터가 비어 있습니다")
            available = [column for column in ["Open", "High", "Low", "Close", "Volume"] if column in frame.columns]
            # Keep at least a full rolling year of trading sessions plus indicator warm-up.
            # 470 calendar days provide roughly one year of sessions plus indicator warm-up history.
            frame = frame[available].dropna(subset=["Close"]).tail(900)
            item["rows"] = []
            for idx, row in frame.iterrows():
                close = float(row["Close"])
                if close <= 0:
                    continue
                item["rows"].append({
                    "date": idx.strftime("%Y-%m-%d"),
                    "open": round(float(row["Open"]), 4) if "Open" in frame.columns and pd.notna(row.get("Open")) else close,
                    "high": round(float(row["High"]), 4) if "High" in frame.columns and pd.notna(row.get("High")) else close,
                    "low": round(float(row["Low"]), 4) if "Low" in frame.columns and pd.notna(row.get("Low")) else close,
                    "close": round(close, 4),
                    "volume": int(float(row["Volume"])) if "Volume" in frame.columns and pd.notna(row.get("Volume")) and float(row["Volume"]) >= 0 else None,
                })
            if len(item["rows"]) < 30:
                raise RuntimeError("분석 가능한 일봉 데이터가 30개 미만입니다")
            return item
        except Exception as exc:
            last_error = str(exc)[:180]
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
    item["error"] = last_error or "데이터 조회 실패"
    return item

# Fetch the complete KOSPI/KOSDAQ listing concurrently with a conservative
# worker limit. Individual failures are retained so one delisted/suspended
# symbol cannot stop the whole market refresh.
stocks = []
with ThreadPoolExecutor(max_workers=8) as pool:
    futures = {pool.submit(fetch_one, stock): stock for stock in universe}
    completed = 0
    for future in as_completed(futures):
        stocks.append(future.result())
        completed += 1
        if completed % 100 == 0 or completed == len(universe):
            print(f"Fetched {completed}/{len(universe)} listed symbols")
stocks.sort(key=lambda x: (x["market"], x["code"]))

success = sum(bool(x["rows"]) and not x["error"] for x in stocks)
payload = {
    "schema_version": 1,
    "source": "FinanceDataReader / Naver Finance daily; KRX listing cache via FinanceData GitHub",
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "requested_from": start,
    "success_count": success,
    "failure_count": len(stocks) - success,
    "universe_count": len(universe),
    "price_data_count": len(stocks),
    "universe_market_counts": {
        "KOSPI": sum(x["market"] == "KOSPI" for x in universe),
        "KOSDAQ": sum(x["market"] == "KOSDAQ" for x in universe),
    },
    "universe": universe,
    "universe_error": listing_error,
    "universe_as_of": listing_date,
    "stocks": stocks,
}
# Keep the market scanner payload compact for iPhone. 70 sessions cover
# EMA50, RSI14, 60-session momentum, volatility, and volume baselines.
daily_payload = {**payload, "stocks": [
    {**item, "rows": item["rows"][-70:]} for item in stocks
]}
out = Path("stock-lab/data/daily.json.gz")
out.parent.mkdir(parents=True, exist_ok=True)
with gzip.open(out, "wt", encoding="utf-8", compresslevel=6) as handle:
    json.dump(daily_payload, handle, ensure_ascii=False, separators=(",", ":"))
print(f"Saved {out}: {success}/{len(stocks)} stocks (latest 70 sessions, {out.stat().st_size:,} bytes)")

# The full history is downloaded only when the user opens a three-year
# backtest. Gzip keeps the single static asset small enough for GitHub Pages.
import gzip
history_payload = {**payload, "stocks": stocks}
history_out = Path("stock-lab/data/history-3y.json.gz")
with gzip.open(history_out, "wt", encoding="utf-8", compresslevel=6) as handle:
    json.dump(history_payload, handle, ensure_ascii=False, separators=(",", ":"))
print(f"Saved {history_out}: {success}/{len(stocks)} stocks (up to 900 sessions, {history_out.stat().st_size:,} bytes)")

if success == 0:
    raise SystemExit("No stock data could be retrieved")
