"""Last year's reputation: does the market price a team off last season early in the new one?
(study of 2026-12-07)

Idea: early in a season there is little current form to go on, so prices may lean on last
season's record. Teams regress toward .500 and rosters turn over, so last year's top teams may be
priced too high and last year's bottom teams too low for the first few weeks. The test reads a
team's last REGULAR-season win % from the archive (the previous season's file, 10+ games) and
tags its first EARLY games of the new regular season. Cuts fixed up front, never tuned:
top = last season .650+ (NHL .600, MLB .580), bottom = .350 or worse (NHL .400, MLB .420);
early = the team's first 4 games (NFL, college football), 8 (college hoops), 15 (NBA, NHL)
or 25 (MLB). Spots for the bet side: own team was last year's top / bottom, opponent was.
Bets: +100..+220 dog ML, -170..-120 lock-price favorite ML, spread (MLB/NHL: run/puck line)
at the real closing price. Closing lines 2018+: seasons through TUNE_LAST tune, later ones are
blind. Luck control: random tenths of all early-season bets through the same bar.
Data: data/lines/espn/<sport>.
"""

from __future__ import annotations

import random
from pathlib import Path

from .atsstudy import cover_margin
from .linestudies import SMALL_DOG, TUNE_LAST, G, _dog, load, verdict
from .nflhist import Record

STUDY = "63 last year's reputation"
SPORTS = ("nfl", "ncaaf", "nba", "ncaab", "mlb", "nhl")
TOP = {"nhl": 0.600, "mlb": 0.580}
BOTTOM = {"nhl": 0.400, "mlb": 0.420}
TOP_DEFAULT, BOTTOM_DEFAULT = 0.650, 0.350
EARLY = {"nfl": 4, "ncaaf": 4, "ncaab": 8, "nba": 15, "nhl": 15, "mlb": 25}
MIN_LAST = 10  # games last season to have a reputation at all


def regular(g: G) -> bool:
    return g.stype in ("", "2", "REG")


def last_season_pct(games: list[G]) -> dict[tuple[int, str], float]:
    """(season, team) -> that team's regular-season win % in the PREVIOUS season (10+ games)."""
    tally: dict[tuple[int, str], list[float]] = {}
    for g in games:
        if not regular(g) or g.hs == g.as_:
            continue
        for team, side in ((g.home, "home"), (g.away, "away")):
            w = tally.setdefault((g.season, team), [0.0, 0.0])
            w[0] += g.won(side)
            w[1] += 1
    return {(s + 1, t): w / n for (s, t), (w, n) in tally.items() if n >= MIN_LAST}


def reputation(pct: float | None, sport: str) -> str | None:
    if pct is None:
        return None
    if pct >= TOP.get(sport, TOP_DEFAULT):
        return "last year's top team"
    if pct <= BOTTOM.get(sport, BOTTOM_DEFAULT):
        return "last year's bottom team"
    return None


def early_tags(games: list[G], sport: str) -> list[dict | None]:
    """Per game: {"home": tag, "away": tag} while BOTH teams are within their first EARLY[sport]
    regular-season games (games played before this one), else None. Tags come from last season only."""
    prev = last_season_pct(games)
    played: dict[tuple[int, str], int] = {}
    out: list[dict | None] = []
    for g in games:
        if not regular(g):
            out.append(None)
            continue
        nh, na = played.get((g.season, g.home), 0), played.get((g.season, g.away), 0)
        if nh < EARLY[sport] and na < EARLY[sport]:
            out.append({"home": reputation(prev.get((g.season, g.home)), sport),
                        "away": reputation(prev.get((g.season, g.away)), sport)})
        else:
            out.append(None)
        played[(g.season, g.home)] = nh + 1
        played[(g.season, g.away)] = na + 1
    return out


def spots(tags: dict, side: str) -> list[str]:
    other = "away" if side == "home" else "home"
    return [f"{who} was {tags[key]}" for who, key in (("own team", side), ("opponent", other)) if tags.get(key)]


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 100, seed: int = 63) -> None:
    tags = early_tags(games, sport)
    rng = random.Random(f"{seed}:{sport}")
    chosen = [[rng.random() < 0.1 for _ in games] for _ in range(n_random)]

    def put(book, key, g, price, res):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for i, g in enumerate(games):
        if tags[i] is None:
            continue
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
            for s in spots(tags[i], side):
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
