"""Conservative OHLC execution rules for daily-bar stop/target simulations."""
def trailing_stop_price(entry_price, prior_peak, target_pct, trail_distance_pct):
    """Return a trailing stop based only on the peak known before the current bar."""
    if prior_peak <= 0 or entry_price <= 0:
        return None
    activated = (prior_peak / entry_price - 1) * 100 >= target_pct * 0.6
    return prior_peak * (1 - trail_distance_pct / 100) if activated else None


def protective_exit(bar, entry_price, stop_pct, target_pct, trail_price=None, slippage=0.001):
    """Return (fill, reason); stop-first on ambiguous bars and gap-aware fills."""
    o,h,l=(float(bar[k]) for k in ("open","high","low"))
    stop=entry_price*(1-stop_pct/100)
    if trail_price is not None: stop=max(stop,float(trail_price))
    target=entry_price*(1+target_pct/100)
    if o<=stop: return o*(1-slippage),"stop_gap"
    if l<=stop: return stop*(1-slippage),"stop"
    if h>=target:
        return (o if o>=target else target)*(1-slippage),"target_gap" if o>=target else "target"
    return None,None
