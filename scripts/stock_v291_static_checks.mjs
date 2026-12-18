import assert from "node:assert/strict";
import fs from "node:fs";

const html = fs.readFileSync("stock-lab/index.html", "utf8");
const scripts = [...html.matchAll(/<script(?:\\s[^>]*)?>([\\s\\S]*?)<\\/script>/g)].map(x => x[1]);
assert.equal(scripts.length, 1, "Expected one inline application script");
fs.writeFileSync("/tmp/stock-lab-v291-inline.js", scripts[0]);

assert.match(html, /dateOk=\\/\\^\\\\d\\{4\\}-\\\\d\\{2\\}-\\\\d\\{2\\}\\$\\//, "Strict ISO date validation must be present");
assert.match(html, /ohlcOk=\\[o,h,l,c\\]\\.every/, "OHLC integrity validation must be present");
assert.match(html, /d>previousDate/, "Duplicate or out-of-order dates must be rejected");
assert.match(html, /fresh\\.length<100\\|\\|coverage<\\.70/, "Market assessment must fail closed on inadequate coverage");
assert.match(html, /regime='위험 회피';exposure=0/, "Risk-off regime must target cash");
assert.match(html, /buyPrice=openPrice\\*\\(1\\+slippage\\),sellPrice=openPrice\\*\\(1-slippage\\)/, "Legacy backtest must use next-session open fills");
assert.match(html, /exitFill=nextOpen\\*\\(1-slip\\)/, "Strategy exits must fill at next-session open");
assert.match(html, /qty===0&&!exitedThisBar&&def\\.rule\\(sig\\)/, "Strategy engine must prevent same-bar re-entry");

console.log("STOCK LAB V2.9.1 static safety checks: PASS");
