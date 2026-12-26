"""Run lines and puck lines priced against the moneyline, tested blind (study of 2026-12-26).

Idea: does the -1.5 / +1.5 price say the same thing as the moneyline and the total? The "spread says
more than the moneyline" study (Oct 11) left MLB and NHL out because their line is always 1.5, and the
later spot studies only bet the 1.5 inside a spot (series, streaks, starters). Nobody asked whether the
1.5 price itself is off. Reasons it could be: a home favorite doesn't bat in the 9th when it leads (fewer
wins by 2+), low totals mean more one-run games, and an empty net turns one-goal hockey leads into two.

Bets at the real closing price, only at prices the site may post (MAX_FAV to +220), 1.5 lines only:
  every favorite -1.5 / underdog +1.5, home and road;
  the same two in the lowest and highest third of totals (cuts from the tuning seasons);
  the moneyline favorite getting +1.5, and the moneyline underdog laying -1.5;
  model gap: P(win by 2+) fit on the tuning seasons from the no-vig moneyline, the total and home/road,
  bet when it beats the no-vig 1.5 price by 2+ or 4+ points.
Closing lines 2018+: seasons through TUNE_LAST tune, later ones are blind.
Luck control: random tenths of the same bets, per sport and side, through the same bar.
Data: data/lines/espn/{mlb,nhl}/<season>.csv.gz.
"""

from __future__ import annotations

import math
import random
from pathlib import Path

import numpy as np

from .linestudies import TUNE_LAST, G, _other, load, verdict
from .nflhist import Record
from .odds import no_vig
from .rolestudy import report, z_blind  # noqa: F401  (report: same table layout)

STUDY = "83 run line and puck line vs the moneyline"
SPORTS = ("mlb", "nhl")
MAX_FAV = -200  # the owner's cap since Dec 23
MAX_DOG = 220
GAPS = (0.02, 0.04)
OVERROUND = (1.0, 1.12)  # both sides' break-evens added up; outside this the saved pair is not one market


def _implied(p: float) -> float:
    return -p / (100 - p) if p < 0 else 100 / (p + 100)


def usable(g: G) -> str | None:
    """The side laying -1.5, or None when the game has no clean 1.5 line next to a clean moneyline."""
    if g.spread is None or abs(g.spread) != 1.5 or not g.total:
        return None
    if None in g.ml.values() or None in g.spread_odds.values():
        return None
    for pair in (g.ml, g.spread_odds):
        if not OVERROUND[0] <= sum(_implied(p) for p in pair.values()) <= OVERROUND[1]:
            return None
    lay = "home" if g.spread < 0 else "away"
    # Winning by 2+ is harder than winning: a -1.5 no longer than the moneyline is a bad row.
    if no_vig(g.spread_odds)[lay] >= no_vig(g.ml)[lay]:
        return None
    return lay


def covered(g: G, lay: str) -> bool:
    return (g.margin if lay == "home" else -g.margin) >= 2


def features(g: G, lay: str) -> list[float]:
    p = no_vig(g.ml)[lay]
    return [1.0, math.log(p / (1 - p)), g.total, 1.0 if lay == "home" else 0.0]


def fit(rows: list[tuple[G, str]], steps: int = 30) -> np.ndarray:
    """Plain logistic regression (Newton steps, a touch of ridge) for P(the -1.5 side wins by 2+)."""
    x = np.array([features(g, lay) for g, lay in rows])
    y = np.array([float(covered(g, lay)) for g, lay in rows])
    w = np.zeros(x.shape[1])
    for _ in range(steps):
        p = 1 / (1 + np.exp(-x @ w))
        grad = x.T @ (y - p) - 1e-3 * w
        hess = (x * (p * (1 - p))[:, None]).T @ x + 1e-3 * np.eye(len(w))
        w = w + np.linalg.solve(hess, grad)
    return w


