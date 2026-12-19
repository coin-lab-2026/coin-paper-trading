#!/usr/bin/env python3
"""Shared-capital portfolio walk-forward QA across the complete listed universe."""
import gzip, json, math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean

DATA=Path("stock-lab/data/history-1y.json.gz")
UNIVERSE=2671
INITIAL=100_000_000
NAME_CAP=10_000_000
MAX_POSITIONS=8
RISK_PER_TRADE=.005
DAILY_LOSS_LIMIT=.01
MAX_DRAWDOWN=.12
MAX_HOLD=20
STOP_COOLDOWN=5
LOSS_STREAK_LIMIT=4
STREAK_COOLDOWN=5
FEE=.0005
SLIP=.001

def ema(values, period):
    k=2/(period+1); out=[]; value=values[0]
    for x in values:
        value=x*k+value*(1-k) if out else x
        out.append(value)
    return out

def indicators(rows, i):
    h=rows[:i+1]
    if len(h)<61: return None
    c=[float(x["close"]) for x in h]; v=[float(x.get("volume") or 0) for x in h]
    if any(x<=0 for x in c[-61:]): return None
    e20=ema(c,20)[-1]; e50=ema(c,50)[-1]; prev=ema(c[:-5],20)[-1]
    w=c[-15:]; gains=sum(max(w[j]-w[j-1],0) for j in range(1,15)); losses=sum(max(w[j-1]-w[j],0) for j in range(1,15))
    rsi=100 if losses==0 else 100-100/(1+gains/losses)
    rets=[(c[j]/c[j-1]-1)*100 for j in range(len(c)-20,len(c))]
    avg=sum(rets)/len(rets); vol=math.sqrt(sum((x-avg)**2 for x in rets)/len(rets))
    ratio=v[-1]/(sum(v[-21:-1])/20) if sum(v[-21:-1])>0 else 0
    day=(c[-1]/c[-2]-1)*100; ret20=(c[-1]/c[-21]-1)*100
    tr=[]
    for j in range(max(0,len(h)-15),len(h)):
        b=h[j]; pc=float(h[max(0,j-1)]["close"]); hi=float(b.get("high") or b["close"]); lo=float(b.get("low") or b["close"])
        tr.append(max(hi-lo,abs(hi-pc),abs(lo-pc)))
    atr=sum(tr)/len(tr)/c[-1]*100
    trend=c[-1]>e20 and e20>e50 and e20>prev
    score=(30 if trend else 0)+(15 if 50<=rsi<=65 else 10 if 45<=rsi<=70 else 0)+(15 if ratio>=1.3 else 10 if ratio>=1 else 0)+(15 if ret20>0 else 0)+(10 if vol<=2.5 else 5 if vol<=4 else 0)
    return {"close":c[-1],"open":float(h[-1]["open"]),"high":float(h[-1]["high"]),"low":float(h[-1]["low"]),
      "ema20":e20,"rsi":rsi,"ratio":ratio,"day":day,"ret20":ret20,"ret5":(c[-1]/c[-6]-1)*100,"vol":vol,"atr":atr,
      "trend":trend,"score":score,"strong":trend and score>=75 and rsi>=45 and rsi<=70 and ratio>=1.3 and day>0 and (c[-1]/c[-6]-1)>0}

def exit_plan(s):
    stop=max(3,min(8,(s["atr"] or s["vol"]*2)*1.5))
    target=max(4,min(12,4.5+(s["score"]-60)*.12+s["vol"]*.35))
    return stop,target,max(2.5,target*.6),max(2,min(5,max(s["vol"]*1.2,s["atr"])))

