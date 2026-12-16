"""Real FTMO Evaluation Mode (Package 3, approved 2026-12-16): measure and report, never trade.

Computes the actual Free Trial objectives (ACTUAL_FREE_TRIAL) and, separately, the
FULL_CHALLENGE_SHADOW objectives from broker data (deals, positions, equity snapshots), and
builds one daily report for each.

Nothing here may influence trading, risk, strategy selection or position sizing. Only this
package, the `titan.evaluate` command and tests may import it (enforced by
tests/test_evaluation.py), and a profile's `evaluation.influences_trading` must be false.
"""
