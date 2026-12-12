"""Price whiplash: a team's price swinging hard from its last game to this one (study of 2026-12-12).

Idea: a team that closed as a big favorite last time out and is a dog today (a "fallen favorite"),
or one that closed as a big dog and is a favorite today (a "risen dog"), gets priced off the new
matchup alone. Most of the swing is honest (a better opponent, the road), but bettors anchor on
the last price they saw, and books shade toward what bettors will take. Does the side the market
just turned on win more than its price says, or less? Earlier studies looked at last game RESULTS
(bounce-back, upset hangover, blown leads) and learned ratings (market overreaction, 11-17); none
looked at the change in the team's own closing PRICE.

Cuts fixed up front, never tuned: last game's closing no-vig win chance of 65%+ = big favorite,
35% or less = big dog; a swing of 30+ points in the no-vig win chance from the last game to this
one = whiplash (down = the market now likes it less, up = more). Same season only, earlier games
only. Spots for the bet side (own team and opponent): last game a big favorite, last game a big
dog, price swung 30+ down, price swung 30+ up. Bets: +100..+220 dog ML, -170..-120 lock-price
favorite ML, spread (MLB/NHL run/puck line) at the real closing price. Closing lines 2018+:
seasons through TUNE_LAST tune, later ones are blind. Luck control: random tenths of all bets
through the same bar. Data: data/lines/espn/<sport>.
"""

from __future__ import annotations

import random
from pathlib import Path

from .atsstudy import cover_margin
from .linestudies import SMALL_DOG, TUNE_LAST, G, _dog, _fair, load, verdict
from .nflhist import Record

STUDY = "65 price whiplash"
SPORTS = ("nfl", "ncaaf", "nba", "ncaab", "mlb", "nhl")
BIG_FAV = 0.65
BIG_DOG = 0.35
SWING = 0.30


def fair_chances(games: list[G]) -> list[dict]:
    """Per game: {"home": p, "away": p} closing no-vig win chances (None when a price is missing)."""
    out = []
    for g in games:
        f = _fair(g.ml)
        out.append({"home": f["home"], "away": f["away"]} if f else {"home": None, "away": None})
    return out


def last_prices(games: list[G], fair: list[dict]) -> list[dict]:
    """Per game: {"home": p, "away": p} each team's no-vig win chance in its previous game this season
    (None if it has none, or that game had no price). The game's own price never leaks in."""
    last: dict[str, float | None] = {}
    season = None
    out = []
    for g, f in zip(games, fair):
        if g.season != season:
            season = g.season
            last.clear()
        out.append({"home": last.get(g.home), "away": last.get(g.away)})
        last[g.home], last[g.away] = f["home"], f["away"]
    return out


def states(prev: float | None, now: float | None) -> list[str]:
    """What a team's price did: last game a big favorite / big dog, and a 30+ point swing."""
    if prev is None:
        return []
    out = []
    if prev >= BIG_FAV:
        out.append("last game a big favorite")
    elif prev <= BIG_DOG:
        out.append("last game a big dog")
    if now is not None:
        if now - prev <= -SWING:
            out.append("price swung 30+ pts down")
        elif now - prev >= SWING:
            out.append("price swung 30+ pts up")
    return out


def spots(prev: dict, now: dict, side: str) -> list[str]:
    other = "away" if side == "home" else "home"
    return ([f"own {s}" for s in states(prev[side], now[side])]
            + [f"opponent {s}" for s in states(prev[other], now[other])])


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 100, seed: int = 65) -> None:
    fair = fair_chances(games)
    prev = last_prices(games, fair)
    rng = random.Random(f"{seed}:{sport}")
    chosen = [[rng.random() < 0.1 for _ in games] for _ in range(n_random)]

    def put(book, key, g, price, res):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for i, g in enumerate(games):
        if g.season < 2018:
            continue
        for side in ("home", "away"):
            kinds = []
            p = g.ml.get(side)
            if _dog(p, *SMALL_DOG):
                kinds.append(("dog ML", p, g.won(side)))
            elif p is not None and -170 <= p <= -120:
                kinds.append(("lock-price fav ML", p, g.won(side)))
            so = g.spread_odds.get(side) if g.spread is not None else None
            if so:
                m = cover_margin(g, side)
                kinds.append(("spread", so, 1.0 if m > 0 else 0.0 if m < 0 else 0.5))
            if not kinds:
                continue
            for k in range(n_random):
                if chosen[k][i]:
                    for _, price, res in kinds:
                        put(control, f"random {k}", g, price, res)
            for s in spots(prev[i], fair[i], side):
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