def predict(w: np.ndarray, g: G, lay: str) -> float:
    return float(1 / (1 + math.exp(-float(np.dot(features(g, lay), w)))))


def spots(g: G, lay: str, p_cover: float, cuts: tuple[float, float]) -> list[tuple[str, str]]:
    """(label, side to bet) for every spot this game fits."""
    get = _other(lay)
    fair = no_vig(g.spread_odds)
    ml = no_vig(g.ml)
    low, high = cuts
    out = []
    for name, side, p in (("lay -1.5", lay, p_cover), ("take +1.5", get, 1 - p_cover)):
        out.append((f"{name}: {'home' if side == 'home' else 'road'} side", side))
        if g.total <= low:
            out.append((f"{name}: lowest third of totals", side))
        if g.total >= high:
            out.append((f"{name}: highest third of totals", side))
        for need in GAPS:
            if p - fair[side] >= need:
                out.append((f"{name}: moneyline says {need:.0%}+ more", side))
    if ml[get] > 0.5:
        out += [("take +1.5: the moneyline favorite", get), ("lay -1.5: the moneyline underdog", lay)]
    return out


def study(games: list[G], sport: str, recs: dict, control: dict, n_random: int = 200, seed: int = 83,
          seasons: dict | None = None) -> dict:
    rng = random.Random(f"{seed}:{sport}")
    rows = [(g, lay) for g in games if (lay := usable(g))]
    tune = [r for r in rows if r[0].season <= TUNE_LAST]
    if len(tune) < 100:
        return {"games": len(rows)}
    w = fit(tune)
    totals = sorted(g.total for g, _ in tune)
    cuts = (totals[len(totals) // 3], totals[2 * len(totals) // 3])
    loss = {"tune": [0.0, 0.0, 0], "blind": [0.0, 0.0, 0]}
    for g, lay in rows:
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        p, y = predict(w, g, lay), covered(g, lay)
        book = loss["blind" if arm == "blind" else "tune"]
        for i, q in enumerate((p, no_vig(g.spread_odds)[lay])):
            book[i] -= math.log(q if y else 1 - q)
        book[2] += 1
        res = {lay: float(y), _other(lay): float(not y)}
        for side, price in g.spread_odds.items():
            if not MAX_FAV <= price <= MAX_DOG:
                continue
            for k in range(n_random):
                if rng.random() < 0.1:
                    _put(control, (sport, side == lay, k), arm, price, res[side])
        for label, side in spots(g, lay, p, cuts):
            price = g.spread_odds[side]
            if MAX_FAV <= price <= MAX_DOG:
                _put(recs, (sport, label), arm, price, res[side])
                if seasons is not None:
                    seasons.setdefault((sport, label), {}).setdefault(g.season, Record()).add(price, res[side])
    return {"games": len(rows), "weights": [round(float(v), 4) for v in w], "total_cuts": cuts,
            "log_loss": {a: {"ours": round(v[0] / v[2], 4), "price": round(v[1] / v[2], 4), "games": v[2]}
                         for a, v in loss.items() if v[2]}}


def _put(book: dict, key, arm: str, price: float, res: float) -> None:
    book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)


def run(lines_dir: Path, sports=SPORTS, random_n: int = 200) -> dict:
    recs: dict = {}
    control: dict = {}
    seasons: dict = {}
    models = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if any(folder.glob("*.csv.gz")):
            models[sport] = study(load(folder, sport), sport, recs, control, random_n, seasons=seasons)
    rows = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(r, k[1]),
             "z_blind": None if z_blind(r) is None else round(z_blind(r), 2),
             **{a: r[a].to_dict() for a in r},
             "by_season": {str(s): [x.bets, round(x.flat_roi, 3)] for s, x in sorted(seasons[k].items())
                           if x.flat_roi is not None}}
            for k, r in sorted(recs.items())]
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "models": models,
            "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                        "strong": fakes.count("STRONG")}}
