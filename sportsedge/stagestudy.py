"""Totals and spreads by point in the season, tested blind (study of 2026-12-25).

Idea: do totals and spreads go soft at a point in the season? Early lines lean on last year, scoring
drifts (rusty offenses in November, tired legs in March), and books adjust a whole sport at once.
The season timing study (Oct 22) only bet moneylines, and the factor study only looked at a team's
first few games, so the middle and the end of the season were never tested for totals or spreads.

Phase = where BOTH teams are in their season: the phases of seasonstudy.py, fixed up front in October
for the moneyline test, reused here untouched. A game counts only when both teams are in the same phase.
Regular season only (postseasonstudy.py covered the rest). Bets, at the real closing price:
  over / under (six sports), favorite / dog against the spread (NFL, college football, NBA, college hoops).
Closing lines 2018+: seasons through TUNE_LAST tune, later ones are blind.
Luck control: random tenths of the same bets, per sport and bet kind, through the same bar.
Data: data/lines/espn/<sport>/<season>.csv.gz.
"""

from __future__ import annotations

import random
from pathlib import Path

from .linestudies import SPORTS, SPREAD_SPORTS, TUNE_LAST, G, annotate, load, verdict
from .nflhist import Record
from .reststudy import result
from .rolestudy import report, z_blind  # noqa: F401  (report: same table layout)
from .seasonstudy import PHASES

STUDY = "82 totals and spreads by season stage"
POSTSEASON = "3"  # ESPN season type


def phase(g: G, sport: str) -> str | None:
    """The season phase both teams are in (games played before this one), or None if they differ."""
    if g.stype == POSTSEASON:
        return None
    a, b = g.ctx["home"]["played"], g.ctx["away"]["played"]
    for label, lo, hi in PHASES.get(sport, []):
        if lo <= a <= hi and lo <= b <= hi:
            return label
    return None


def bets(g: G, sport: str) -> list[tuple[str, float, float]]:
    """(kind, price, result) for every bet this game offers."""
    out = []
    res = result(g)
    if res is not None:
        out += [("under", g.total_odds["under"], res[0]), ("over", g.total_odds["over"], res[1])]
    if sport in SPREAD_SPORTS and g.spread and g.spread_odds["home"] and g.spread_odds["away"]:
        fav = "home" if g.spread < 0 else "away"
        for kind, side in (("spread favorite", fav), ("spread dog", "away" if fav == "home" else "home")):
            m = g.margin + g.spread if side == "home" else -g.margin - g.spread
            out.append((kind, g.spread_odds[side], 1.0 if m > 0 else 0.0 if m < 0 else 0.5))
    return out


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 50, seed: int = 82,
          seasons: dict | None = None) -> None:
    rng = random.Random(f"{seed}:{sport}")
    annotate(games)
    for g in games:
        if g.stype == POSTSEASON:
            continue
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        ph = phase(g, sport)
        for kind, price, res in bets(g, sport):
            for k in range(n_random):
                if rng.random() < 0.1:
                    _put(control, (sport, kind, k), arm, price, res)
            if ph:
                _put(recs, (sport, f"{kind}: {ph}"), arm, price, res)
                if seasons is not None:
                    seasons.setdefault((sport, f"{kind}: {ph}"), {}).setdefault(g.season, Record()).add(price, res)


def _put(book: dict, key, arm: str, price: float, res: float) -> None:
    book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)


def run(lines_dir: Path, sports=SPORTS, random_n: int = 50) -> dict:
    recs: dict = {}
    control: dict = {}
    seasons: dict = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if not any(folder.glob("*.csv.gz")):
            continue
        study(load(folder, sport), sport, recs, control, random_n, seasons=seasons)
    rows = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(r, k[1]),
             "z_blind": None if z_blind(r) is None else round(z_blind(r), 2),
             **{a: r[a].to_dict() for a in r},
             "by_season": {str(s): [x.bets, round(x.flat_roi, 3)] for s, x in sorted(seasons[k].items())
                           if x.flat_roi is not None}}
            for k, r in sorted(recs.items())]
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                      "strong": fakes.count("STRONG")}}
