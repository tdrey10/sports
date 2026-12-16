"""Common opponents, tested blind (study of 2026-12-16).

Idea: when two teams have both played the same opponents earlier this season, comparing how each
did against THOSE teams is a like-for-like read the season averages blur (strength of schedule,
11-04, used every opponent's average; this compares the same opponents directly). Handicappers
lean on it, mostly in college sports where teams rarely meet. If the market prices season-long
numbers, a side the common opponents say is much better than its price may win more than the price
says, or (if the read is noise the market already sees through) less.

Per game, from earlier games of the same season only: each team's venue-adjusted margin against
each opponent (margin minus HFA at home, plus HFA on the road, neutral as is), averaged per opponent.
Common = opponents both sides faced (never each other), MIN_COMMON or more. Common-opponent home
margin = mean over common opponents of (home's margin vs C - away's margin vs C), plus HFA when not
neutral. Market home margin = minus the closing spread (NFL/NCAAF/NBA/NCAAB) or, for MLB/NHL, the
no-vig moneyline turned into a margin with the sport's margin sd. gap = common-opponent margin minus
the market's, for each side.

Cuts fixed up front, never tuned: EDGE per sport (about a third of a margin sd); spots "common opps
like the side by EDGE+", "by 2xEDGE+", "common opps dislike the side by EDGE+". Bets at the real
closing price: +100..+220 dog ML, -170..-120 lock-price favorite ML, spread (four spread sports).
Closing lines 2018+: seasons through TUNE_LAST tune, later ones are blind. Luck control: random
tenths of all those bets through the same bar. Data: data/lines/espn/<sport>.
"""

from __future__ import annotations

import random
from pathlib import Path
from statistics import NormalDist

from .formtrendstudy import DOG, LOCK, cover
from .linestudies import SPORTS, SPREAD_SPORTS, TUNE_LAST, G, _fair, load, margin_sd, verdict
from .nflhist import Record

STUDY = "75 common opponents"
HFA = {"nfl": 2.0, "ncaaf": 2.5, "nba": 2.5, "ncaab": 3.0, "nhl": 0.2, "mlb": 0.15}
EDGE = {"nfl": 4.0, "ncaaf": 6.0, "nba": 4.0, "ncaab": 4.0, "nhl": 0.75, "mlb": 1.25}
MIN_COMMON = {"nfl": 2, "ncaaf": 2, "nba": 5, "ncaab": 3, "nhl": 5, "mlb": 4}
MLB_NHL_SD = {"nhl": 2.4, "mlb": 4.4}  # margin sd for turning a moneyline into a margin (no real spread)


def common_margins(games: list[G]) -> list[float | None]:
    """Per game: the common-opponent home margin (venue-adjusted, HFA added back when not neutral),
    from earlier games of the same season only; None with too few common opponents."""
    out: list[float | None] = []
    season = None
    vs: dict = {}  # team -> opponent -> [sum of adjusted margins, n]
    for g in games:
        if g.season != season:
            season = g.season
            vs.clear()
        hfa = HFA.get(g.sport, 0.0)
        a, b = vs.get(g.home, {}), vs.get(g.away, {})
        common = [c for c in a if c in b and c not in (g.home, g.away)]
        if len(common) >= MIN_COMMON.get(g.sport, 3):
            diff = sum(a[c][0] / a[c][1] - b[c][0] / b[c][1] for c in common) / len(common)
            out.append(diff + (0.0 if g.neutral else hfa))
        else:
            out.append(None)
        adj = 0.0 if g.neutral else hfa
        for t, o, m in ((g.home, g.away, g.margin - adj), (g.away, g.home, -g.margin + adj)):
            d = vs.setdefault(t, {}).setdefault(o, [0.0, 0])
            d[0] += m
            d[1] += 1
    return out


def market_margin(g: G, sd: float) -> float | None:
    """The closing market's expected home margin."""
    if g.sport in SPREAD_SPORTS:
        return None if g.spread is None else -g.spread
    f = _fair(g.ml)
    if not f or not 0 < f["home"] < 1:
        return None
    return sd * NormalDist().inv_cdf(f["home"])


def tags(gap: float, edge: float) -> list[str]:
    """Spots for one side, given gap = common-opponent margin minus the market's, for that side."""
    out = []
    if gap >= edge:
        out.append("common opps like the side by EDGE+")
        if gap >= 2 * edge:
            out.append("common opps like the side by 2xEDGE+")
    elif gap <= -edge:
        out.append("common opps dislike the side by EDGE+")
    return out


def bets(g: G, side: str) -> list[tuple[str, float, float]]:
    out = []
    p = g.ml.get(side)
    if p is not None and DOG[0] <= p <= DOG[1]:
        out.append(("dog ML", p, g.won(side)))
    elif p is not None and LOCK[0] <= p <= LOCK[1]:
        out.append(("lock-price fav ML", p, g.won(side)))
    if g.sport in SPREAD_SPORTS and g.spread is not None and g.spread_odds.get(side):
        out.append(("spread", g.spread_odds[side], cover(g, side)))
    return out


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 100, seed: int = 75) -> None:
    sd = margin_sd(games) if sport in SPREAD_SPORTS else MLB_NHL_SD.get(sport, 3.0)
    co = common_margins(games)
    rng = random.Random(f"{seed}:{sport}")
    chosen = [[rng.random() < 0.1 for _ in games] for _ in range(n_random)]

    def put(book, key, g, price, res):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for i, g in enumerate(games):
        if g.season < 2018:
            continue
        mk = market_margin(g, sd)
        for side in ("home", "away"):
            kinds = bets(g, side)
            if not kinds:
                continue
            for k in range(n_random):
                if chosen[k][i]:
                    for _, price, res in kinds:
                        put(control, f"random {k}", g, price, res)
            if co[i] is None or mk is None:
                continue
            gap = (co[i] - mk) * (1 if side == "home" else -1)
            for s in tags(gap, EDGE.get(sport, 1.0)):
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
