"""TITAN decision engine: RESEARCH PROTOTYPE (isolated, offline).

Status: research only. Built 2026-12-16/17 on a separate local workspace for Omar's
"decision engine" brief. Packages 4-5 (Risk Guardian, tester validation) are NOT approved for
production: nothing in this package is wired into the production EA, the bridge, or any order path.

Authority rules that hold for every module here:
  * Python has zero trading authority. No module imports MetaTrader5 or sends anything anywhere.
  * The production-intended guardian is the MQL5 twin (mql5/Include/TITAN_Research/Guardian.mqh);
    this package is its reference model for known-answer and parity tests.
  * All times are integer UTC epoch seconds unless a name says otherwise.
"""
ENGINE_VERSION = "0.1.0-research"
