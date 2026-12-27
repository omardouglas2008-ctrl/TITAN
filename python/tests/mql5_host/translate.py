"""Translate TITAN's MQL5 sources into C++ so CI can run the EA's real logic without MetaTrader.

This is a test aid, not a compiler: it knows only the MQL5 that TITAN uses. Passing here means the
logic behaves as expected on a simulated terminal (mt5_host.h). It does NOT prove that MetaEditor
compiles the code or that a real terminal behaves the same; those are checked on Omar's PC.

Usage: python translate.py <mql5 dir> <output dir>
"""
import re
import sys
from pathlib import Path

TYPES = r"(?:const\s+)?[A-Za-z_]\w*"


def _code(line: str) -> str:
    # arrays: parameters `T &x[]`, then declarations `T a[], b[];`
    line = re.sub(rf"\b((?:const\s+)?)([A-Za-z_]\w*)\s*&\s*(\w+)\[\]", r"\1MqlArr<\2> &\3", line)
    m = re.match(r"^(\s*)([A-Za-z_]\w*)(\s+)((?:\w+\[\]\s*,\s*)*\w+\[\])\s*;(.*)$", line)
    if m:
        names = m.group(4).replace("[]", "")
        line = f"{m.group(1)}MqlArr<{m.group(2)}>{m.group(3)}{names};{m.group(5)}"
    line = re.sub(r"^input\s+", "", line)
    line = line.replace("m_log.", "m_log->")          # MQL5 uses '.' on object pointers
    return line


def translate(text: str) -> str:
    out = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("#property") or s.startswith("input group"):
            continue
        if s.startswith("#include"):
            out.append(line)
            continue
        # split off string/date/char literals and comments, translate only real code
        parts, i, buf = [], 0, ""
        while i < len(line):
            if line.startswith("//", i):
                break
            if line.startswith("D'", i) and (i == 0 or not (line[i - 1].isalnum() or line[i - 1] == "_")):
                j = line.index("'", i + 2)
                buf += f'HostDate("{line[i + 2:j]}")'.replace('"', "\x01")
                i = j + 1
            elif line[i] == '"':
                j = i + 1
                while line[j] != '"':
                    j += 2 if line[j] == "\\" else 1
                parts.append(line[i:j + 1])
                buf += f"\x02{len(parts) - 1}\x03"
                i = j + 1
            elif line[i] == "'":
                j = i + 1
                while line[j] != "'":
                    j += 2 if line[j] == "\\" else 1
                buf += line[i:j + 1]
                i = j + 1
            else:
                buf += line[i]
                i += 1
        code = _code(buf).replace("\x01", '"')
        out.append(re.sub(r"\x02(\d+)\x03", lambda m: f"string({parts[int(m.group(1))]})", code))
    return "\n".join(out) + "\n"


def main(src: Path, dst: Path) -> None:
    for f in src.rglob("*.mq*"):
        t = dst / f.relative_to(src)
        t.parent.mkdir(parents=True, exist_ok=True)
        t.write_text(translate(f.read_text(encoding="utf-8")), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
