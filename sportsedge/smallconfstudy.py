"""Small-conference games, tested blind (study of 2026-12-27).

Idea: are prices softer in games few people watch? A book spends its effort on the big leagues, so a
game between two small-conference schools might carry a lazier number. The question came from our own
record: the college hoops Locks were 1-9, and 8 of the 10 games had a small-conference team in them. The league study (Dec 23) looked at
league against non-league play and at mismatched leagues, never at how big the league itself is.

Leagues and their strength come from LAST season only (leaguestudy.league_map and strengths). Each season
the teams are ranked by last season's league strength: the top quarter is 'big', the bottom third is
'small', the rest 'middle'. Fixed up front, nothing tuned. A game counts when both teams are in the same group.
Bets, regular season, at the real closing price: -170..-120 favorite ML (the Lock's price), +100..+220 dog
ML, favorite and dog against the spread, over, under.
Closing lines 2018+: seasons through TUNE_LAST are the first half of the bar, later ones are blind.
Luck control: random tenths of the same bets, per sport and bet kind, through the same bar.
Data: data/lines/espn/{ncaab,ncaaf}/<season>.csv.gz.
"""

from __future__ import annotations

import random
from collections import defaultdict
from pathlib import Path

from .leaguestudy import league_map, side_bets, strengths, total_bets
from .linestudies import TUNE_LAST, G, load, verdict
from .nflhist import Record
from .rolestudy import report, z_blind  # noqa: F401  (report: same table layout)

STUDY = "84 small-conference games (college)"
SPORTS = ("ncaab", "ncaaf")
BIG, SMALL = 1 / 4, 1 / 3  # shares of the teams, by last season's league strength
MIN_TEAMS = 12


def groups(strong: dict[str, float]) -> dict[str, str]:
    """team -> 'big' / 'middle' / 'small' league, ranked by league strength."""
    if len(strong) < MIN_TEAMS:
        return {}
    xs = sorted(strong.values())
    small, big = xs[int(len(xs) * SMALL) - 1], xs[-int(len(xs) * BIG)]
    return {t: "small" if v <= small else "big" if v >= big else "middle" for t, v in strong.items()}


def season_groups(games: list[G], sport: str) -> dict[int, dict[str, str]]:
    """season -> groups, each built from the season BEFORE it."""
    by: dict[int, list[G]] = defaultdict(list)
    for g in games:
        by[g.season].append(g)
    return {s + 1: groups(strengths(gs, league_map(gs, sport), sport)) for s, gs in by.items()}


def small_games(sport: str, matchups: list[tuple[str, str]], root="data") -> set[tuple[str, str]]:
    """Which of these (home, away) games are small-conference on both sides, by display name. College hoops only: that
    is where the Lock's price lost (-10.7% tuning, -7.5% blind, every season). A team we can't place never counts."""
    if sport != "ncaab" or not matchups:
        return set()
    from . import factorstudy

    games, names = factorstudy.history(sport, root)
    if not games:
        return set()
    grp = season_groups(games, sport).get(games[-1].season, {})
    return {(h, a) for h, a in matchups if grp.get(names.get(h)) == grp.get(names.get(a)) == "small"}


def bets(g: G) -> list[tuple[str, float, float]]:
    """(kind, price, result) for every bet this game offers."""
    out = list(total_bets(g))
    for side in ("home", "away"):
        for kind, price, res in side_bets(g, side):
            if kind == "spread":
                if not g.spread:
                    continue
                kind = "spread favorite" if (g.spread < 0) == (side == "home") else "spread dog"
            out.append((kind, price, res))
    return out


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 50, seed: int = 84,
          seasons: dict | None = None) -> None:
    rng = random.Random(f"{seed}:{sport}")
    where = season_groups(games, sport)
    for g in games:
        grp = where.get(g.season, {})
        a, b = grp.get(g.home), grp.get(g.away)
        if g.stype != "2" or a is None or b is None:
            continue
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        for kind, price, res in bets(g):
            for k in range(n_random):
                if rng.random() < 0.1:
                    _put(control, (sport, kind, k), arm, price, res)
            if a == b:
                key = (sport, f"{kind}: both {a}-league")
                _put(recs, key, arm, price, res)
                if seasons is not None:
                    seasons.setdefault(key, {}).setdefault(g.season, Record()).add(price, res)


def _put(book: dict, key, arm: str, price: float, res: float) -> None:
    book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)


def run(lines_dir: Path, sports=SPORTS, random_n: int = 50) -> dict:
    recs: dict = {}
    control: dict = {}
    seasons: dict = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if any(folder.glob("*.csv.gz")):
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
