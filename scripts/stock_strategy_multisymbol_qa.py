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
    """Match the app's simple 14-session RSI."""
    if len(values) <= period: return None
    w=values[-(period+1):]
    gains=sum(max(w[i]-w[i-1],0) for i in range(1,len(w)))
    losses=sum(max(w[i-1]-w[i],0) for i in range(1,len(w)))
    return 100.0 if losses==0 else 100.0-100.0/(1.0+(gains/period)/(losses/period))

def clamp(value, low, high):
    return max(low,min(high,value))

def signal(rows, i):
    """Match the browser app's score and confirmation calculations."""
    h=rows[:i+1]; p=[float(x["close"]) for x in h]; v=[float(x["volume"] or 0) for x in h]
    if len(p)<61 or any(x<=0 for x in p[-21:]): return None
    last=p[-1]; e20=ema(p,20)[-1]; e50=ema(p,50)[-1]; prev=ema(p[:-5],20)[-1]; rs=rsi(p)
    rets=[(p[j]/p[j-1]-1)*100 for j in range(len(p)-20,len(p))]
    avg=sum(rets)/len(rets); vol=math.sqrt(sum((x-avg)**2 for x in rets)/len(rets))
    ret20=(last/p[-21]-1)*100; ret60=(last/p[-61]-1)*100 if len(p)>60 else None
    positive=sum(x>0 for x in rets)/len(rets); avgvol=sum(v[-21:-1])/20
    ratio=v[-1]/avgvol if avgvol>0 else 0; day=(last/p[-2]-1)*100
    vs=15 if ratio>=2 else 13 if ratio>=1.5 else 11 if ratio>=1.2 else 9 if ratio>=1 else 6 if ratio>=.8 else 2
    if day<0 and ratio>=1.2: vs=max(0,vs-5)
    ts=(10 if last>e20 else 0)+(10 if e20>e50 else 0)+(10 if e20>prev else 0)
    ms=clamp(7.5+ret20*.55,0,15)+(5 if ret60 is None else clamp(5+ret60*.10,0,10))
    rs_score=15 if 50<=rs<=65 else 12 if 45<=rs<50 else 11 if 65<rs<=70 else 7 if 40<=rs<45 else 5 if 70<rs<=75 else 2
    cs=clamp(positive*15,0,15); risk=15 if vol<=1.5 else 12 if vol<=2.5 else 9 if vol<=3.5 else 5 if vol<=5 else 1
    score=round((ts+ms+rs_score+cs+risk)*.85+vs)
    tr=[]
    for j in range(max(0,len(h)-15),len(h)):
        bar=h[j]; pc=float(h[max(0,j-1)]["close"]); hi=float(bar.get("high") or bar["close"]); lo=float(bar.get("low") or bar["close"])
        tr.append(max(hi-lo,abs(hi-pc),abs(lo-pc)))
    atr=sum(tr)/len(tr)/last*100 if tr else 0
    prevhigh=max(float(x["high"]) for x in h[-21:-1])
    trend=last>e20 and e20>e50 and e20>prev
    return {"last":last,"e20":e20,"e50":e50,"e20prev":prev,"rsi":rs,"vr":ratio,"day":day,
            "ret20":ret20,"ret60":ret60,"vol":vol,"atr":atr,"trend":trend,"score":score,
            "breakout":last>prevhigh,"volumeConfirmed":ratio>=1 and day>0}

def allowed(s, name):
    if not s or s["rsi"] is None: return False
    if name=="aggressive": return s["last"]>s["e20"] and s["e20"]>s["e50"] and s["e20"]>s["e20prev"] and s["ret20"]>1 and 50<=s["rsi"]<=78 and s["vr"]>=1.3 and s["breakout"]
    if name=="conservative": return s["trend"] and s["score"]>=70 and 45<=s["rsi"]<=65 and s["vr"]>=1.1 and s["vol"]<=3.5 and s["day"]>0
    return s["trend"] and s["score"]>=65 and 45<=s["rsi"]<=70 and s["vr"]>=1 and s["day"]>0

def exit_plan(s):
    """Match adaptiveExitPlan() defaults used by the browser app."""
    v=clamp(float(s["vol"]),.5,8); score=clamp(float(s["score"]),0,100); atr=float(s["atr"]) or 0
    stop=clamp(atr*1.5,3,8) if atr>0 else clamp(v*2,4,10)
    target=clamp(4.5+(score-60)*.12+v*.35,4,12)
    activation=clamp(target*.6,2.5,max(2.5,target))
    distance=clamp(max(v*1.2,atr),2,5)
    return stop,target,activation,distance

def run_symbol(rows, name, split):
    cash=INITIAL_CAPITAL; qty=0; entry=cost=peak=0; active_plan=None; held_sessions=0
    trades=[]; equity_peak=INITIAL_CAPITAL; mdd=0; signals=0
    for i in range(60,len(rows)-1):
        s=signal(rows,i)
        if s and i>=split and allowed(s,name): signals+=1
        if i<split: continue
        bar=rows[i]; nxt=rows[i+1]; close=float(bar["close"]); next_open=float(nxt["open"])
        exited=False
        if qty:
            held_sessions += 1
            # A daily OHLC bar does not reveal whether its high happened before
            # its low. Build today's trailing stop only from the peak known before
            # this bar; update the peak after today's exit checks to avoid look-ahead.
            active_plan=active_plan or (exit_plan(s) if s else (5,8,4,3))
            stop_pct,target_pct,activation,distance=active_plan
            trail=trailing_stop_price(entry,peak,activation,distance)
            fill,reason=protective_exit(bar,entry,stop_pct,target_pct,trail_price=trail,slippage=SLIP)
            if fill is None and (s is None or s["last"]<s["e20"] or s["score"]<40):
                fill=next_open*(1-SLIP); reason="next_open_signal"
            elif fill is None and held_sessions>=MAX_HOLD:
                # The 20th completed holding session triggers an exit at the
                # following session open; no same-close execution is assumed.
                fill=next_open*(1-SLIP); reason="time_exit"
            elif fill is None:
                peak=max(peak,float(bar["high"]))
            if fill is not None:
                proceeds=qty*fill*(1-FEE); net=proceeds-cost; cash+=proceeds
                trades.append({"net_return_pct":net/max(cost,1)*100,"pnl":net,"reason":reason,"exit_date":nxt["date"] if reason=="next_open_signal" else bar["date"]})
                qty=0; entry=cost=peak=0; active_plan=None; held_sessions=0; exited=True
        if not qty and not exited and s and allowed(s,name):
            fill=next_open*(1+SLIP)
            # Per-symbol test uses the same maximum-name exposure cap; risk sizing is
            # constrained to 0.5% of virtual equity at the strategy stop distance.
            active_plan=exit_plan(s)
            stop_pct,target_pct,activation,distance=active_plan
            risk_cap=cash*.005/(stop_pct/100); cap=INITIAL_CAPITAL*.10
            spend=min(cap,risk_cap,cash/(1+FEE+SLIP))
            shares=math.floor(spend/fill)
            if shares>0:
                qty=shares; entry=fill; cost=shares*fill*(1+FEE); cash-=cost; peak=float(nxt["open"]); held_sessions=0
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
