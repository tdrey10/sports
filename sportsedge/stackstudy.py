"""Stacked signals: do all the weak spots TOGETHER beat the close? (study of 2027-01-02)

Every earlier study bet one spot at a time (rest, form, luck, streaks, schedule...) and nearly all died. A
signal worth half a point can't beat a 4% vig alone, but twenty of them pointing the same way might. So: one
model per sport and market that starts from the closing line's own no-vig chance and may only nudge it, by a
ridge logistic fit on every signal at once. All signals use earlier games only. Nothing picked by hand.
- Winner and spread (home side): gaps between the teams in season margin, last-5 form, last result, profit
  against the market, covers, rest, schedule density, streak, time zone, venue split, backup starter; plus the
  price level itself and how far the moneyline and the spread disagree.
- Total (over): both teams' misses against their totals, projection minus line, rest, schedule, weather, level.
Fixed up front: the signals, the penalty grid and the edges bet (0%+, 2%+, 4%+ by the model at the real closing
price): +100..+220 dog ML, -170..-120 favorite ML, spread, over and under.
Tuning bets are out of fold (each season through TUNE_LAST is called by a model that never saw it), the penalty
is the one with the best out-of-fold log loss, and the blind seasons are called by the tuning-season model.
Luck control: the same machine fed shuffled signals (each game gets another game's row from its season).
``altitude=False`` leaves out every game at altitude: the road-team-at-altitude over is already a proven spot, so a
pass that vanishes without those games found nothing new.
Data: data/lines/espn/<sport>/<season>.csv.gz.
"""

from __future__ import annotations

import math
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from .leaguestudy import side_bets, total_bets
from .linestudies import (ALTITUDE_M, BLOWOUT, PROVEN_BETS, SPORTS, SPREAD_SPORTS, TUNE_LAST, G, annotate, load,
                          margin_sd, verdict)
from .nflhist import Record
from .odds import no_vig
from .rolestudy import z_blind

STUDY = "90 stacked signals"
MIN_GAMES = {"nfl": 4, "ncaaf": 4, "nba": 10, "ncaab": 8, "mlb": 15, "nhl": 10}
PENALTIES = (30.0, 100.0, 300.0, 1000.0, 3000.0, 10000.0, 100000.0)
EDGES = (0.0, 0.02, 0.04)
MARKETS = ("winner", "spread", "total")
CLIP = 4.0  # a signal never counts for more than 4 standard deviations


def high(g: G) -> bool:
    return g.elev is not None and g.elev >= ALTITUDE_M


def _logit(p: float) -> float:
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def _mean(xs: list[float], last: int = 0) -> float:
    xs = xs[-last:] if last else xs
    return sum(xs) / len(xs) if xs else 0.0


def rows(games: list[G], sport: str) -> list[dict | None]:
    """Per game: {"winner"|"spread"|"total": signals}, from earlier games this season. None when a team is too new."""
    annotate(games)
    sd = margin_sd(games)
    cap = 2 * BLOWOUT[sport]
    season, seen, out = None, {}, []
    for g in games:
        if g.season != season:
            season, seen = g.season, defaultdict(lambda: defaultdict(list))
        h, a = seen[g.home], seen[g.away]
        fair = no_vig(g.ml) if g.ml["home"] and g.ml["away"] else None
        if min(len(h["m"]), len(a["m"])) < MIN_GAMES[sport]:
            out.append(None)
        else:
            out.append(_signals(g, h, a, fair, sd, sport))
        # Only now does this game's own result join each team's history.
        for side, t in (("home", h), ("away", a)):
            sign = 1 if side == "home" else -1
            m = max(-cap, min(cap, sign * g.margin))
            t["m"].append(m)
            t[f"m_{side}"].append(m)
            t["pf"].append(g.hs if sign > 0 else g.as_)
            t["pa"].append(g.as_ if sign > 0 else g.hs)
            if fair:
                t["beat"].append(g.won(side) - fair[side])
            if g.spread is not None:
                t["cover"].append(max(-cap, min(cap, sign * (g.margin + g.spread))))
            if g.total is not None:
                t["ou"].append(g.hs + g.as_ - g.total)
    return out


