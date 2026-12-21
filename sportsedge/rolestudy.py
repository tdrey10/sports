"""Unfamiliar role, tested blind (study of 2026-12-21).

Idea: does the market misprice a team playing a role it rarely plays? A team that has closed the
favorite in most of its games this season and is suddenly a dog (a good team in a tough spot) may
win more often than the dog price says, and its opponent may be overpriced. A team that has
closed the dog in most of its games and is suddenly a lock-price favorite (-170 to -120) may be
overpriced, so its dog opponent may be the value. Never tested before: earlier studies used the
gap between season records, a team's results against its prices, last-game price whiplash and a
market rating learned from closing lines, never the share of games a team spent as the favorite.

Role = share of the team's EARLIER lined games this season in which it closed the favorite
(lower moneyline than its opponent), once it has MIN_GAMES of them. Cuts fixed up front, never
tuned: usual favorite = 75%+, usual dog = 25% or less, never a dog yet = 100%.
Spots (moneyline, closing price; dogs +100 to +220, favorites -170 to -120):
  1 usual favorite as a dog: back the dog
  2 never a dog this season, now a dog: back the dog
  3 usual favorite as a dog: back the favorite against it
  4 usual dog as a lock favorite: back it
  5 usual dog as a lock favorite: back the dog against it
  6 role swap (usual favorite dog vs usual dog favorite): back the dog
Closing lines 2018+: seasons through TUNE_LAST tune, later ones are blind.
Luck control: random tenths of all +100..+220 dogs and -170..-120 favorites through the same bar.
Data: data/lines/espn/<sport>/<season>.csv.gz.
"""

from __future__ import annotations

import math
import random
from pathlib import Path

from .linestudies import SMALL_DOG, SPORTS, TUNE_LAST, G, _dog, load, verdict
from .nflhist import Record

STUDY = "78 unfamiliar role (usual favorites as dogs, usual dogs as favorites)"
MIN_GAMES = {"nfl": 4, "ncaaf": 4, "nba": 10, "nhl": 10, "ncaab": 8, "mlb": 20}
USUAL_FAV = 0.75
USUAL_DOG = 0.25


def is_lock_price(price) -> bool:
    return price is not None and -170 <= price <= -120


def roles(games: list[G], min_games: int) -> list[dict]:
    """Per game: each side's share of its earlier lined games this season as the closing favorite
    (None until it has min_games of them). Only earlier games count; resets each season."""
    out = []
    season = None
    seen: dict[str, list[int]] = {}
    for g in games:
        if g.season != season:
            season = g.season
            seen.clear()
        row = {}
        for side, team in (("home", g.home), ("away", g.away)):
            n, fav = seen.get(team, [0, 0])
            row[side] = fav / n if n >= min_games else None
        out.append(row)
        h, a = g.ml.get("home"), g.ml.get("away")
        if h is not None and a is not None and h != a:
            for side, team in (("home", g.home), ("away", g.away)):
                rec = seen.setdefault(team, [0, 0])
                rec[0] += 1
                rec[1] += (h < a) if side == "home" else (a < h)
    return out


def spots(g: G, r: dict) -> list[tuple[str, str]]:
    """(label, side to bet) for every spot this game fits."""
    out = []
    for s, o in (("home", "away"), ("away", "home")):
        rs, ro = r[s], r[o]
        ps, po = g.ml.get(s), g.ml.get(o)
        dog = _dog(ps, *SMALL_DOG)
        if dog and rs is not None and rs >= USUAL_FAV:
            out.append(("usual favorite as a dog: back the dog", s))
            if rs >= 1.0:
                out.append(("never a dog this season, now a dog: back the dog", s))
            if ro is not None and ro <= USUAL_DOG and is_lock_price(po):
                out.append(("role swap (usual favorite dog vs usual dog favorite): back the dog", s))
        if is_lock_price(ps) and ro is not None and ro >= USUAL_FAV and _dog(po, *SMALL_DOG):
            out.append(("usual favorite as a dog: back the favorite against it", s))
        if is_lock_price(ps) and rs is not None and rs <= USUAL_DOG:
            out.append(("usual dog as a lock favorite: back it", s))
        if dog and ro is not None and ro <= USUAL_DOG and is_lock_price(po):
            out.append(("usual dog as a lock favorite: back the dog against it", s))
    return out


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 100, seed: int = 78) -> None:
    rng = random.Random(f"{seed}:{sport}")
    rs = roles(games, MIN_GAMES.get(sport, 8))

    def put(book, key, g, price, res):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for g, r in zip(games, rs):
        for side in ("home", "away"):
            p = g.ml.get(side)
            if not (_dog(p, *SMALL_DOG) or is_lock_price(p)):
                continue
            for k in range(n_random):
                if rng.random() < 0.1:
                    put(control, f"{sport} random {k}", g, p, g.won(side))
        for label, side in spots(g, r):
            put(recs, (sport, label), g, g.ml[side], g.won(side))


def z_blind(rec: dict) -> float | None:
    b = rec["blind"]
    return None if not b.se or b.flat_roi is None else b.flat_roi / b.se


def run(lines_dir: Path, sports=SPORTS, random_n: int = 100) -> dict:
    recs: dict = {}
    control: dict = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if not any(folder.glob("*.csv.gz")):
            continue
        study(load(folder, sport), sport, recs, control, random_n)
    rows = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(r, k[1]),
             "z_blind": None if z_blind(r) is None else round(z_blind(r), 2),
             **{a: r[a].to_dict() for a in r}} for k, r in sorted(recs.items())]
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                      "strong": fakes.count("STRONG")}}


def report(res: dict) -> str:
    lines = [res["rows"][0]["study"] if res["rows"] else STUDY]
    for r in res["rows"]:
        t, b = r["in_sample"], r["blind"]
        lines.append(f"{r['sport']:6} {r['variant'][:62]:62} tune {t['bets']:4} {_pct(t):>7}  "
                     f"blind {b['bets']:4} {_pct(b):>7} z {r['z_blind']}  {r['verdict']}")
    c = res["control"]
    lines.append(f"luck control: {c['proven']} of {c['spots']} random spots passed ({c['strong']} strong)")
    return "\n".join(lines)


def _pct(d: dict) -> str:
    roi = d.get("flat_roi", d.get("roi"))
    return "-" if roi is None or (isinstance(roi, float) and math.isnan(roi)) else f"{roi * 100:+.1f}%"
