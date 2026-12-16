"""Repository hygiene: no ignored source, no credentials committed, no order code."""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _is_git_checkout() -> bool:
    try:
        return subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=ROOT,
                              capture_output=True, text=True).stdout.strip() == "true"
    except OSError:
        return False


# These inspect the git repository itself; in a plain file copy (no .git) there is nothing to
# inspect, so they are reported as skipped there and always run in CI.
pytestmark = pytest.mark.skipif(not _is_git_checkout(), reason="needs a git checkout of the repo")
SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{32,}"),                       # real-length Anthropic key
    re.compile(r"sk-(proj-)?[A-Za-z0-9]{40,}"),                        # OpenAI-style key
    re.compile(r"AKIA[0-9A-Z]{16}"),                                   # AWS access key
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?im)^\s*password\s*=\s*\S+"),                      # MT5 [Common] Password=
    re.compile(r'(?i)"(password|passwd)"\s*:\s*"(?!hunter2")[^"]+"'),  # hunter2 = redaction test fixture
]


def tracked_files():
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                             check=True).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [ROOT / f for f in out]


def test_no_credentials_committed():
    hits = []
    for f in tracked_files():
        if f.suffix in {".ex5", ".png", ".zip"} or not f.is_file() or f.name == "test_repo_hygiene.py":
            continue
        text = f.read_text(encoding="utf-8", errors="ignore")
        hits += [f"{f.relative_to(ROOT)}: {p.pattern}" for p in SECRET_PATTERNS if p.search(text)]
    assert hits == []


def test_python_sources_not_ignored():
    out = subprocess.run(["git", "ls-files", "--others", "--ignored", "--exclude-standard", "--",
                          "*.py"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    assert [o for o in out if "/.venv/" not in f"/{o}"] == []
    assert (ROOT / "python" / "titan" / "data" / "mt5_connector.py") in tracked_files()


def test_no_order_code_anywhere():
    pat = re.compile(r"\b(order_send|OrderSend|OrderSendAsync|PositionClose|PositionCloseBy|"
                     r"PositionModify|OrderModify|OrderDelete|CTrade|ChartClose|ChartApplyTemplate)"
                     r"\b\s*[(;]")
    trade_include = re.compile(r"#include\s*<Trade/")
    hits = [str(f.relative_to(ROOT)) for f in tracked_files()
            if f.suffix in {".py", ".mq5", ".mqh"} and "tests" not in f.parts
            and (pat.search(f.read_text("utf-8", errors="ignore"))
                 or trade_include.search(f.read_text("utf-8", errors="ignore")))]
    assert hits == []


def test_gitignore_protects_local_files():
    def ignored(p):
        return subprocess.run(["git", "check-ignore", "-q", p], cwd=ROOT).returncode == 0
    for p in ["data/titan.db", "logs/titan.jsonl", "backups/titan-1.db", ".env", "x/startup.ini",
              "python/.venv/x.py", "titan_unittest.ini",
              "config/local/ftmo_us_free_trial_2step_swing_10k.account.json",
              "config/local/ftmo_2step_swing_100k.account.json",
              "reports/exclusivity-20261217T150000Z.json", "reports/actual-2026-12-17.md"]:
        assert ignored(p), p
    for p in ["python/titan/data/mt5_connector.py", "config/ftmo_2step_swing_100k.json",
              "config/ftmo_us_free_trial_2step_swing_10k.json"]:
        assert not ignored(p), p


def test_no_build_artifacts_tracked():
    bad = [str(f.relative_to(ROOT)) for f in tracked_files()
           if f.suffix in {".pyc", ".ex5", ".db"} or "__pycache__" in f.parts]
    assert bad == []


def test_no_account_identity_file_tracked():
    """The login must never reach GitHub: identity files live only in git-ignored config/local/."""
    bad = [str(f.relative_to(ROOT)) for f in tracked_files()
           if f.name.endswith(".account.json") or "local" in f.relative_to(ROOT).parts[:2]]
    assert bad == []
