"""Fast and slow starters, tested blind (study of 2026-12-22).

Idea: some teams play their best ball early (scripted drives, a deep starting five, a good top of
the order) and others come out flat and rally. Books hang the first-half line mostly as a squeeze
of the full-game line, so a team whose first halves run clearly better than its full games should
may be cheap in the first half, and a flat starter overpriced. Never tested before: earlier studies
used the LAST game's second half (finish), the last game's blown lead, and the gap between the
half and full-game PRICES, never a team's season-long first-half profile.

Start index = a side's average first-half margin this season minus SHARE x its average final
margin, from EARLIER games only (MIN_GAMES of them; resets each season). SHARE is how much of a
final margin is there at the half (least squares through zero, tuning seasons only). Fast = top
quarter of the tuning seasons' indexes, slow = bottom quarter; quarters set up front, never tuned.
MLB's "half" is the first five innings. NHL has no first-period lines in the archive: skipped.
Spots, from the side bet: it's a fast starter / a slow starter / fast vs a slow opponent / slow vs
a fast one. Bets at the real closing price: first-half ML and first-half spread (-170 to +220),
full-game dog ML (+100 to +220) and lock-price favorite ML (-170 to -120).
Seasons through TUNE_LAST tune, later ones are blind. Luck control: random tenths of every bet
kind through the same bar. Data: data/lines/espn/<sport>/<season>.csv.gz.
"""

from __future__ import annotations

import random
from pathlib import Path

from .halfgapstudy import half_result
from .linestudies import SMALL_DOG, TUNE_LAST, G, _dog, load, verdict
from .nflhist import Record
from .rolestudy import MIN_GAMES, is_lock_price, report, z_blind

STUDY = "79 fast and slow starters (season first-half profile)"
SPORTS = ("nfl", "ncaaf", "nba", "ncaab", "mlb")
BETS = ("first-half ML", "first-half spread", "dog ML", "lock-price fav ML")


def h1_margin(g: G) -> float | None:
    h, a = g.h1.get("home"), g.h1.get("away")
    return None if h is None or a is None else h - a


def share(games: list[G]) -> float | None:
    """How much of a final margin is already there at the half (tuning seasons only)."""
    pts = [(g.margin, m) for g in games if g.season <= TUNE_LAST and (m := h1_margin(g)) is not None]
    sq = sum(x * x for x, _ in pts)
    return sum(x * y for x, y in pts) / sq if len(pts) >= 100 and sq else None


def indexes(games: list[G], k: float, min_games: int) -> list[dict]:
    """Per game: each side's start index from its earlier games this season (None until min_games)."""
    out, season = [], None
    seen: dict[str, list[float]] = {}  # team -> [games, first-half margin, final margin]
    for g in games:
        if g.season != season:
            season = g.season
            seen.clear()
        row = {}
        for side, team in (("home", g.home), ("away", g.away)):
            n, h1, full = seen.get(team, (0, 0.0, 0.0))
            row[side] = (h1 - k * full) / n if n >= min_games else None
        out.append(row)
        m = h1_margin(g)
        if m is not None:
            for team, sign in ((g.home, 1), (g.away, -1)):
                rec = seen.setdefault(team, [0, 0.0, 0.0])
                rec[0] += 1
                rec[1] += sign * m
                rec[2] += sign * g.margin
    return out


def cutoffs(games: list[G], idx: list[dict]) -> tuple[float, float] | None:
    """Bottom and top quarter of the tuning seasons' indexes."""
    xs = sorted(v for g, r in zip(games, idx) if g.season <= TUNE_LAST for v in r.values() if v is not None)
    return (xs[len(xs) // 4], xs[3 * len(xs) // 4]) if len(xs) >= 80 else None


def spots(r: dict, side: str, cut: tuple[float, float]) -> list[str]:
    own, opp = r[side], r["away" if side == "home" else "home"]
    if own is None:
        return []
    out = []
    if own >= cut[1]:
        out.append("fast starter")
        if opp is not None and opp <= cut[0]:
            out.append("fast starter vs a slow one")
    elif own <= cut[0]:
        out.append("slow starter")
        if opp is not None and opp >= cut[1]:
            out.append("slow starter vs a fast one")
    return out


def bets(g: G, side: str) -> list[tuple[str, float, float]]:
    """(bet kind, real closing price, result) for this side."""
    out = []
    hr = half_result(g, side)
    if hr is not None:
        p = g.h1_ml.get(side)
        if p is not None and -170 <= p <= 220:
            out.append(("first-half ML", p, hr))
        p = g.h1_spread_odds.get(side)
        if g.h1_spread is not None and p is not None and -170 <= p <= 220:
            c = h1_margin(g) + g.h1_spread
            c = c if side == "home" else -c
            out.append(("first-half spread", p, 1.0 if c > 0 else 0.0 if c < 0 else 0.5))
    p = g.ml.get(side)
    if _dog(p, *SMALL_DOG):
        out.append(("dog ML", p, g.won(side)))
    elif is_lock_price(p):
        out.append(("lock-price fav ML", p, g.won(side)))
    return out


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 25, seed: int = 79) -> None:
    k = share(games)
    if k is None:
        return
    idx = indexes(games, k, MIN_GAMES[sport])
    cut = cutoffs(games, idx)
    if cut is None:
        return
    rng = random.Random(f"{seed}:{sport}")

    def put(book, key, g, price, res):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for g, r in zip(games, idx):
        for side in ("home", "away"):
            if r[side] is None:
                continue
            labels = spots(r, side, cut)
            for kind, price, res in bets(g, side):
                for i in range(n_random):
                    if rng.random() < 0.1:
                        put(control, (sport, kind, i), g, price, res)
                for label in labels:
                    put(recs, (sport, f"{kind}: {label}"), g, price, res)


def run(lines_dir: Path, sports=SPORTS, random_n: int = 25) -> dict:
    recs: dict = {}
    control: dict = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if any(folder.glob("*.csv.gz")):
            study(load(folder, sport), sport, recs, control, random_n)
    rows = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(r, k[1]),
             "z_blind": None if z_blind(r) is None else round(z_blind(r), 2),
             **{a: r[a].to_dict() for a in r}} for k, r in sorted(recs.items())]
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                      "strong": fakes.count("STRONG")}}


__all__ = ["run", "report", "study", "indexes", "cutoffs", "share", "spots", "bets"]
