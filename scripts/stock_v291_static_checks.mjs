import assert from "node:assert/strict";
import fs from "node:fs";

const html = fs.readFileSync("stock-lab/index.html", "utf8");
const ingestion = fs.readFileSync("scripts/update_stock_data.py", "utf8");
const serviceWorker = fs.readFileSync("stock-lab/sw.js", "utf8");
assert.match(html, /<title>STOCK LAB V2\.9\.2/);
assert.match(html, /<h1>STOCK LAB V2\.9\.2/);
assert.ok(serviceWorker.includes("stock-lab-shell-v2-9-2"), "Service-worker cache must be versioned for V2.9.2");
assert.ok(!html.includes("V2.8은 자동운용"), "Remove stale V2.8 release note");
const scripts = [...html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g)].map(x => x[1]);
assert.equal(scripts.length, 1, "Expected one inline application script");
fs.writeFileSync("/tmp/stock-lab-v291-inline.js", scripts[0]);

const required = [
  "dateOk=/^\\d{4}-\\d{2}-\\d{2}$/",
  "ohlcOk=[o,h,l,c].every",
  "d>previousDate",
  "fresh.length<100||coverage<.70",
  "regime='위험 회피';exposure=0",
  "buyPrice=openPrice*(1+slippage),sellPrice=openPrice*(1-slippage)",
  "exitFill=nextOpen*(1-slip)",
  "qty===0&&!exitedThisBar&&def.rule(sig)",
  "holdingSessions",
  "state.reentryLocks[code]={remaining:6",
  "x.score>=75&&x.trend&&Number(x.volumeRatio)>=1.3",
  "function portfolioEntryGuard()",
  "state.lossStreakLockRemaining=5",
  "Number(p.holdingSessions)||0)>=20"
];
for (const fragment of required) {
  assert.ok(html.includes(fragment), "Missing V2.9.1 safety invariant: " + fragment);
}
assert.ok(ingestion.includes("from stock_data_validation import normalize_bar"), "Data ingestion must use the tested OHLCV normalizer");
assert.ok(ingestion.includes("normalized = normalize_bar("), "Malformed candles must be filtered before publication");
console.log("STOCK LAB V2.9.2 static safety checks: PASS");
