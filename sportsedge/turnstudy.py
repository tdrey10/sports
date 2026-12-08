"""Quick turnaround: a late game, then an early game the next day (study of 2026-12-08).

Idea: rest DAYS were tested (10-17, 10-28) and priced. This looks inside a back-to-back at the
HOURS between a team's last start and this one. MLB's night game then day game ("day game after
night game") and an NBA/NHL/college hoops back-to-back where the second game starts under 24h
after the first leave the least sleep and travel time. Does the market price that, or only the
day count? Cuts fixed up front, never tuned: tight = 12 to under 20 hours between starts (MLB)
or 12 to under 24 hours (NBA, NHL, college hoops); doubleheaders (under 12h) are left out.
Rested = 40+ hours. Spots for the bet side: own team tight, opponent tight, own tight vs a
rested opponent, opponent tight vs own rested. Bets: +100..+220 dog ML, -170..-120 lock-price
favorite ML, spread (MLB/NHL run/puck line) at the real closing price, and the game total
(over/under) when either side is tight. Closing lines 2018+: seasons through TUNE_LAST tune,
later ones are blind. Luck control: random tenths of all bets through the same bar.
Data: data/lines/espn/<sport>.
"""

from __future__ import annotations

import random
from pathlib import Path

from .atsstudy import cover_margin
from .linestudies import SMALL_DOG, TUNE_LAST, G, _dog, load, verdict
from .nflhist import Record

STUDY = "64 quick turnaround"
SPORTS = ("nba", "ncaab", "mlb", "nhl")
TIGHT = {"mlb": 20.0, "nba": 24.0, "nhl": 24.0, "ncaab": 24.0}  # hours between starts, upper cut
MIN_HOURS = 12.0  # under this is a doubleheader, not a turnaround
RESTED = 40.0
MAX_GAP_DAYS = 30  # a longer gap is a new season / break: no turnaround at all


def turnaround_hours(games: list[G]) -> list[dict]:
    """Per game: {"home": h, "away": h} hours since each team's previous start (None if none)."""
    last: dict[str, object] = {}
    out = []
    for g in games:
        row = {}
        for side, team in (("home", g.home), ("away", g.away)):
            prev = last.get(team)
            h = None if prev is None else (g.start - prev).total_seconds() / 3600
            row[side] = h if h is not None and h <= MAX_GAP_DAYS * 24 else None
            last[team] = g.start
        out.append(row)
    return out


def state(h: float | None, sport: str) -> str | None:
    if h is None or h < MIN_HOURS:
        return None
    if h < TIGHT[sport]:
        return "tight"
    return "rested" if h >= RESTED else None


def spots(hours: dict, side: str, sport: str) -> list[str]:
    other = "away" if side == "home" else "home"
    own, opp = state(hours[side], sport), state(hours[other], sport)
    out = []
    if own == "tight":
        out.append("own team on a quick turnaround")
        if opp == "rested":
            out.append("own team quick turnaround vs a rested opponent")
    if opp == "tight":
        out.append("opponent on a quick turnaround")
        if own == "rested":
            out.append("opponent quick turnaround, own team rested")
    return out


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 100, seed: int = 64) -> None:
    hours = turnaround_hours(games)
    rng = random.Random(f"{seed}:{sport}")
    chosen = [[rng.random() < 0.1 for _ in games] for _ in range(n_random)]

    def put(book, key, g, price, res):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for i, g in enumerate(games):
        if g.season < 2018:
            continue
        bets = []  # (spot list, kind, price, result)
        for side in ("home", "away"):
            sp = spots(hours[i], side, sport)
            p = g.ml.get(side)
            if _dog(p, *SMALL_DOG):
                bets.append((sp, "dog ML", p, g.won(side)))
            elif p is not None and -170 <= p <= -120:
                bets.append((sp, "lock-price fav ML", p, g.won(side)))
            so = g.spread_odds.get(side) if g.spread is not None else None
            if so:
                m = cover_margin(g, side)
                bets.append((sp, "spread", so, 1.0 if m > 0 else 0.0 if m < 0 else 0.5))
        if g.total is not None:
            pts = g.hs + g.as_
            tight = any(state(hours[i][s], sport) == "tight" for s in ("home", "away"))
            for k, sgn in (("over", 1), ("under", -1)):
                price = g.total_odds.get(k)
                if price:
                    d = sgn * (pts - g.total)
                    bets.append((["either team on a quick turnaround"] if tight else [], k, price,
                                 1.0 if d > 0 else 0.0 if d < 0 else 0.5))
        for k in range(n_random):
            if chosen[k][i]:
                for _, kind, price, res in bets:
                    put(control, f"random {k}", g, price, res)
        for sp, kind, price, res in bets:
            for s in sp:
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
