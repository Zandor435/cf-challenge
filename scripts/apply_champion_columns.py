#!/usr/bin/env python3
"""apply_champion_columns.py -- attach the season-end recaps to champion.json.

    python scripts/apply_champion_columns.py [--columns scripts/champion_columns_2026.json]

Run AFTER build_champion_packet.py. For each group in the columns file:
  - refuses a column written about a different champion than the packet crowns
  - refuses any number in the prose that the packet cannot trace (same posture
    as column_guard.py: traceability, not a blocklist)
and only then writes the column into docs/data/<g>/champion.json.
Any refusal writes nothing for that group and exits non-zero.
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "data"
DEFAULT = ROOT / "scripts" / "champion_columns_2026.json"

# Numbers the prose may use without a packet field: small counting words
# rendered as digits never appear; these are structural ("4-for-4" is derived
# from hits/picks_count which ARE in the packet, so it traces anyway).
NUM = re.compile(r"\d+(?:\.\d+)?")


def packet_numbers(obj, out):
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, (int, float)):
        v = float(obj)
        out.add(v)
        out.add(abs(v))
        return out
    if isinstance(obj, str):
        for n in NUM.findall(obj):
            out.add(float(n))
        return out
    if isinstance(obj, dict):
        for v in obj.values():
            packet_numbers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            packet_numbers(v, out)
    return out


def check(group, col, packet):
    errs = []
    if col.get("champion_id") != packet["champion"]["manager_id"]:
        errs.append(f"column crowns {col.get('champion_id')!r}, packet crowns "
                    f"{packet['champion']['manager_id']!r}")
    allowed = packet_numbers({k: v for k, v in packet.items() if k != "column"}, set())
    allowed |= {float(packet["season"])}
    text = " ".join([col["headline"], col["deck"], *col["paragraphs"]])
    for n in NUM.findall(text.replace("(OH)", "")):
        if float(n) not in allowed:
            errs.append(f"untraceable number {n!r}")
    for p in col["paragraphs"]:
        if p.lstrip().startswith(("-", "*", "•")):
            errs.append("list item in prose")
    return errs


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--columns", default=str(DEFAULT))
    args = ap.parse_args()
    cols = json.loads(Path(args.columns).read_text())
    bad = False
    for group, col in cols.items():
        if group.startswith("$"):
            continue
        path = DOCS / group / "champion.json"
        packet = json.loads(path.read_text())
        errs = check(group, col, packet)
        if errs:
            bad = True
            print(f"REFUSED {group}: " + "; ".join(errs), file=sys.stderr)
            continue
        words = sum(len(p.split()) for p in col["paragraphs"])
        packet["column"] = {
            "headline": col["headline"],
            "deck": col["deck"],
            "paragraphs": col["paragraphs"],
            "word_count": words,
        }
        path.write_text(json.dumps(packet, indent=2) + "\n")
        print(f"{group:7} applied ({words} words)")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
