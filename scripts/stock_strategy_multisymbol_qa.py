#!/usr/bin/env python3
"""Cross-sectional, per-symbol walk-forward validation of STOCK LAB production rules.

Signals are evaluated only with completed daily bars. Entries and close-signal
exits fill at the next session open. Protective exits use OHLC with conservative
stop-first ordering when stop and target are both touched in one bar.
"""
import gzip, json, math
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median
from stock_intraday_execution import protective_exit, trailing_stop_price
from stock_portfolio_risk import size_position

DATA = Path("stock-lab/data/history-1y.json.gz")
OUT = Path("stock-lab/reports")
FEE = 0.0005
SLIP = 0.001
MIN_TRADES = 20
MIN_SYMBOLS = 30
INITIAL_CAPITAL = 10_000_000
MAX_HOLD = 20

def ema(values, period):
    k=2/(period+1); out=[]; v=values[0]
    for x in values: v=x*k+v*(1-k); out.append(v)
    return out

def rsi(values, period=14):
    if len(values)<=period: return None
    gains=[max(values[i]-values[i-1],0) for i in range(1,len(values))]
    losses=[max(values[i-1]-values[i],0) for i in range(1,len(values))]
    ag=sum(gains[:period])/period; al=sum(losses[:period])/period
    for i in range(period,len(gains)):
        ag=(ag*(period-1)+gains[i])/period; al=(al*(period-1)+losses[i])/period
    return 100.0 if al==0 and ag>0 else (50.0 if al==0 else 100-100/(1+ag/al))

def signal(rows, i):
    h=rows[:i+1]; p=[float(x["close"]) for x in h]; v=[float(x["volume"] or 0) for x in h]
    if len(p)<61 or any(x<=0 for x in p[-21:]): return None
    last=p[-1]; e20=ema(p,20)[-1]; e50=ema(p,50)[-1]; e20prev=ema(p[:-5],20)[-1]
    rs=rsi(p); avg=sum(v[-21:-1])/20; vr=v[-1]/avg if avg>0 else 0
    day=(p[-1]/p[-2]-1)*100; ret20=(last/p[-21]-1)*100
    daily=[(p[j]/p[j-1]-1)*100 for j in range(len(p)-20,len(p))]
    m=sum(daily)/len(daily); vol=math.sqrt(sum((x-m)**2 for x in daily)/len(daily))
    tr=[]
    for j in range(max(1,len(h)-14),len(h)):
        bar=h[j]; prev=float(h[j-1]["close"])
        tr.append(max(float(bar["high"])-float(bar["low"]),abs(float(bar["high"])-prev),abs(float(bar["low"])-prev)))
    atr=sum(tr)/len(tr)/last*100 if tr else 0
    prev20=max(float(x["high"]) for x in h[-21:-1])
    trend=last>e20 and e20>e50 and e20>e20prev
    score=round((10 if last>e20 else 0)+(10 if e20>e50 else 0)+(10 if e20>e20prev else 0)+(15 if ret20>0 else 0)+(20 if rs is not None and 45<=rs<=70 else 0)+(15 if vr>=1 else 0)+(15 if vol<=3 else 5))
    return {"last":last,"e20":e20,"e50":e50,"e20prev":e20prev,"rsi":rs,"vr":vr,"day":day,"ret20":ret20,"vol":vol,"atr":atr,"trend":trend,"score":score,"breakout":last>prev20}

def allowed(s, name):
    if not s or s["rsi"] is None: return False
    if name=="aggressive": return s["last"]>s["e20"] and s["e20"]>s["e50"] and s["e20"]>s["e20prev"] and s["ret20"]>1 and 50<=s["rsi"]<=78 and s["vr"]>=1.3 and s["breakout"]
    if name=="conservative": return s["trend"] and s["score"]>=70 and 45<=s["rsi"]<=65 and s["vr"]>=1.1 and s["vol"]<=3.5 and s["day"]>0
    return s["trend"] and s["score"]>=65 and 45<=s["rsi"]<=70 and s["vr"]>=1 and s["day"]>0

def exit_plan(s):
    stop=max(2.5,min(8,s["atr"]*1.5)); target=max(4,min(12,4.5+s["atr"]*.35))
    return stop,target,max(2,min(5,s["atr"]))