def run_portfolio(stocks):
    by_date=defaultdict(list); eligible=[]
    for stock in stocks:
        rows=stock.get("rows",[])
        if len(rows)<100 or stock.get("error"): continue
        code=stock.get("code")
        if not code: continue
        eligible.append(stock)
        for i in range(60,len(rows)-1):
            s=indicators(rows,i)
            if s: by_date[rows[i]["date"]].append((stock,i,s))
    dates=sorted(by_date)
    cash=INITIAL; positions={}; locks={}; equity_peak=INITIAL; day_start=INITIAL
    daily_key=None; daily_locked=False; loss_streak=0; streak_lock=0
    realized=[]; curve=[]; reason_counts=defaultdict(int); trades=0; wins=0
    for di,date in enumerate(dates):
        items=by_date[date]; signals={st["code"]:(st,i,s) for st,i,s in items}
        if date!=daily_key:
            if daily_key is not None and streak_lock>0: streak_lock-=1
            for code in list(locks):
                locks[code]-=1
                if locks[code]<=0: del locks[code]
            daily_key=date; daily_locked=False
        # Mark portfolio using only this session's close; protect account before new entries.
        for code,p in positions.items():
            if code in signals: p["last"]=signals[code][2]["close"]
        equity=cash+sum(p["qty"]*p["last"] for p in positions.values())
        day_start=equity
        equity_peak=max(equity_peak,equity)
        dd=equity/equity_peak-1
        if dd<=-MAX_DRAWDOWN: streak_lock=max(streak_lock,STREAK_COOLDOWN)
        if (day_start-equity)/max(1,day_start)>=DAILY_LOSS_LIMIT: daily_locked=True
        # Exits: protective OHLC, trailing stop, and time stop.
        for code,p in list(positions.items()):
            if code not in signals: continue
            st,i,s=signals[code]; rows=st["rows"]; bar=rows[i]; nxt=rows[i+1]
            p["held"]+=1; prior_peak=p["peak"]
            stop,target,activation,distance=p["plan"]
            trail=prior_peak*(1-distance/100) if (prior_peak/p["entry"]-1)*100>=activation else None
            stop_price=p["entry"]*(1-stop/100)
            if trail is not None: stop_price=max(stop_price,trail)
            o,h,l=float(bar["open"]),float(bar["high"]),float(bar["low"])
            fill=reason=None
            if o<=stop_price: fill=o*(1-SLIP); reason="stop_gap"
            elif l<=stop_price: fill=stop_price*(1-SLIP); reason="stop"
            elif h>=p["entry"]*(1+target/100):
                tp=p["entry"]*(1+target/100); fill=(o if o>=tp else tp)*(1-SLIP); reason="target"
            elif not s["trend"] or s["close"]<s["ema20"] or s["score"]<40:
                fill=float(nxt["open"])*(1-SLIP); reason="trend_exit"
            elif p["held"]>=MAX_HOLD:
                fill=float(nxt["open"])*(1-SLIP); reason="time_exit"
            if fill is None: p["peak"]=max(prior_peak,float(bar["high"]))
            if fill is not None:
                proceeds=p["qty"]*fill*(1-FEE); pnl=proceeds-p["cost"]; cash+=proceeds
                trades+=1; wins+=pnl>0; realized.append(pnl); reason_counts[reason]+=1
                if pnl<0:
                    loss_streak+=1
                    if reason in ("stop","stop_gap"): locks[code]=STOP_COOLDOWN+1
                    if loss_streak>=LOSS_STREAK_LIMIT: streak_lock=STREAK_COOLDOWN+1
                else: loss_streak=0
                del positions[code]
        # Recompute market regime from all currently available symbols.
        fresh=[s for _,_,s in items]
        breadth=sum(s["trend"] for s in fresh)/len(fresh) if fresh else 0
        avg_ret=mean(s["ret20"] for s in fresh) if fresh else -999
        exposure=.60 if breadth>=.60 and avg_ret>=0 else 0 if breadth<.35 or avg_ret< -1 else .50
        equity=cash+sum(p["qty"]*p["last"] for p in positions.values())
        equity_peak=max(equity_peak,equity); dd=equity/equity_peak-1
        if (day_start-equity)/max(1,day_start)>=DAILY_LOSS_LIMIT: daily_locked=True
        curve.append({"date":date,"equity":round(equity,2),"drawdown_pct":round(dd*100,3),"cash_pct":round(cash/max(equity,1)*100,2)})
        if daily_locked or streak_lock>0 or dd<=-MAX_DRAWDOWN: continue
        target_value=equity*exposure
        held_value=sum(p["qty"]*p["last"] for p in positions.values())
        candidates=sorted(((st,i,s) for st,i,s in items if s["strong"] and st["code"] not in positions and st["code"] not in locks),key=lambda x:x[2]["score"],reverse=True)
        for st,i,s in candidates:
            if len(positions)>=MAX_POSITIONS or held_value>=target_value: break
            rows=st["rows"]; fill=float(rows[i+1]["open"])*(1+SLIP)
            stop,target,activation,distance=exit_plan(s)
            risk_cap=equity*RISK_PER_TRADE/ (stop/100)
            amount=min(NAME_CAP,max(0,target_value-held_value),risk_cap,cash/(1+FEE))
            qty=math.floor(amount/fill)
            if qty<1: continue
            cost=qty*fill*(1+FEE)
            if cost>cash: continue
            cash-=cost; value=qty*fill; held_value+=value
            positions[st["code"]]={"qty":qty,"entry":fill,"cost":cost,"last":fill,"peak":float(rows[i+1]["open"]),"held":0,"plan":(stop,target,activation,distance)}
    # Liquidate all remaining positions at their last observed close, with costs.
    for code,p in list(positions.items()):
        proceeds=p["qty"]*p["last"]*(1-SLIP)*(1-FEE); pnl=proceeds-p["cost"]; cash+=proceeds
        trades+=1; wins+=pnl>0; realized.append(pnl); reason_counts["end_of_test"]+=1
    total_return=(cash/INITIAL-1)*100
    peak=INITIAL; max_dd=0
    for point in curve:
        peak=max(peak,point["equity"]); max_dd=min(max_dd,(point["equity"]/peak-1)*100)
    gross_win=sum(x for x in realized if x>0); gross_loss=abs(sum(x for x in realized if x<0))
    return {"eligible_symbols":len(eligible),"dates":len(dates),"trades":trades,"win_rate_pct":round(wins/trades*100,2) if trades else None,
      "profit_factor":round(gross_win/gross_loss,3) if gross_loss else ("infinity" if gross_win else None),
      "return_pct":round(total_return,3),"max_drawdown_pct":round(max_dd,3),
      "exit_reasons":dict(reason_counts),"ending_cash":round(cash,2),"equity_curve":curve}

