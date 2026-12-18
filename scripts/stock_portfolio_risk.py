"""Risk-based position sizing and portfolio entry guards for STOCK LAB."""
import math


def size_position(
    equity,
    cash,
    reference_price,
    stop_pct,
    *,
    current_name_exposure=0.0,
    max_name_exposure=10_000_000.0,
    risk_fraction=0.01,
    fee_rate=0.0005,
    slippage=0.001,
):
    """Size a long position under risk, cash, and per-name exposure limits.

    reference_price is the observable next-session open before modeled slippage.
    Estimated stop loss includes entry/exit fees and slippage.
    """
    values = (equity, cash, reference_price, stop_pct, current_name_exposure,
              max_name_exposure, risk_fraction, fee_rate, slippage)
    if not all(math.isfinite(float(x)) for x in values):
        return {"shares": 0, "reason": "invalid_input"}
    if (equity <= 0 or cash <= 0 or reference_price <= 0 or stop_pct <= 0
            or current_name_exposure < 0 or max_name_exposure <= 0
            or risk_fraction <= 0 or not 0 <= fee_rate < 1
            or not 0 <= slippage < 1):
        return {"shares": 0, "reason": "invalid_input"}

    entry_price = reference_price * (1 + slippage)
    stop_fill = entry_price * (1 - stop_pct / 100) * (1 - slippage)
    cost_per_share = entry_price * (1 + fee_rate)
    proceeds_per_share = stop_fill * (1 - fee_rate)
    risk_per_share = cost_per_share - proceeds_per_share
    if risk_per_share <= 0:
        return {"shares": 0, "reason": "invalid_risk"}

    risk_budget = equity * risk_fraction
    remaining_name_cap = max(0.0, max_name_exposure - current_name_exposure)
    by_risk = math.floor(risk_budget / risk_per_share)
    by_name_cap = math.floor(remaining_name_cap / entry_price)
    by_cash = math.floor(cash / cost_per_share)
    shares = max(0, min(by_risk, by_name_cap, by_cash))
    if shares == 0:
        reason = ("name_cap" if by_name_cap == 0 else
                  "cash_limit" if by_cash == 0 else "risk_budget")
    else:
        reason = "sized"
    return {
        "shares": shares,
        "reason": reason,
        "entry_price": entry_price,
        "cost_per_share": cost_per_share,
        "risk_per_share": risk_per_share,
        "risk_budget": risk_budget,
        "capital_required": shares * cost_per_share,
        "estimated_stop_loss": shares * risk_per_share,
        "name_exposure": shares * entry_price,
    }


def entry_block_reason(equity, peak_equity, day_start_equity,
                       max_drawdown_pct=10.0, max_daily_loss_pct=3.0):
    """Return a block reason when portfolio-level loss limits have been reached."""
    values = (equity, peak_equity, day_start_equity,
              max_drawdown_pct, max_daily_loss_pct)
    if not all(math.isfinite(float(x)) for x in values):
        return "invalid_equity"
    if min(equity, peak_equity, day_start_equity) <= 0:
        return "invalid_equity"
    drawdown = (equity / peak_equity - 1) * 100
    daily_return = (equity / day_start_equity - 1) * 100
    if drawdown <= -abs(max_drawdown_pct):
        return "max_drawdown"
    if daily_return <= -abs(max_daily_loss_pct):
        return "daily_loss_limit"
    return None
