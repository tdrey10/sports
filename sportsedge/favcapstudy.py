"""Favorites from -200 to -171, tested blind (study of 2026-12-24).

Idea: on Dec 23 the owner moved the favorite cap to -200 ("If it's not over -200 post it... Cause I can
parlay that with another one"). Every earlier study stopped at -170 (linestudies.MAX_FAV), so nobody had
checked the new prices, and the money spots had never been tested there. Three questions:
1. Do -200..-171 moneyline favorites pay on their own: all, home, road, per sport?
2. Do the favorite spots that carry money (WIRED, proven on -170..-101) keep paying at -200..-171?
3. Do two of them parlayed pay? Legs are paired in start order within a sport and day, never reused.
The same spots at -170..-101 are printed next to them as the yardstick (REFERENCE rows, not tests).

Regular-season and postseason games for 1 and 3; the spots use the same games their own studies used.
Closing lines 2018+: seasons through TUNE_LAST tune, later ones are blind. Nothing here is tuned: the
band is the owner's. Luck control: random tenths of the same band's bets through the same bar.
Data: data/lines/espn/<sport>/<season>.csv.gz.
"""

from __future__ import annotations

import random
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

from . import nbastudy
from .factorstudy import FOOTBALL, SPORTS, Tracker, active
from .linestudies import TUNE_LAST, G, load, verdict
from .nflhist import Record
from .odds import american_to_decimal, decimal_to_american
from .rolestudy import _pct, z_blind

STUDY = "81 favorites -200 to -171"
BAND = (-200, -171)
TESTED = (-170, -101)
REFERENCE = "reference: "  # the already-tested prices: a yardstick, never counted as a test
# The favorite spots that carry money on Dec 24, 2026 (proven.passed), by study.
WIRED = {
    "nba": ("back: off a blowout win (20+)", "back: 3rd+ straight home game"),
    "ncaaf": ("fade: on a 3+ game losing streak",),
    "ncaab": ("ride: hot (last 5 games 10+ pts over its season)",),
}


def in_band(price: float | None, band: tuple[int, int] = BAND) -> bool:
    return price is not None and band[0] <= price <= band[1]


def spot_hits(games: list[G], sport: str) -> list[dict[str, list[str]]]:
    """Per game: side -> the WIRED spots that side is in, from earlier games only (its own study's rules)."""
    want = set(WIRED.get(sport, ()))
    out: list[dict[str, list[str]]] = [{"home": [], "away": []} for _ in games]
    if not want:
        return out
    tr, venue = Tracker(sport), sport in FOOTBALL + ("mlb",)
    feats = nbastudy.features(games, nbastudy.PARAMS[sport]) if sport in nbastudy.PARAMS else [None] * len(games)
    rules = nbastudy.rules(nbastudy.PARAMS[sport]) if sport in nbastudy.PARAMS else {}
    for i, g in enumerate(games):
        tr._new_season(g.season)
        if g.season >= 2018 and g.stype != "3":
            kw = {"tzo": g.tzo, "elev": g.elev, "indoor": g.indoor if venue else True, "temp": g.temp,
                  "wind": g.wind, "rain": g.rain}
            c = {"home": tr.ctx(g.home, g.away, "home", g.start, g.neutral, **kw),
                 "away": tr.ctx(g.away, g.home, "away", g.start, g.neutral, **kw)}
            for side, other in (("home", "away"), ("away", "home")):
                out[i][side] += [v for v in (f"{d}: {n}" for d, n in active(sport, c[side], c[other])) if v in want]
        if feats[i]:
            for side, other in (("home", "away"), ("away", "home")):
                out[i][side] += [v for v in want if v in rules and rules[v](feats[i][side], feats[i][other])]
        tr.add(g)
    return out


def parlays(legs: list[tuple[G, float, float]]) -> list[tuple[G, float, float]]:
    """Two-leg parlays: legs of one US game day paired in start order. A pushed leg drops out."""
    days: dict = defaultdict(list)
    for leg in legs:
        days[(leg[0].start - timedelta(hours=10)).date()].append(leg)
    out = []
    for day in days.values():
        for (g, p1, r1), (_, p2, r2) in zip(day[::2], day[1::2]):
            if 0.0 in (r1, r2):
                out.append((g, decimal_to_american(american_to_decimal(p1) * american_to_decimal(p2)), 0.0))
                continue
            dec = (american_to_decimal(p1) if r1 == 1 else 1.0) * (american_to_decimal(p2) if r2 == 1 else 1.0)
            out.append((g, decimal_to_american(dec), 1.0) if dec > 1 else (g, p1, 0.5))
    return out


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 50, seed: int = 81) -> None:
    rng = random.Random(f"{seed}:{sport}")

    def put(book, key, g, price, res):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    legs = []
    for g, hits in zip(games, spot_hits(games, sport)):
        if g.season < 2018:
            continue
        for side in ("home", "away"):
            price = g.ml.get(side)
            if in_band(price, TESTED):
                put(recs, (sport, f"{REFERENCE}all favorites -170 to -101"), g, price, g.won(side))
                for v in hits[side]:
                    put(recs, (sport, f"{REFERENCE}{v}, -170 to -101"), g, price, g.won(side))
            if not in_band(price):
                continue
            res = g.won(side)
            legs.append((g, price, res))
            labels = ["all favorites"] + ([] if g.neutral else [f"{'home' if side == 'home' else 'road'} favorites"])
            for v in labels + hits[side]:
                put(recs, (sport, v), g, price, res)
            for i in range(n_random):
                if rng.random() < 0.1:
                    put(control, (sport, i), g, price, res)
    for g, price, res in parlays(legs):
        put(recs, (sport, "two-leg parlay"), g, price, res)


def run(lines_dir: Path, sports=SPORTS, random_n: int = 50) -> dict:
    recs: dict = {}
    control: dict = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if any(folder.glob("*.csv.gz")):
            study(load(folder, sport), sport, recs, control, random_n)
    rows = [{"study": STUDY, "sport": k[0], "variant": k[1],
             "verdict": "" if k[1].startswith(REFERENCE) else verdict(r, k[1]),
             "z_blind": None if z_blind(r) is None else round(z_blind(r), 2),
             **{a: r[a].to_dict() for a in r}} for k, r in sorted(recs.items())]
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                      "strong": fakes.count("STRONG")}}


def report(res: dict) -> str:
    lines = [STUDY]
    for r in res["rows"]:
        t, b = r["in_sample"], r["blind"]
        lines.append(f"{r['sport']:6} {r['variant'][:62]:62} tune {t['bets']:5} {_pct(t):>7}  "
                     f"blind {b['bets']:5} {_pct(b):>7} z {r['z_blind']}  {r['verdict']}")
    c = res["control"]
    lines.append(f"luck control: {c['proven']} of {c['spots']} random spots passed ({c['strong']} strong)")
    return "\n".join(lines)