def main():
    with gzip.open(DATA,"rt",encoding="utf-8") as f: payload=json.load(f)
    universe=payload.get("universe_count",0); stocks=payload.get("stocks",[])
    result=run_portfolio(stocks)
    failures=[]
    if universe<UNIVERSE: failures.append(f"listed universe below expected {UNIVERSE}: {universe}")
    eligible_count=result["eligible_symbols"]
    # A 100-session minimum is required for backtesting, not for every newly
    # listed security. Keep short-history listings visible but exclude them from
    # the strategy universe until enough real sessions accumulate.
    insufficient_history_message="분석 가능한 일봉 데이터가 30개 미만입니다"
    short_history=[{"code":x.get("code"),"name":x.get("name"),"sessions":len(x.get("rows",[])),
      "reason":"fewer_than_100_sessions"} for x in stocks if len(x.get("rows",[]))<100]
    retrieval_failures=[{"code":x.get("code"),"name":x.get("name"),"sessions":len(x.get("rows",[])),
      "error":str(x.get("error") or "")[:180]} for x in stocks
      if x.get("error") and str(x.get("error"))!=insufficient_history_message]
    missing_history=[{"code":x.get("code"),"name":x.get("name"),"error":str(x.get("error") or "no price rows")[:180]}
      for x in stocks if not x.get("rows")]
    if len(stocks)!=universe: failures.append(f"stock records do not match listed universe: {len(stocks)}/{universe}")
    if missing_history: failures.append(f"{len(missing_history)} listed symbols have no usable price history")
    if retrieval_failures: failures.append(f"{len(retrieval_failures)} symbols have data retrieval/processing errors")
    if eligible_count<20: failures.append(f"too few 100-session eligible symbols for portfolio validation: {eligible_count}")
    if result["trades"]<20: failures.append("fewer than 20 portfolio trades")
    report={"generated_at":datetime.now(timezone.utc).isoformat(),"data_generated_at":payload.get("generated_at"),
      "listed_universe":universe,"expected_universe":UNIVERSE,"price_data_coverage_pct":round(result["eligible_symbols"]/max(1,UNIVERSE)*100,2),"walk_forward":"Shared-capital chronological portfolio simulation; daily signals use completed bars and next-session-open entries; no future data in signals.",
      "rules":{"initial_capital":INITIAL,"per_symbol_cap":NAME_CAP,"max_positions":MAX_POSITIONS,"risk_per_trade_pct":RISK_PER_TRADE*100,
        "time_exit_sessions":MAX_HOLD,"stop_reentry_cooldown_sessions":STOP_COOLDOWN,"loss_streak_limit":LOSS_STREAK_LIMIT,
        "streak_cooldown_sessions":STREAK_COOLDOWN,"daily_loss_limit_pct":DAILY_LOSS_LIMIT*100,"max_drawdown_pct":MAX_DRAWDOWN*100,
        "fee_each_side_pct":FEE*100,"slippage_each_side_pct":SLIP*100},
      "portfolio":{k:v for k,v in result.items() if k!="equity_curve"},"equity_curve":result["equity_curve"],
      "coverage_diagnostics":{"eligible_100plus_count":eligible_count,"short_history_count":len(short_history),
        "short_history_symbols":short_history,"retrieval_failure_count":len(retrieval_failures),
        "retrieval_failures":retrieval_failures},
      "status":"PASS" if not failures else "FAIL","failures":failures,
      "caveat":"Historical paper simulation only; data coverage, survivorship, corporate actions, liquidity and execution assumptions can bias results."}
    out=Path("stock-lab/reports"); out.mkdir(parents=True,exist_ok=True)
    (out/"portfolio-walk-forward.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k!="equity_curve"},ensure_ascii=False,indent=2))
    if failures: raise SystemExit(1)
if __name__=="__main__": main()
