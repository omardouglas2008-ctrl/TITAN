"""Runs the EA's own MQL5 code on a simulated terminal (tests/mql5_host), without MetaTrader.

This catches logic errors in CI. It does not prove the code compiles in MetaEditor or behaves the
same in a real terminal: docs/stage-reports lists what was run in MetaTrader itself.
"""
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from mql5_host.translate import main as translate

from titan.bridge.messages import parse_envelope

ROOT = Path(__file__).resolve().parents[2]
HOST = Path(__file__).parent / "mql5_host"
GXX = shutil.which("g++")
pytestmark = pytest.mark.skipif(GXX is None, reason="needs g++")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("mql5")
    translate(ROOT / "mql5", out)
    (out / "unit.cpp").write_text('#include "mt5_host.h"\n#include "Scripts/TITAN/TITAN_UnitTests.mq5"\n'
                                  "int main() { OnStart(); return g_fail; }\n", encoding="utf-8")
    shutil.copy(HOST / "scenarios.cpp", out / "scenarios.cpp")
    for name in ("unit", "scenarios"):
        r = subprocess.run([GXX, "-std=c++17", "-fpermissive", "-w", "-I", HOST, "-I", out / "Include",
                            "-I", out, out / f"{name}.cpp", "-o", out / f"{name}.exe"],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[:3000]
    return out


def test_mql5_unit_test_script(built):
    r = subprocess.run([built / "unit.exe"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, "\n".join(x for x in r.stdout.splitlines() if not x.startswith("PASS"))
    assert " 0 failed" in r.stdout


def test_ea_scenarios_and_status_message(built):
    status = built / "status.json"
    r = subprocess.run([built / "scenarios.exe", status], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, "\n".join(x for x in r.stdout.splitlines() if not x.startswith("PASS"))
    text = status.read_text(encoding="utf-8")
    created = datetime.fromisoformat(json.loads(text)["created_utc"].replace("Z", "+00:00"))
    env = parse_envelope(text, created.astimezone(timezone.utc))        # Python reads what the EA writes
    assert env.kind == "ea_status" and env.payload["trading_enabled"] is False
    assert env.payload["sending_built"] is False
    assert env.payload["engine"]["qualified_strategies"] == 0
