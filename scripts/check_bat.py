"""Static checks of the .bat scripts for mistakes that only show on Windows.

cmd expands %NAME% for a whole ( ... ) block when it reads the block, before any line in it runs.
So a variable set inside a block (or by a script the block calls, such as find-conda.bat setting
CONDA_BAT) reads as empty when used with %NAME% in the same block; that is why verify.bat once
"just closed". Run: python scripts/check_bat.py [files]; prints one line per problem, exit 1 if any.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SETS = re.compile(r'\bset\s+(?:/[ap]\s+)?"?([A-Za-z_][\w]*)=', re.I)
USES = re.compile(r"%([A-Za-z_][\w]*)%")
CALLS_SET = {"find-conda.bat": {"CONDA_BAT"}}  # scripts that set variables for their caller


def _code(line: str) -> str:
    s = line.strip()
    if re.match(r"(?i)^(rem\b|::)", s):
        return ""
    return re.sub(r"\^.", "", s)  # escaped characters are not brackets


def problems(path: Path) -> list[str]:
    out = []
    depth = 0
    block_sets: list[set[str]] = []
    for n, raw in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        line = _code(raw)
        if not line:
            continue
        text = re.sub(r'"[^"]*"', lambda m: m.group(0).replace("(", "").replace(")", ""), line)
        if depth > 0:
            for name in USES.findall(line):
                if any(name.upper() in s for s in block_sets):
                    out.append(f"{path.name}:{n}: %{name}% is set earlier in the same ( ) block, so it reads as it was "
                               f"before the block; use !{name}! with setlocal EnableDelayedExpansion, or move it out of the block")
        assigned = {m.upper() for m in SETS.findall(line)}
        for script, names in CALLS_SET.items():
            if script in line.lower():
                assigned |= names
        opens, closes = text.count("("), text.count(")")
        if depth > 0 or opens > closes:
            for s in block_sets:
                s |= assigned
        for _ in range(opens):
            depth += 1
            block_sets.append(set(assigned) if depth == 1 or not block_sets else set(block_sets[-1]) | assigned)
        for _ in range(closes):
            if depth:
                depth -= 1
                block_sets.pop()
    return out


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parents[1]
    files = [Path(a) for a in argv] or sorted([*root.glob("*.bat"), *(root / "scripts").glob("*.bat")])
    found = [p for f in files for p in problems(f)]
    for p in found:
        print(p)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
