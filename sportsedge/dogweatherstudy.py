"""Dog weather: does bad weather hand underdogs wins the price doesn't show? (study of 2026-12-30)

Idea: wind, rain and cold cut scoring, and fewer points mean the better team's edge has less room to add up.
If the books move the total for weather but not the side, outdoor dogs in rough weather win more often than
their price says (and hot, high-scoring days belong to favorites). The Oct 11 study only bet weather on
totals, and the Nov 16 climate study only looked at dome and warm-weather visitors; nobody had bet the plain
weather on the side.

Spots, outdoor games only, cuts fixed up front (the Oct 11 weather cuts, never re-tuned): wind 15+ mph,
rain 1+ mm, 40F or colder, 85F or hotter, and rough = two or more of wind, rain and cold.
Bets at the closing price: +100..+220 dog ML, -170..-120 favorite ML, and in football both spread sides.
Seasons through 2021 tune, 2022 on are blind. Luck control: random tenths of the same outdoor bets.
The archive's weather is what was measured, not the forecast, so a pass here would still need a check on
forecasts before any money. Data: data/lines/espn/<sport>/<season>.csv.gz.
"""

from __future__ import annotations

import random
from pathlib import Path

from .linestudies import SMALL_DOG, TUNE_LAST, G, _dog, load, verdict
from .nflhist import Record
from .rolestudy import is_lock_price, z_blind

STUDY = "87 dog weather"
SPORTS = ("nfl", "ncaaf", "mlb")
FOOTBALL = ("nfl", "ncaaf")
WIND, RAIN, COLD, HOT = 15, 1.0, 40, 85
BASELINE = "any outdoor game (baseline)"


def spots(g: G) -> list[str]:
    """The weather spots this game fits; none under a roof or with no reading."""
    if g.indoor or (g.wind is None and g.rain is None and g.temp is None):
        return []
    rough = {f"wind {WIND}+ mph": g.wind is not None and g.wind >= WIND,
             f"rain {RAIN:g}+ mm": g.rain is not None and g.rain >= RAIN,
             f"{COLD}F or colder": g.temp is not None and g.temp <= COLD}
    out = [BASELINE] + [name for name, hit in rough.items() if hit]
    if sum(rough.values()) >= 2:
        out.append("rough: two of wind, rain, cold")
    if g.temp is not None and g.temp >= HOT:
        out.append(f"{HOT}F or hotter")
    return out


def bets(g: G) -> list[tuple[str, float, float]]:
    """(bet kind, price, result) for every side of this game we would bet."""
    out = []
    for side in ("home", "away"):
        p = g.ml.get(side)
        if _dog(p, *SMALL_DOG):
            out.append(("dog ML", p, g.won(side)))
        elif is_lock_price(p):
            out.append(("lock-price fav ML", p, g.won(side)))
        price = g.spread_odds.get(side)
        if g.sport in FOOTBALL and g.spread and price is not None:
            line = g.spread if side == "home" else -g.spread
            m = (g.margin if side == "home" else -g.margin) + line
            out.append(("spread dog" if line > 0 else "spread favorite", price, 1.0 if m > 0 else 0.0 if m < 0 else 0.5))
    return out


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 50, seed: int = 87) -> None:
    rng = random.Random(f"{seed}:{sport}")
    for g in games:
        hit = spots(g)
        if not hit:
            continue
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        for kind, price, res in bets(g):
            keys = [(recs, (sport, f"{kind}: {s}")) for s in hit]
            keys += [(control, (sport, kind, k)) for k in range(n_random) if rng.random() < 0.1]
            for book, key in keys:
                book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)


def run(lines_dir: Path, sports=SPORTS, random_n: int = 50) -> dict:
    recs: dict = {}
    control: dict = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if any(folder.glob("*.csv.gz")):
            study(load(folder, sport), sport, recs, control, random_n)
    rows = []
    for key, r in sorted(recs.items()):
        z = z_blind(r)
        rows.append({"study": STUDY, "sport": key[0], "variant": key[1], "verdict": verdict(r, key[1]),
                     "z_blind": None if z is None else round(z, 2), **{a: r[a].to_dict() for a in r}})
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                      "strong": fakes.count("STRONG")}}


def report(res: dict) -> str:
    def cell(d: dict) -> str:
        return f"{d['bets']:5} {d['flat_roi'] or 0:+6.1%} (±{d['se'] or 0:.1%})"

    lines = [f"{r['sport']:6}{r['variant']:52} tune {cell(r['in_sample'])}  blind {cell(r['blind'])}  "
             f"z {r['z_blind']} {r['verdict']}" for r in res["rows"]]
    c = res["control"]
    return "\n".join(lines + [f"luck control: {c['proven']}/{c['spots']} random spots pass the same bar ({c['strong']} strong)"])


if __name__ == "__main__":
    print(report(run(Path("data/lines/espn"))))