def _signals(g: G, h: dict, a: dict, fair: dict | None, sd: float, sport: str) -> dict:
    ch, ca = g.ctx["home"], g.ctx["away"]
    rest = {s: min(g.rest[s] if g.rest[s] is not None else 3.0, 14.0) for s in ("home", "away")}
    zone = {s: abs(g.tzo - c["zone"]) if g.tzo is not None and c["zone"] is not None else 0.0
            for s, c in (("home", ch), ("away", ca))}
    gap = [
        _mean(h["m"]) - _mean(a["m"]),
        (_mean(h["m"], 5) - _mean(h["m"])) - (_mean(a["m"], 5) - _mean(a["m"])),
        h["m"][-1] - a["m"][-1],
        _mean(h["beat"]) - _mean(a["beat"]),
        _mean(h["beat"], 5) - _mean(a["beat"], 5),
        _mean(h["cover"]) - _mean(a["cover"]),
        _mean(h["cover"], 3) - _mean(a["cover"], 3),
        rest["home"] - rest["away"],
        float(ch["in4"] - ca["in4"]),
        float(max(-6, min(6, ch["streak"])) - max(-6, min(6, ca["streak"]))),
        float(ch["last_upset"]) - float(ca["last_upset"]),
        zone["home"] - zone["away"],
        (_mean(h["m_home"]) - _mean(h["m"])) - (_mean(a["m_away"]) - _mean(a["m"])),
        float(ch["backup"]) - float(ca["backup"]),
        float(g.neutral),
    ]
    level = _logit(fair["home"]) if fair else 0.0
    apart = 0.0
    if fair and g.spread is not None and sport in SPREAD_SPORTS:
        apart = _logit(0.5 * (1 + math.erf(-g.spread / sd / math.sqrt(2)))) - level
    out = {"winner": gap + [level, apart], "spread": gap + [level, apart]}
    if g.total is not None:
        proj = (_mean(h["pf"]) + _mean(a["pa"]) + _mean(a["pf"]) + _mean(h["pa"])) / 2
        out["total"] = [
            _mean(h["ou"]) + _mean(a["ou"]),
            _mean(h["ou"], 3) + _mean(a["ou"], 3),
            (h["ou"] or [0.0])[-1] + (a["ou"] or [0.0])[-1],
            proj - g.total,
            g.total,
            rest["home"] + rest["away"],
            float(ch["in4"] + ca["in4"]),
            zone["away"],
            abs(level),
            0.0 if g.indoor or g.wind is None else g.wind,
            0.0 if g.indoor or g.rain is None else min(g.rain, 10.0),
            0.0 if g.indoor or g.temp is None else g.temp - 60.0,
            float(high(g)),
            float(ch["backup"]) + float(ca["backup"]),
        ]
    return out


def _sigmoid(z):
    return 1 / (1 + np.exp(-np.clip(z, -30, 30)))


def fit(x: np.ndarray, y: np.ndarray, base: np.ndarray, penalty: float) -> np.ndarray:
    """Ridge logistic on top of the market's own log-odds (``base``): all zeros = trust the market."""
    w = np.zeros(x.shape[1])
    for _ in range(12):
        p = _sigmoid(base + x @ w)
        step = np.linalg.solve((x * (p * (1 - p))[:, None]).T @ x + penalty * np.eye(len(w)), x.T @ (y - p) - penalty * w)
        w += step
        if np.abs(step).max() < 1e-7:
            break
    return w


def log_loss(p: np.ndarray, y: np.ndarray) -> float:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def _scale(x: np.ndarray, like: np.ndarray) -> np.ndarray:
    sd = like.std(axis=0)
    return np.clip((x - like.mean(axis=0)) / np.where(sd > 1e-9, sd, 1.0), -CLIP, CLIP)


def read(x: np.ndarray, y: np.ndarray, base: np.ndarray, season: np.ndarray, penalty: float | None = None):
    """(model chance per game, penalty used): out of fold in the tuning seasons, blind after them."""
    live = y != 0.5  # a push teaches nothing
    tune = season <= TUNE_LAST
    folds = sorted(set(season[tune]))

    def call(train, who, pen):
        t = train & live
        w = fit(_scale(x[t], x[t]), y[t], base[t], pen)
        return _sigmoid(base[who] + _scale(x[who], x[t]) @ w)

    best = None
    for pen in PENALTIES if penalty is None else (penalty,):
        p = np.zeros(len(y))
        for s in folds:
            p[season == s] = call(tune & (season != s), season == s, pen)
        loss = log_loss(p[tune & live], y[tune & live])
        if best is None or loss < best[0]:
            best = (loss, pen, p)
    _, pen, p = best
    if (~tune).any():
        p[~tune] = call(tune, ~tune, pen)
    return p, pen


def _table(games: list[G], feats: list, market: str):
    """Games with this market priced: (games, signals, home/over result, market log-odds, season)."""
    use, x, y, base = [], [], [], []
    for g, f in zip(games, feats):
        if f is None or market not in f:
            continue
        prices = {"winner": g.ml, "spread": g.spread_odds, "total": g.total_odds}[market]
        if None in prices.values() or (market == "spread" and g.spread is None):
            continue
        first = "over" if market == "total" else "home"
        edge = {"winner": g.margin, "spread": g.margin + (g.spread or 0), "total": g.hs + g.as_ - (g.total or 0)}[market]
        use.append(g)
        x.append(f[market])
        y.append(1.0 if edge > 0 else 0.0 if edge < 0 else 0.5)
        base.append(_logit(no_vig(prices)[first]))
    return use, np.array(x, float), np.array(y), np.array(base), np.array([g.season for g in use])


