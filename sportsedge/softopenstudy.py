"""Soft openers: does the first price disagree with the market's own earlier closes, and is that worth a bet? (2026-12-29)

Idea: the biggest known edge is timing, a good price before the line moves. The closing lines hold the
market's own rating of every team. When a new game OPENS far from what those ratings say, either the
opener is lazy (and the close comes back to the ratings) or it knows something we don't (a starter, an
injury). The Nov 17 study faded jumps at the CLOSE, when the news is long priced in; nobody has looked at
the gap at the OPEN, where the price is softest.

Market rating: log-odds per team, learned only from earlier closing no-vig moneylines (jumpstudy's K,
season shrink and home edge). Only games that started LAG days or more before this one count, so the
rating never uses a close that came after the opener went up.
NFL is left out on purpose. Its archive "openers" are preseason lines, so in-season ratings against them look into the
future: that version "made" +39% blind on dogs, and it is a leak, not an edge.
Gap = what the ratings say about a side minus what the opener says, in log-odds: + = the opener has the side too cheap.

Spots: opener cheap (top quarter of the tuning gaps), very cheap (top tenth), dear (bottom quarter).
Bets at the OPENING moneyline: +100..+220 dogs and -170..-120 favorites, judged on profit AND on closing line
value, which shows long before results whether the early price was a good one.
Real openers start in 2023: 2023 tunes (and sets the cutoffs), 2024 on is blind.
Luck control: random tenths of the same bets, per sport and bet kind, through the same bar.
Data: data/lines/espn/<sport>/<season>.csv.gz.
"""

from __future__ import annotations

import random
from datetime import timedelta
from pathlib import Path

from .jumpstudy import HFA_K, K, MIN_GAMES, SHRINK, _logit
from .linestudies import OPEN_TUNE_LAST, SMALL_DOG, G, _dog, _fair, load, verdict
from .nflhist import Record
from .odds import american_to_decimal
from .rolestudy import z_blind

STUDY = "86 soft openers"
SPORTS = ("ncaaf", "nba", "ncaab", "mlb", "nhl")
LAG = {"ncaaf": 8, "nba": 2, "ncaab": 2, "mlb": 2, "nhl": 2}  # days
CHEAP, VERY_CHEAP, DEAR = "opener cheap vs the market's ratings", "opener very cheap (top tenth)", "opener dear"


def gaps(games: list[G], sport: str) -> list[float | None]:
    """Each game -> how much better the market's ratings like the HOME side than its opener does (log-odds)."""
    k, need, lag = K[sport], MIN_GAMES[sport], timedelta(days=LAG[sport])
    rating: dict[str, float] = {}
    played: dict[str, int] = {}
    hfa, season, seen = 0.0, None, 0
    out: list[float | None] = []

    def learn(g: G) -> None:
        nonlocal hfa, season
        if g.season != season:
            season = g.season
            for t in rating:
                rating[t] *= SHRINK
            played.clear()
        fair = _fair(g.ml)
        if fair is not None:
            err = _logit(fair["home"]) - (rating.get(g.home, 0.0) - rating.get(g.away, 0.0) + (0.0 if g.neutral else hfa))
            rating[g.home] = rating.get(g.home, 0.0) + k * err
            rating[g.away] = rating.get(g.away, 0.0) - k * err
            if not g.neutral:
                hfa += HFA_K * err
        for t in (g.home, g.away):
            played[t] = played.get(t, 0) + 1

    for g in games:
        while seen < len(games) and games[seen].start <= g.start - lag:
            learn(games[seen])
            seen += 1
        fair = _fair(g.open_ml)
        ready = season == g.season and min(played.get(g.home, 0), played.get(g.away, 0)) >= need
        out.append(rating.get(g.home, 0.0) - rating.get(g.away, 0.0) + (0.0 if g.neutral else hfa) - _logit(fair["home"])
                   if fair is not None and ready else None)
    return out


def cutoffs(games: list[G], gs: list[float | None]) -> tuple[float, float, float] | None:
    """(bottom quarter, top quarter, top tenth) of the tuning seasons' gaps, both sides of every game."""
    xs = sorted(x for g, gap in zip(games, gs) if gap is not None and g.season <= OPEN_TUNE_LAST for x in (gap, -gap))
    if len(xs) < 80:
        return None
    n = len(xs)
    return xs[n // 4], xs[3 * n // 4], xs[9 * n // 10]


def spots(gap: float, cut: tuple[float, float, float]) -> list[str]:
    lo, hi, top = cut
    return ([CHEAP] if gap >= hi else []) + ([VERY_CHEAP] if gap >= top else []) + ([DEAR] if gap <= lo else [])


def study(games: list[G], sport: str, recs: dict, control: dict, clv: dict, n_random: int = 50, seed: int = 86) -> None:
    gs = gaps(games, sport)
    cut = cutoffs(games, gs)
    if cut is None:
        return
    rng = random.Random(f"{seed}:{sport}")
    for g, home_gap in zip(games, gs):
        close = _fair(g.ml)
        if home_gap is None or close is None:
            continue
        arm = "blind" if g.season > OPEN_TUNE_LAST else "in_sample"
        for side in ("home", "away"):
            p = g.open_ml[side]
            kind = "dog ML" if _dog(p, *SMALL_DOG) else "lock-price fav ML" if -170 <= p <= -120 else None
            if kind is None:
                continue
            res, value = g.won(side), close[side] * american_to_decimal(p) - 1
            keys = [(recs, (sport, f"{kind}: {s}")) for s in spots(home_gap if side == "home" else -home_gap, cut)]
            keys.append((recs, (sport, f"{kind}: every opener (baseline)")))
            keys += [(control, (sport, kind, k)) for k in range(n_random) if rng.random() < 0.1]
            for book, key in keys:
                book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(p, res)
                if book is recs:
                    clv.setdefault(key, {"in_sample": [], "blind": []})[arm].append(value)


def run(lines_dir: Path, sports=SPORTS, random_n: int = 50) -> dict:
    recs: dict = {}
    control: dict = {}
    clv: dict = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if any(folder.glob("*.csv.gz")):
            study(load(folder, sport), sport, recs, control, clv, random_n)
    rows = []
    for key, r in sorted(recs.items()):
        z = z_blind(r)
        rows.append({"study": STUDY, "sport": key[0], "variant": key[1], "verdict": verdict(r, key[1]),
                     "z_blind": None if z is None else round(z, 2),
                     **{a: {**r[a].to_dict(), "clv": round(sum(v) / len(v), 4) if (v := clv[key][a]) else None,
                            "beat_close": round(sum(x > 0 for x in v) / len(v), 3) if v else None} for a in r}})
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                      "strong": fakes.count("STRONG")}}


def report(res: dict) -> str:
    def cell(d: dict) -> str:
        if not d["bets"]:
            return f"{0:5}"
        return f"{d['bets']:5} {d['flat_roi']:+6.1%} (±{d['se'] or 0:.1%}) CLV {d['clv']:+.1%} beat {d['beat_close']:.0%}"

    lines = [f"{r['sport']:6}{r['variant']:58} tune {cell(r['in_sample']):44} blind {cell(r['blind']):44} "
             f"z {r['z_blind']} {r['verdict']}" for r in res["rows"]]
    c = res["control"]
    return "\n".join(lines + [f"luck control: {c['proven']}/{c['spots']} random spots pass the same bar ({c['strong']} strong)"])


if __name__ == "__main__":
    print(report(run(Path("data/lines/espn"))))
