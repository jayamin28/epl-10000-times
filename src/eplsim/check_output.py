"""Checks on the finished numbers, after the seasons are played and before anything is saved or published.

The gates in `gates.py` look at the results coming in. These look at what is about to go out: the files the
live page draws from, read back from disk exactly as they will be published. A failed check stops the run, so
nothing is saved, nothing is deployed, and the last good page stays up.

    python -m eplsim.check_output [site folder]
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from . import config
from .gates import GateError, _result

MATCHES = 38
PLACES = {"title": 1, "top4": 4, "top5": 5, "relegated": 3}   # how many clubs can finish there
ROUNDING = 0.002                                              # the files keep four decimals, 20 clubs to a sum
BIG_MOVE = 0.20                                               # the largest weekly move in Gameweeks 1 to 17 was 15 points


def is_complete(feed: dict) -> dict:
    """20 clubs, every result counted once for each side, and the full number of seasons played."""
    clubs, meta = feed["clubs"], feed["meta"]
    names = {c["team"] for c in clubs}
    counted = sum(c["played"] for c in clubs)
    ok = (len(clubs) == len(names) == 20 and set(feed["matrix"]["teams"]) == names
          and counted == 2 * meta["matches_played"] and meta["n_sims"] == config.N_SIMS)
    return _result("output_is_complete", ok,
                   f"{len(names)} clubs, {meta['matches_played']} results, {meta['n_sims']:,} seasons")


def adds_up(feed: dict) -> dict:
    """One champion, four in the top four, three down; and every club finishes somewhere exactly once."""
    wrong = []
    for key, places in PLACES.items():
        total = sum(c[key] for c in feed["clubs"])
        if abs(total - places) > ROUNDING:
            wrong.append(f"{key} adds to {total:.3f}, expected {places}")
    probs = feed["matrix"]["probs"]
    wrong += [f"{t}'s places add to {sum(row):.3f}" for t, row in zip(feed["matrix"]["teams"], probs)
              if abs(sum(row) - 1) > ROUNDING]
    wrong += [f"place {i} adds to {sum(col):.3f}" for i, col in enumerate(zip(*probs), 1) if abs(sum(col) - 1) > ROUNDING]
    return _result("output_adds_up", not wrong, "; ".join(wrong[:5]) or "1 title, 4 top-four places, 3 relegated")


def is_possible(feed: dict) -> dict:
    """No club forecast below the points it has or above what it can still win, and no chance outside 0 to 100%."""
    wrong = []
    for c in feed["clubs"]:
        low, high = c["pts_now"], c["pts_now"] + 3 * (MATCHES - c["played"])
        if not low <= c["pts_p10"] <= c["pts_p90"] <= high or not low <= c["exp_pts"] <= high:
            wrong.append(f"{c['team']} forecast {c['exp_pts']:.1f} points, possible {low} to {high}")
        wrong += [f"{c['team']} {k} {c[k]}" for k in PLACES if not 0 <= c[k] <= 1]
    return _result("output_is_possible", not wrong, "; ".join(wrong[:5]) or "every forecast is within reach")


def matches_saved_copy(feed: dict, saved: dict | None, history: dict) -> dict:
    """The page, this gameweek's saved copy and the last point on the history charts all say the same thing."""
    week, wrong = feed["meta"]["matchweek"], []
    if saved != feed:
        wrong.append(f"the saved copy of Gameweek {week} is " + ("missing" if saved is None else "different"))
    if not history["matchweeks"] or history["matchweeks"][-1]["matchweek"] != week:
        wrong.append(f"the history charts do not end at Gameweek {week}")
    else:
        wrong += [f"{c['team']} {k} differs on the history chart" for c in feed["clubs"] for k in PLACES
                  if abs(history["clubs"].get(c["team"], {}).get(k, [-1])[-1] - c[k]) > 1e-9]
    return _result("output_matches_saved_copy", not wrong, "; ".join(wrong[:5]) or f"page and saved Gameweek {week} agree")


def big_moves(feed: dict, before: dict | None) -> dict:
    """Name any chance that moved a long way since the last gameweek.

    A warning, not a stop: late in the season one result really can move a club this far."""
    if before is None:
        return {"gate": "output_big_moves", "status": "skipped", "detail": "no earlier gameweek", "blocking": False}
    old = {c["team"]: c for c in before["clubs"]}
    moves = sorted(((abs(c[k] - old[c["team"]][k]), c["team"], k) for c in feed["clubs"] if c["team"] in old for k in PLACES),
                   reverse=True)
    size, team, key = moves[0]
    far = [f"{t} {k} {s * 100:.0f} points" for s, t, k in moves if s > BIG_MOVE]
    return _result("output_big_moves", not far, "look at: " + "; ".join(far[:5]) if far
                   else f"largest move {size * 100:.0f} points ({team}, {key})", blocking=False)


def check_site(site: Path) -> list[dict]:
    """Read the files as they will be published and check them. Raises GateError naming what failed."""
    site = Path(site)

    def read(path: Path):
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    feed, history = read(site / "feed.json"), read(site / "history.json")
    if feed is None or history is None:
        raise GateError(f"feed.json or history.json is missing from {site}")
    week = feed["meta"]["matchweek"]
    earlier = [w for p in (site / "snapshots").glob("mw*.json") if (w := int(p.stem[2:])) < week]
    before = read(site / "snapshots" / f"mw{max(earlier):02d}.json") if earlier else None
    results = [is_complete(feed), adds_up(feed), is_possible(feed),
               matches_saved_copy(feed, read(site / "snapshots" / f"mw{week:02d}.json"), history), big_moves(feed, before)]
    failed = [r for r in results if r["status"] == "fail"]
    if failed:
        raise GateError("; ".join(f"{r['gate']}: {r['detail']}" for r in failed))
    return results


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    on_github = os.environ.get("GITHUB_ACTIONS") == "true"
    try:
        results = check_site(Path(args[0] if args else "site"))
    except GateError as e:
        print(f"{'::error::' if on_github else ''}Not publishing. {e}")
        return 1
    for r in results:
        print(f"{'::warning::' if on_github and r['status'] == 'warn' else ''}{r['gate']}: {r['status']} ({r['detail']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
