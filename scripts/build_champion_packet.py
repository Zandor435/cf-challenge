#!/usr/bin/env python3
"""build_champion_packet.py -- the season-end fact packet behind champion.html.

NOT part of the weekly pipeline. Run by hand once the season is final:

    python scripts/build_champion_packet.py            # every group
    python scripts/build_champion_packet.py --group panel

Reads   docs/data/<g>/standings.json   (final board, the only authority)
        docs/data/<g>/timeline.json    (weekly snapshots, for the race story)
Writes  docs/data/<g>/champion.json    (facts only; prose lives under "column")

Same contract as the weekly column (ARCHITECTURE "Python computes, the LLM
narrates"): every number on the champion page is computed here. The "column"
block is carried over verbatim from an existing champion.json when one exists,
so re-running this after a hand-written or generated recap never wipes it.

Hard gates (fail loud, write nothing for that group):
  - any pick with games_remaining > 0  -> the season is not over
  - a tie for first                    -> there is no single champion to crown
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "data"
GROUPS = ["panel", "family", "church", "browns"]


class NotFinal(Exception):
    pass


def r1(x):
    return round(float(x) * 10) / 10


def pick_summary(p):
    played = p.get("played_games") or []
    hit = p["banked_delta"] > 0
    # The game that helped most against the odds: for an Over, a win the team
    # was least expected to get; for an Under, a loss it was most expected to
    # avoid. Only games carrying a real (non-estimated) forecast qualify.
    best = None
    for g in played:
        if g.get("probability_estimated") or g.get("p_win") is None:
            continue
        if p["direction"] == "O" and g["result"] == "W":
            score = 1 - g["p_win"]
        elif p["direction"] == "U" and g["result"] == "L":
            score = g["p_win"]
        else:
            continue
        if best is None or score > best[0]:
            best = (score, g)
    upset = None
    if best is not None:
        g = best[1]
        upset = {
            "opponent": g["opponent"],
            "week": g["week"],
            "result": g["result"],
            "home_away": "neutral" if g.get("neutral") else g["home_away"],
            "pregame_win_pct": round(g["p_win"] * 100),
        }
    return {
        "team": p["team"],
        "conference": p.get("conference"),
        "direction": p["direction"],
        "direction_word": "Over" if p["direction"] == "O" else "Under",
        "line": p["line"],
        "wins": p["banked_wins"],
        "losses": p["banked_losses"],
        "record": f'{p["banked_wins"]}-{p["banked_losses"]}',
        "delta": r1(p["banked_delta"]),
        "hit": hit,
        "best_swing_game": upset,
    }


def race(timeline, winner_id):
    """Week-by-week standing and pool odds for the winner, from snapshots."""
    weeks = []
    for snap in timeline.get("snapshots", []):
        wk = snap.get("as_of_week")
        if wk is None:  # the final, post-season snapshot; standings.json covers it
            continue
        totals = {m["manager_id"]: sum(p["banked_delta"] for p in m["picks"])
                  for m in snap["managers"]}
        odds = {m["manager_id"]: m.get("p_win_pool") for m in snap["managers"]}
        if winner_id not in odds:
            continue
        # Standing by pool odds: the engine's own read of who was winning the
        # race that week. Banked totals early in a season are dominated by
        # games not yet played and say nothing about position.
        order = sorted(odds, key=lambda k: -(odds[k] or 0))
        weeks.append({
            "week": wk,
            "p_win_pool_pct": round((odds[winner_id] or 0) * 100),
            "odds_rank": order.index(winner_id) + 1,
            "field": len(order),
        })
    if not weeks:
        return None
    low = min(weeks, key=lambda w: (w["p_win_pool_pct"], w["week"]))
    first_fav = next((w["week"] for w in weeks if w["odds_rank"] == 1), None)
    # Favourite from some week onward without ever giving it back.
    held_from = None
    for w in reversed(weeks):
        if w["odds_rank"] == 1:
            held_from = w["week"]
        else:
            break
    return {
        "weeks": weeks,
        "opening_odds_pct": weeks[0]["p_win_pool_pct"],
        "opening_odds_rank": weeks[0]["odds_rank"],
        "opening_week": weeks[0]["week"],
        "low_odds_pct": low["p_win_pool_pct"],
        "low_odds_week": low["week"],
        "first_week_as_favorite": first_fav,
        "favorite_from_week": held_from,
        "last_week": weeks[-1]["week"],
    }


def build(group):
    st = json.loads((DOCS / group / "standings.json").read_text())
    tl_path = DOCS / group / "timeline.json"
    tl = json.loads(tl_path.read_text()) if tl_path.exists() else {}
    managers = st["managers"]

    open_picks = [(m["manager_id"], p["team"]) for m in managers
                  for p in m["picks"] if p["games_remaining"] > 0]
    if open_picks:
        raise NotFinal(f"{group}: season not final, open picks {open_picks[:4]}")

    ranked = sorted(managers, key=lambda m: -m["banked_total"])
    if len(ranked) > 1 and ranked[0]["banked_total"] == ranked[1]["banked_total"]:
        raise NotFinal(f"{group}: tie for first between "
                       f"{ranked[0]['display_name']} and {ranked[1]['display_name']}")

    w, ru = ranked[0], ranked[1]
    picks = [pick_summary(p) for p in w["picks"]]
    carry = max(picks, key=lambda p: p["delta"])
    misses = [p for p in picks if not p["hit"]]

    # Head-to-heads: a team the winner held that someone else in the group also
    # drafted. Opposite direction = a straight duel; same side = shared credit.
    h2h = []
    for m in ranked[1:]:
        for p in m["picks"]:
            mine = next((q for q in w["picks"] if q["team"] == p["team"]), None)
            if mine is None:
                continue
            h2h.append({
                "team": p["team"],
                "rival": m["display_name"],
                "rival_id": m["manager_id"],
                "winner_side": "Over" if mine["direction"] == "O" else "Under",
                "rival_side": "Over" if p["direction"] == "O" else "Under",
                "same_side": mine["direction"] == p["direction"],
                "winner_delta": r1(mine["banked_delta"]),
                "rival_delta": r1(p["banked_delta"]),
            })

    # Best single pick anyone else in the group made -- the fair comparison for
    # the winner's carry pick.
    field_best = max(((m["display_name"], p) for m in ranked[1:] for p in m["picks"]),
                     key=lambda t: t[1]["banked_delta"])

    packet = {
        "$note": ("GENERATED by scripts/build_champion_packet.py from the final "
                  "standings -- do not hand-edit numbers. The 'column' block is "
                  "prose and is preserved across rebuilds."),
        "group_id": group,
        "season": st["meta"]["season"],
        "generated_from": st["meta"].get("generated_at"),
        "champion": {
            "manager_id": w["manager_id"],
            "display_name": w["display_name"],
            "total": r1(w["banked_total"]),
            "hits": sum(p["hit"] for p in picks),
            "picks_count": len(picks),
            "picks": picks,
            "carry_pick": carry["team"],
            "carry_delta": carry["delta"],
            "carry_share_pct": (round(carry["delta"] / w["banked_total"] * 100)
                                if w["banked_total"] > 0 else None),
            "misses": [p["team"] for p in misses],
        },
        "runner_up": {
            "manager_id": ru["manager_id"],
            "display_name": ru["display_name"],
            "total": r1(ru["banked_total"]),
        },
        "margin": r1(w["banked_total"] - ru["banked_total"]),
        "field_size": len(ranked),
        "field_best_other_pick": {
            "manager": field_best[0],
            "team": field_best[1]["team"],
            "direction_word": "Over" if field_best[1]["direction"] == "O" else "Under",
            "delta": r1(field_best[1]["banked_delta"]),
        },
        "head_to_head": h2h,
        "race": race(tl, w["manager_id"]),
        "final_table": [
            {"rank": i + 1, "manager_id": m["manager_id"],
             "display_name": m["display_name"], "total": r1(m["banked_total"]),
             "hits": sum(p["banked_delta"] > 0 for p in m["picks"]),
             "picks_count": len(m["picks"])}
            for i, m in enumerate(ranked)
        ],
        "art": None,
        "column": None,
    }

    out = DOCS / group / "champion.json"
    if out.exists():
        prev = json.loads(out.read_text())
        # Prose and the chosen art survive a rebuild -- but only if they were
        # written about the SAME champion. A changed winner drops them loudly.
        if prev.get("champion", {}).get("manager_id") == w["manager_id"]:
            packet["column"] = prev.get("column")
            packet["art"] = prev.get("art")
        elif prev.get("column"):
            print(f"::warning:: {group}: champion changed "
                  f"({prev['champion']['manager_id']} -> {w['manager_id']}); "
                  f"old column dropped", file=sys.stderr)
    out.write_text(json.dumps(packet, indent=2) + "\n")
    return packet


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--group", choices=GROUPS)
    args = ap.parse_args()
    failed = False
    for g in ([args.group] if args.group else GROUPS):
        try:
            p = build(g)
            c = p["champion"]
            print(f"{g:7} champion={c['display_name']} total={c['total']:+} "
                  f"margin={p['margin']} carry={c['carry_pick']}")
        except NotFinal as e:
            failed = True
            print(f"REFUSED {e}", file=sys.stderr)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