def bets(g: G, market: str, p: float) -> list[tuple[str, float, float, float]]:
    """(kind, closing price, result, the model's edge) for both sides of this market."""
    out = []
    if market == "total":
        made = [(b, p if b[0] == "over" else 1 - p) for b in total_bets(g)]
    else:
        made = [(b, q) for s, q in (("home", p), ("away", 1 - p)) for b in side_bets(g, s)
                if (b[0] == "spread") == (market == "spread")]
    for (kind, price, res), q in made:
        out.append((kind, price, res, q * (1 + (price / 100 if price > 0 else 100 / -price)) - 1))
    return out


def _tally(use: list[G], market: str, p: np.ndarray) -> dict:
    recs: dict = {}
    for g, q in zip(use, p):
        arm = "blind" if g.season > TUNE_LAST else "in_sample"
        for kind, price, res, ev in bets(g, market, float(q)):
            for e in EDGES:
                if ev >= e:
                    recs.setdefault((kind, e), {"in_sample": Record(), "blind": Record()})[arm].add(price, res)
    return recs


def study(games: list[G], sport: str, n_random: int = 20, seed: int = 90, altitude: bool = True) -> dict:
    feats = [f if altitude or not high(g) else None for g, f in zip(games, rows(games, sport))]
    out: dict = {"rows": [], "fits": [], "fakes": []}
    for market in MARKETS:
        if market == "spread" and sport not in SPREAD_SPORTS:
            continue
        use, x, y, base, season = _table(games, feats, market)
        if len(set(season[season <= TUNE_LAST])) < 2 or not (season > TUNE_LAST).any():
            continue
        p, pen = read(x, y, base, season)
        b = (season > TUNE_LAST) & (y != 0.5)
        out["fits"].append({"sport": sport, "market": market, "games": len(use), "penalty": pen,
                            "blind_games": int(b.sum()), "market_loss": round(log_loss(_sigmoid(base[b]), y[b]), 5),
                            "stack_loss": round(log_loss(p[b], y[b]), 5)})
        for (kind, e), r in sorted(_tally(use, market, p).items()):
            z = z_blind(r)
            out["rows"].append({"study": STUDY, "sport": sport, "variant": f"{kind}: model edge {e:.0%}+",
                                "verdict": verdict(r), "z_blind": None if z is None else round(z, 2),
                                **{a: r[a].to_dict() for a in r}})
        rng = np.random.default_rng([seed, SPORTS.index(sport), MARKETS.index(market)])
        for _ in range(n_random):
            mix = np.arange(len(use))
            for s in set(season):
                at = np.flatnonzero(season == s)
                mix[at] = rng.permutation(at)
            fake, _ = read(x[mix], y, base, season, pen)
            out["fakes"] += [verdict(r) for r in _tally(use, market, fake).values() if r["blind"].bets >= PROVEN_BETS]
    return out


def _one(job: tuple) -> dict:
    folder, sport, n_random, altitude = job
    return study(load(folder, sport), sport, n_random, altitude=altitude)


def run(lines_dir: Path, sports=SPORTS, random_n: int = 20, workers: int = 1, altitude: bool = True) -> dict:
    jobs = [(Path(lines_dir) / s, s, random_n, altitude) for s in sports if any((Path(lines_dir) / s).glob("*.csv.gz"))]
    if workers > 1:
        with ProcessPoolExecutor(workers) as pool:
            done = list(pool.map(_one, jobs))
    else:
        done = [_one(j) for j in jobs]
    fakes = [v for d in done for v in d["fakes"]]
    return {"rows": [r for d in done for r in d["rows"]], "fits": [f for d in done for f in d["fits"]],
            "control": {"spots": len(fakes), "proven": sum(1 for v in fakes if v), "strong": fakes.count("STRONG")}}


def report(res: dict) -> str:
    def cell(d: dict) -> str:
        return f"{d['bets']:5} {d['flat_roi'] or 0:+6.1%} (±{d['se'] or 0:.1%})"

    lines = [f"{f['sport']:6}{f['market']:8}{f['blind_games']:6} blind games, penalty {f['penalty']:<8g} log loss: close "
             f"{f['market_loss']:.5f}, stacked {f['stack_loss']:.5f} ({f['stack_loss'] - f['market_loss']:+.5f})"
             for f in res["fits"]]
    lines += [f"{r['sport']:6}{r['variant']:36} tune {cell(r['in_sample'])}  blind {cell(r['blind'])}  "
              f"z {r['z_blind']} {r['verdict']}" for r in res["rows"]]
    c, big = res["control"], sum(r["blind"]["bets"] >= PROVEN_BETS for r in res["rows"])
    luck = big * c["proven"] / c["spots"] if c["spots"] else 0
    return "\n".join(lines + [f"{sum(bool(r['verdict']) for r in res['rows'])} of {len(res['rows'])} passed ({big} had "
                              f"{PROVEN_BETS}+ blind bets). Shuffled signals: {c['proven']}/{c['spots']} pass "
                              f"({c['strong']} strong), so luck alone gives ~{luck:.1f}"])


if __name__ == "__main__":
    print(report(run(Path("data/lines/espn"), workers=4)))
    print("\nCollege hoops without the games at altitude:")
    print(report(run(Path("data/lines/espn"), sports=("ncaab",), altitude=False)))
