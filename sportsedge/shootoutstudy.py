"""Totals after a shootout or a dud, tested blind (study of 2026-12-20).

Idea: does the market overreact to a team's LAST game against its total? If a team's last game
blew way past its posted total (a shootout), the next total may get pushed up too far (bet the
under), or the team really is in a high-scoring stretch that the total lags (bet the over).
Same for a dud that came in way under. Never tested before: earlier totals studies used season
over RATES, the last meeting between the same two teams, rest, game script and season scoring,
never how far a team's own last game missed its number.

Miss = (points in the team's previous game this season) - (that game's closing total). Cuts
fixed up front, per sport, from tuning seasons only: way over = top 20% of misses, way under =
bottom 20%. Spots (each bet both ways, over and under, at the closing total's price):
both teams off a shootout, both off a dud, one team off a shootout (other not off a dud), one
off a dud (other not off a shootout), and the two misses summed in the top / bottom 20%.
Closing totals 2018+: seasons through TUNE_LAST tune, later ones are blind.
Luck control: random tenths of all totals (over or under) through the same bar.
Data: data/lines/espn/<sport>/<season>.csv.gz.
"""

from __future__ import annotations

import random
from pathlib import Path

from .linestudies import SPORTS, TUNE_LAST, G, load, verdict
from .nflhist import Record
from .reststudy import result

STUDY = "77 totals after a shootout or a dud"
CUT = 0.2


def misses(games: list[G]) -> list[dict]:
    """Per game: each team's previous-game miss vs its closing total this season (None if the team
    has no earlier lined game this season). Only earlier games count."""
    out = []
    season = None
    last: dict[str, float] = {}
    for g in games:
        if g.season != season:
            season = g.season
            last.clear()
        out.append({"home": last.get(g.home), "away": last.get(g.away)})
        if result(g) is not None:
            m = g.hs + g.as_ - g.total
            last[g.home] = m
            last[g.away] = m
    return out


def _q(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, max(0, int(q * len(xs))))]


def cuts(games: list[G], ms: list[dict]) -> dict | None:
    """Tuning-season cut points: single-team miss and summed miss, top and bottom CUT."""
    one, two = [], []
    for g, m in zip(games, ms):
        if g.season > TUNE_LAST:
            continue
        for s in ("home", "away"):
            if m[s] is not None:
                one.append(m[s])
        if m["home"] is not None and m["away"] is not None:
            two.append(m["home"] + m["away"])
    if len(one) < 50 or len(two) < 50:
        return None
    return {"hi": _q(one, 1 - CUT), "lo": _q(one, CUT), "sum_hi": _q(two, 1 - CUT), "sum_lo": _q(two, CUT)}


def spots(m: dict, c: dict) -> list[tuple[str, str]]:
    a, b = m["home"], m["away"]
    if a is None or b is None:
        return []
    hi = [x >= c["hi"] for x in (a, b)]
    lo = [x <= c["lo"] for x in (a, b)]
    labels = []
    if all(hi):
        labels.append("both off a shootout")
    if all(lo):
        labels.append("both off a dud")
    if sum(hi) == 1 and not any(lo):
        labels.append("one off a shootout")
    if sum(lo) == 1 and not any(hi):
        labels.append("one off a dud")
    if a + b >= c["sum_hi"]:
        labels.append("last-game misses summed top 20%")
    if a + b <= c["sum_lo"]:
        labels.append("last-game misses summed bottom 20%")
    return [(f"{side}: {lab}", side) for lab in labels for side in ("over", "under")]


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 100, seed: int = 77) -> None:
    rng = random.Random(f"{seed}:{sport}")
    ms = misses(games)
    c = cuts(games, ms)
    if c is None:
        return

    def put(book, key, g, price, res):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for g, m in zip(games, ms):
        res = result(g)
        picks = [rng.random() < 0.1 for _ in range(n_random)]
        if res is None:
            continue
        under, over = res
        for k, hit in enumerate(picks):
            if hit:
                side = "under" if rng.random() < 0.5 else "over"
                put(control, f"{sport} random {k}", g, g.total_odds[side], under if side == "under" else over)
        for label, side in spots(m, c):
            put(recs, (sport, label), g, g.total_odds[side], under if side == "under" else over)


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
