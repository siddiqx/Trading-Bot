"""
Trade Lifecycle & Streak Analytics
==================================
Pure functions for trade resolution streaks and exit diagnostics.
"""


def calculate_consecutive_wins(
    completed_trades: list,
    current_outcome: str = "WIN",
    current_trade_id: str = ""
) -> int:
    """
    Calculate the consecutive win streak including the current resolved trade.
    Break-even and cancelled trades are treated as neutral and do not break the streak.
    A loss resets the streak.
    """
    if str(current_outcome).upper() != "WIN":
        return 0

    streak = 0
    already_appended = False
    if completed_trades and current_trade_id and completed_trades[-1].get("trade_id") == current_trade_id:
        already_appended = True

    if not already_appended:
        streak += 1

    for tr in reversed(completed_trades):
        if already_appended and tr.get("trade_id") == current_trade_id:
            streak += 1
            continue

        outcome = str(tr.get("outcome", "")).upper()
        if outcome == "WIN":
            streak += 1
        elif outcome in ("BREAK_EVEN", "CANCELLED", "EXPIRED_UNFILLED", "EXPIRED"):
            continue
        elif outcome == "LOSS":
            break
        else:
            r = float(tr.get("realized_r", 0.0))
            if r > 0.05:
                streak += 1
            elif r < -0.05:
                break

    return streak
