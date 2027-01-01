"""Implied team points: does the line ask a team to score more (or less) than it does? (study of 2027-01-01)

The spread and the total together say how many points the market expects from EACH team:
implied = (total - the side's spread) / 2. The totals studies looked at the whole game (pace, last game,
projections); nobody had looked at one team's own number. Two ideas, fixed up front:
1. Level: the market expects a very high / very low score from the side (top / bottom fifth for its sport).
   A dog that should barely score may be buried, or its line may be stretched.
2. Ask: implied minus the side's own scoring average so far this season (earlier games only, MIN_GAMES each):
   asked for far more (top fifth) or far less (bottom fifth) than it usually scores.
Bets on that side at the real closing price: +100..+220 dog ML, -170..-120 favorite ML, spread; and the game's
over and under (once per game, when either side is in the spot).
The fifths are cut on seasons through TUNE_LAST only; those seasons tune, later ones are blind.
Luck control: random fifths of the same bets, per sport and bet kind, through the same bar.
Data: data/lines/espn/<sport>/<season>.csv.gz, the four sports with a real spread.
"""

from __future__ import annotations

import random
from pathlib import Path

from .leaguestudy import side_bets, total_bets
from .linestudies import PROVEN_BETS, SPREAD_SPORTS, TUNE_LAST, G, load, verdict
from .nflhist import Record
from .rolestudy import z_blind

STUDY = "89 implied team points"
MIN_GAMES = {"nfl": 4, "ncaaf": 4, "nba": 10, "ncaab": 8}
SHARE = 0.2
LABELS = {("level", 1): "expected to score a lot", ("level", -1): "expected to barely score",
          ("ask", 1): "asked for far more than it averages", ("ask", -1): "asked for far less than it averages"}


def implied(g: G, side: str) -> float | None:
    """Points the closing spread and total expect from this side (g.spread is the home line, minus = favored)."""
    if g.spread is None or not g.total:
        return None
    return (g.total - (g.spread if side == "home" else -g.spread)) / 2


def features(games: list[G]) -> list[dict]:
    """Per game: side -> {"level", "ask"} (None when unknown). Averages use earlier games this season only."""
    out, season = [], None
    seen: dict[str, list] = {}  # team -> [points, games]
    for g in games:
        if g.season != season:
            season = g.season
            seen.clear()
        row = {}
        for side, team in (("home", g.home), ("away", g.away)):
            pts, n = seen.get(team, (0.0, 0))
            x = implied(g, side)
            row[side] = {"level": x, "ask": None if x is None or n < MIN_GAMES[g.sport] else x - pts / n}
        out.append(row)
        for team, pts in ((g.home, g.hs), (g.away, g.as_)):
            t = seen.setdefault(team, [0.0, 0])
            t[0] += pts
            t[1] += 1
    return out


def cutoffs(games: list[G], feats: list[dict]) -> dict[str, tuple[float, float]]:
    """feature -> (bottom fifth, top fifth), from the tuning seasons only."""
    out = {}
    for f in ("level", "ask"):
        xs = sorted(r[s][f] for g, r in zip(games, feats) if g.season <= TUNE_LAST for s in r if r[s][f] is not None)
        if len(xs) >= 10:
            out[f] = (xs[int(len(xs) * SHARE)], xs[-int(len(xs) * SHARE) - 1])
    return out


def tags(row: dict, cuts: dict) -> set[str]:
    out = set()
    for f, (lo, hi) in cuts.items():
        x = row[f]
        if x is not None and x <= lo:
            out.add(LABELS[(f, -1)])
        elif x is not None and x >= hi:
            out.add(LABELS[(f, 1)])
    return out


def _put(book: dict, key, arm: str, price: float, res: float) -> None:
    book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 40, seed: int = 89) -> None:
    feats = features(games)
    cuts = cutoffs(games, feats)
    rng = random.Random(f"{seed}:{sport}")
    for g, row in zip(games, feats):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        by = {s: tags(row[s], cuts) for s in ("home", "away")}
        todo = [(b, by[s]) for s in by for b in side_bets(g, s)]
        todo += [(b, by["home"] | by["away"]) for b in total_bets(g)]
        for (kind, price, res), labels in todo:
            for label in labels:
                _put(recs, (sport, f"{kind}: {label}"), arm, price, res)
            for k in range(n_random):
                if rng.random() < SHARE:
                    _put(control, (sport, kind, k), arm, price, res)


def run(lines_dir: Path, sports=SPREAD_SPORTS, random_n: int = 40) -> dict:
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
    fakes = [verdict(r) for r in control.values() if r["blind"].bets >= PROVEN_BETS]
    return {"rows": rows, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                      "strong": fakes.count("STRONG")}}


def report(res: dict) -> str:
    def cell(d: dict) -> str:
        return f"{d['bets']:5} {d['flat_roi'] or 0:+6.1%} (±{d['se'] or 0:.1%})"

    lines = [f"{r['sport']:6}{r['variant']:54} tune {cell(r['in_sample'])}  blind {cell(r['blind'])}  "
             f"z {r['z_blind']} {r['verdict']}" for r in res["rows"]]
    c, big = res["control"], sum(r["blind"]["bets"] >= PROVEN_BETS for r in res["rows"])
    luck = big * c["proven"] / c["spots"] if c["spots"] else 0
    return "\n".join(lines + [f"{sum(bool(r['verdict']) for r in res['rows'])} of {len(res['rows'])} passed ({big} had "
                              f"{PROVEN_BETS}+ blind bets). Random spots: {c['proven']}/{c['spots']} pass ({c['strong']} "
                              f"strong), so luck alone gives ~{luck:.1f}"])


if __name__ == "__main__":
    print(report(run(Path("data/lines/espn"))))
