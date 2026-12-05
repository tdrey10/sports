"""Defense travels? Defense-first vs offense-first sides, tested blind (study of 2026-12-05).

Idea (old betting lore: "defense travels", "defensive dogs win ugly"): two teams can have the same
point margin, one by stopping people and one by outscoring them. The market prices the margin; does
it miss the style? A defensive dog keeps the game low and close, so it might win outright more than
its price says; an offense-first favorite might be overpriced.

Per team, from earlier games of the SAME season only (min MIN_GAMES played):
  offense = (points scored per game / league points per team-game so far) - 1
  defense = 1 - (points allowed per game / league points per team-game so far)
Cuts fixed up front, not tuned (STYLE per sport):
  defense-first: defense >= +STYLE and offense <= 0
  offense-first: offense >= +STYLE and defense <= 0
Tags for the bet side: defense-first, offense-first, defense-first vs offense-first, offense-first vs
defense-first, and (road only) defense-first on the road.
Bets at the real closing price: moneyline dogs (+100 to +220), lock-price favorites (-170 to -120),
and the spread side in the four spread sports. Closing lines: seasons through TUNE_LAST tune, later
ones are blind. Luck control: random tenths of all lock/dog sides through the same bar.
Data: data/lines/espn/<sport>/<season>.csv.gz.
"""

from __future__ import annotations

import random
from pathlib import Path

from .formtrendstudy import DOG, LOCK, cover
from .linestudies import SPORTS, SPREAD_SPORTS, TUNE_LAST, G, load, verdict
from .nflhist import Record

STUDY = "63 defense travels (defense-first vs offense-first sides)"
MIN_GAMES = {"nfl": 5, "ncaaf": 5, "nba": 12, "ncaab": 10, "nhl": 15, "mlb": 20}
STYLE = {"nfl": 0.08, "ncaaf": 0.10, "nba": 0.03, "ncaab": 0.05, "nhl": 0.08, "mlb": 0.08}


def style_of(pf: float, pa: float, n: int, league_ppg: float) -> tuple[float, float] | None:
    """(offense, defense) relative to the league, or None without games or league scoring."""
    if n <= 0 or league_ppg <= 0:
        return None
    return pf / n / league_ppg - 1.0, 1.0 - pa / n / league_ppg


def label(off_def: tuple[float, float] | None, cut: float) -> str | None:
    if off_def is None:
        return None
    off, dfn = off_def
    if dfn >= cut and off <= 0:
        return "defense-first"
    if off >= cut and dfn <= 0:
        return "offense-first"
    return None


def history(games: list[G]) -> list[dict]:
    """Per game, each side's style label (None until MIN_GAMES), from earlier games only."""
    out = []
    season = None
    tot: dict[str, list[float]] = {}  # team -> [pf, pa, games]
    lg = [0.0, 0]  # league points, team-games
    for g in games:
        if g.season != season:
            season = g.season
            tot.clear()
            lg = [0.0, 0]
        ppg = lg[0] / lg[1] if lg[1] else 0.0

        def lab(t):
            pf, pa, n = tot.get(t, [0.0, 0.0, 0])
            if n < MIN_GAMES[g.sport]:
                return None
            return label(style_of(pf, pa, n, ppg), STYLE[g.sport])

        out.append({"home": lab(g.home), "away": lab(g.away)})
        for t, mine, theirs in ((g.home, g.hs, g.as_), (g.away, g.as_, g.hs)):
            r = tot.setdefault(t, [0.0, 0.0, 0])
            r[0] += mine
            r[1] += theirs
            r[2] += 1
        lg[0] += g.hs + g.as_
        lg[1] += 2
    return out


def spots(g: G, f: dict) -> list[tuple[str, str, str]]:
    """(label, side, market) bets: market 'ml' at the closing moneyline or 'spread' at spread odds."""
    out = []
    for side, other in (("home", "away"), ("away", "home")):
        mine, theirs = f.get(side), f.get(other)
        if mine is None:
            continue
        tags = [mine]
        if theirs is not None and theirs != mine:
            tags.append(f"{mine} vs {theirs}")
        if mine == "defense-first" and side == "away" and not g.neutral:
            tags.append("defense-first on the road")
        p = g.ml.get(side)
        kind = None if p is None else "lock fav" if LOCK[0] <= p <= LOCK[1] else "dog" if DOG[0] <= p <= DOG[1] else None
        for tag in tags:
            if kind:
                out.append((f"{kind} on a {tag} side", side, "ml"))
            if g.sport in SPREAD_SPORTS and g.spread is not None and g.spread_odds.get(side):
                out.append((f"spread on a {tag} side", side, "spread"))
    return out


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 100, seed: int = 65) -> None:
    rng = random.Random(f"{seed}:{sport}")
    hist = history(games)

    def put(book, key, g, price, res):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for g, f in zip(games, hist):
        picks = [rng.random() < 0.1 for _ in range(n_random)]
        if g.margin == 0:
            continue
        for k, hit in enumerate(picks):
            if hit:
                side = "home" if rng.random() < 0.5 else "away"
                p = g.ml.get(side)
                if p is not None and (LOCK[0] <= p <= LOCK[1] or DOG[0] <= p <= DOG[1]):
                    put(control, f"random {k}", g, p, g.won(side))
        for lab, side, market in spots(g, f):
            if market == "ml":
                put(recs, (sport, lab), g, g.ml[side], g.won(side))
            else:
                put(recs, (sport, lab), g, g.spread_odds[side], cover(g, side))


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
