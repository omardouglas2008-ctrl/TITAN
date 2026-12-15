"""TITAN Brain: the learning layer (research/advisory, deterministic, no AI).

It turns TITAN's own closed-trade evidence into conservative per-(strategy,
version, regime) edge estimates, a strategy weight for the selection score, and
drift alarms. Rules it cannot break (docs/BRAIN.md):
  * it never places, changes or closes orders, and never bypasses the Risk Guardian;
  * it can only LOWER a weight on its own; any increase is held until Omar
    approves it (an approval record), the same rule as R3 reactivation;
  * it never reads payout/reserve planning (import-boundary test).
"""
