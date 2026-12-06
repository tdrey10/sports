"""Blown leads and big comebacks: is a side mispriced right after one? (study of 2026-12-06)

Idea: a team that led big at halftime and still lost (a collapse) looks fragile and may get
priced too low next time out; a team that came back from a big halftime hole looks gritty and
may get priced too high. The final score alone hides both stories, so the market might miss them
(or over-react). The test is the side's own last game this season and the opponent's, from the
archive's first-half scores (MLB: first five innings). Cuts fixed up front, never tuned:
a big halftime lead is BIG points (NFL/college football 14, NBA 15, college hoops 12, MLB 4 runs,
NHL 2 goals where first-period-pair data exists). Tested for +100..+220 moneyline dogs,
-170..-120 moneyline favorites and spread bets at the real closing price. Earlier games only,
resets each season. Closing lines 2018+: seasons through TUNE_LAST tune, later ones are blind.
Luck control: random tenths of all bets through the same bar. Data: data/lines/espn/<sport>.
"""

from __future__ import annotations

import random
from pathlib import Path

from .atsstudy import cover_margin
from .linestudies import SMALL_DOG, TUNE_LAST, G, _dog, load, verdict
from .nflhist import Record

STUDY = "62 blown lead / comeback"
SPORTS = ("nfl", "ncaaf", "nba", "ncaab", "mlb", "nhl")
BIG = {"nfl": 14, "ncaaf": 14, "nba": 15, "ncaab": 12, "mlb": 4, "nhl": 2}
KINDS = ("blew a big lead", "came back from a big hole")


def game_story(g: G, side: str, big: float) -> str | None:
    """'blew a big lead' (led by big+ at the half, lost), 'came back from a big hole' (trailed by
    big+ at the half, won), 'other', or None without first-half scores."""
    h, a = g.h1.get("home"), g.h1.get("away")
    if h is None or a is None:
        return None
    lead = (h - a) if side == "home" else (a - h)
    won = g.won(side)
    if lead >= big and won == 0.0:
        return KINDS[0]
    if lead <= -big and won == 1.0:
        return KINDS[1]
    return "other"


def last_story(games: list[G], sport: str) -> list[dict]:
    """Each game's side -> how that team's previous game this season went (game_story), or None."""
    big = BIG[sport]
    last: dict[str, str | None] = {}
    season = None
    out = []
    for g in games:
        if g.season != season:
            season = g.season
            last.clear()
        out.append({"home": last.get(g.home), "away": last.get(g.away)})
        for side in ("home", "away"):
            last[g.home if side == "home" else g.away] = game_story(g, side, big)
    return out


def spots(prior: dict, side: str) -> list[str]:
    other = "away" if side == "home" else "home"
    return [f"{who} last game: {prior[key]}" for who, key in (("own", side), ("opponent", other))
            if prior.get(key) in KINDS]


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 100, seed: int = 62) -> None:
    priors = last_story(games, sport)
    rng = random.Random(f"{seed}:{sport}")
    chosen = [[rng.random() < 0.1 for _ in games] for _ in range(n_random)]

    def put(book, key, g, price, res):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for i, g in enumerate(games):
        for side in ("home", "away"):
            kinds = []
            p = g.ml.get(side)
            if _dog(p, *SMALL_DOG):
                kinds.append(("dog ML", p, g.won(side)))
            elif p is not None and -170 <= p <= -120:
                kinds.append(("lock-price fav ML", p, g.won(side)))
            sp = g.spread_odds.get(side) if g.spread is not None else None
            if sp:
                m = cover_margin(g, side)
                kinds.append(("spread", sp, 1.0 if m > 0 else 0.0 if m < 0 else 0.5))
            if not kinds:
                continue
            for k in range(n_random):
                if chosen[k][i]:
                    for _, price, res in kinds:
                        put(control, f"random {k}", g, price, res)
            for s in spots(priors[i], side):
                for kind, price, res in kinds:
                    put(recs, (sport, f"{kind}: {s}"), g, price, res)


def run(lines_dir: Path, sports=SPORTS, random_n: int = 100) -> dict:
    recs: dict = {}
    control: dict = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if not any(folder.glob("*.csv.gz")):
            continue
        study(load(folder, sport), sport, recs, control, random_n)
    rows = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(r, k[1]),
             **{a: r[a].to_dict() for a in r}} for k, r in sorted(recs.items())]
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                      "strong": fakes.count("STRONG")}}