def run_symbol(rows, name, split):
    cash=INITIAL_CAPITAL; qty=0; entry=cost=peak=0; entry_i=0; fixed_stop=fixed_target=trail_dist=0
    trades=[]; equity_peak=INITIAL_CAPITAL; mdd=0; signals=0
    for i in range(60,len(rows)-1):
        s=signal(rows,i)
        if s and i>=split and allowed(s,name): signals+=1
        if i<split: continue
        bar=rows[i]; nxt=rows[i+1]; close=float(bar["close"]); next_open=float(nxt["open"])
        exited=False
        if qty:
            # A daily OHLC bar does not reveal whether its high happened before
            # its low. Build today's trailing stop only from the peak known before
            # this bar; update the peak after today's exit checks to avoid look-ahead.
            trail=trailing_stop_price(entry,peak,fixed_target,trail_dist)
            fill,reason=protective_exit(
                bar,entry,fixed_stop,fixed_target,trail_price=trail,slippage=SLIP
            )
            if fill is None and (s is None or not s["trend"] or i-entry_i>=MAX_HOLD):
                fill=next_open*(1-SLIP); reason="next_open_signal"
            elif fill is None:
                peak=max(peak,float(bar["high"]))
            if fill is not None:
                proceeds=qty*fill*(1-FEE); net=proceeds-cost; cash+=proceeds
                trades.append({"net_return_pct":net/max(cost,1)*100,"pnl":net,"reason":reason,"exit_date":nxt["date"] if reason=="next_open_signal" else bar["date"]})
                qty=0; entry=cost=peak=0; fixed_stop=fixed_target=trail_dist=0; exited=True
        if not qty and not exited and s and allowed(s,name):
            # Use the configured 10m KRW per-name ceiling and size from the
            # modeled net loss at the protective stop, including fees/slippage.
            stop_pct,target_pct,trail_dist=exit_plan(s)
            sizing=size_position(
                equity=cash, cash=cash, reference_price=next_open,
                stop_pct=stop_pct, max_name_exposure=INITIAL_CAPITAL,
                risk_fraction=0.01, fee_rate=FEE, slippage=SLIP,
            )
            shares=sizing["shares"]
            if shares>0:
                fill=sizing["entry_price"]; qty=shares; entry=fill
                cost=shares*sizing["cost_per_share"]; cash-=cost
                peak=float(nxt["open"]); entry_i=i+1
                fixed_stop=stop_pct; fixed_target=target_pct
        equity=cash+qty*close; equity_peak=max(equity_peak,equity); mdd=min(mdd,(equity/equity_peak-1)*100)
    if qty:
        fill=float(rows[-1]["close"])*(1-SLIP); proceeds=qty*fill*(1-FEE); net=proceeds-cost; cash+=proceeds
        trades.append({"net_return_pct":net/max(cost,1)*100,"pnl":net,"reason":"end_of_test","exit_date":rows[-1]["date"]})
    returns=[t["net_return_pct"] for t in trades]; wins=[x for x in returns if x>0]; losses=[x for x in returns if x<0]
    pf=sum(wins)/abs(sum(losses)) if losses else ("infinity" if wins else None)
    return {"trade_count":len(trades),"signals":signals,"win_rate_pct":round(len(wins)/len(returns)*100,2) if returns else None,"profit_factor":round(pf,3) if isinstance(pf,float) else pf,"return_pct":round((cash/INITIAL_CAPITAL-1)*100,3),"mdd_pct":round(mdd,3),"trades":trades}

def main():
    with gzip.open(DATA,"rt",encoding="utf-8") as f: payload=json.load(f)
    names=("aggressive","balanced","conservative"); out={}
    stocks=[x for x in payload.get("stocks",[]) if len(x.get("rows",[]))>=100 and not x.get("error")]
    for name in names:
        per=[]; all_returns=[]; all_trades=[]; total_signals=0
        for stock in stocks:
            rows=stock["rows"]; split=max(60,int(len(rows)*.7))
            result=run_symbol(rows,name,split)
            if result["trade_count"]:
                per.append({"code":stock.get("code"),"name":stock.get("name"),**{k:v for k,v in result.items() if k!="trades"}})
                all_returns.extend(t["net_return_pct"] for t in result["trades"])
                all_trades.extend(result["trades"])
            total_signals+=result["signals"]
        wins=[x for x in all_returns if x>0]; losses=[x for x in all_returns if x<0]
        gross_win=sum(wins); gross_loss=abs(sum(losses))
        exit_reasons={}
        for trade in all_trades:
            reason=trade.get("reason","unknown")
            exit_reasons[reason]=exit_reasons.get(reason,0)+1
        out[name]={"symbols_with_trades":len(per),"trade_count":len(all_returns),"signals":total_signals,
          "win_rate_pct":round(len(wins)/len(all_returns)*100,2) if all_returns else None,
          "average_win_pct":round(mean(wins),3) if wins else None,
          "average_loss_pct":round(mean(losses),3) if losses else None,
          "expectancy_pct":round(mean(all_returns),3) if all_returns else None,
          "exit_reason_counts":exit_reasons,
          "profit_factor":round(gross_win/gross_loss,3) if gross_loss else ("infinity" if gross_win else None),
          "median_symbol_return_pct":round(median(x["return_pct"] for x in per),3) if per else None,
          "mean_symbol_return_pct":round(mean(x["return_pct"] for x in per),3) if per else None,
          "median_symbol_mdd_pct":round(median(x["mdd_pct"] for x in per),3) if per else None,
          "per_symbol":sorted(per,key=lambda x:x["return_pct"],reverse=True)}
    failures=[]
    for name,r in out.items():
        if r["symbols_with_trades"]<MIN_SYMBOLS: failures.append(name+": fewer than 30 symbols with trades")
        if r["trade_count"]<MIN_TRADES: failures.append(name+": fewer than 20 out-of-sample trades")
        if not isinstance(r["profit_factor"],(int,float)) or r["profit_factor"]<=1: failures.append(name+": PF not above 1.0")
    report={"generated_at":datetime.now(timezone.utc).isoformat(),"data_generated_at":payload.get("generated_at"),
      "universe_count":payload.get("universe_count"),"eligible_symbols":len(stocks),
      "walk_forward":"Per symbol, first 70% warm-up/train; final 30% out-of-sample; completed-close signals; next-open entries/exits; identical fees/slippage.",
      "costs":{"fee_each_side_pct":FEE*100,"slippage_each_side_pct":SLIP*100},
      "strategies":out,"status":"PASS" if not failures else "FAIL","failures":failures,
      "caveat":"Each symbol is simulated independently with a virtual 10m KRW sleeve; results are cross-sectional validation, not a shared-capital portfolio simulation."}
    OUT.mkdir(parents=True,exist_ok=True); (OUT/"strategy-multisymbol.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k!="strategies"},ensure_ascii=False,indent=2))
    for n,v in out.items(): print(n,json.dumps({k:x for k,x in v.items() if k!="per_symbol"},ensure_ascii=False))
    if report["status"]!="PASS": raise SystemExit(1)
if __name__=="__main__": main()
