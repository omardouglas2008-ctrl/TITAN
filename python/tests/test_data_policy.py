import copy
import json
import re
from pathlib import Path

import pytest

from titan.common.config import ConfigError, parse_risk_config

ROOT = Path(__file__).resolve().parents[2]
CFG = json.loads((ROOT / "config" / "ftmo_2step_swing_100k.json").read_text(encoding="utf-8"))


def test_shipped_data_policy_valid():
    parse_risk_config(CFG)


@pytest.mark.parametrize("mutate", [
    lambda c: c["data_sources"]["sources"]["TRADINGVIEW"].update(ingest=True),
    lambda c: c["data_sources"]["sources"]["TRADINGVIEW"].update(counts_as_validation=True),
    lambda c: c["data_sources"]["sources"]["TRADINGVIEW"].update(allowed_uses=["OHLCV_EXPORT"]),
    lambda c: c["data_sources"]["sources"]["DUKASCOPY"].update(ingest=True),
    lambda c: c["data_sources"]["sources"]["CME"].update(ingest=True),
    lambda c: c["data_sources"].update(authoritative_execution_source="TRADINGVIEW"),
    lambda c: c["data_sources"].update(fill_gaps=True),
    lambda c: c.pop("data_sources"),
])
def test_data_policy_cannot_be_weakened(mutate):
    bad = copy.deepcopy(CFG)
    mutate(bad)
    with pytest.raises(ConfigError):
        parse_risk_config(bad)


# D2: no code path may fetch or store TradingView data.
# Access indicators: TradingView hosts, MCP tool names, known unofficial libraries.
TV_PATTERN = re.compile(r"tradingview\.com|tradingview_ta|tvdatafeed|mcp-tv|trading_view", re.I)


def test_no_tradingview_access_in_code():
    hits = []
    for base in ("python/titan", "mql5"):
        for f in (ROOT / base).rglob("*"):
            if f.is_file() and f.suffix in {".py", ".mq5", ".mqh"}:
                if TV_PATTERN.search(f.read_text(encoding="utf-8", errors="ignore")):
                    hits.append(str(f.relative_to(ROOT)))
    assert hits == []
