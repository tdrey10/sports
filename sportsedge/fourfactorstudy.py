"""Basketball four factors matchups: does the market miss HOW a team wins? (study of 2026-12-18)

Idea: Dean Oliver's four factors (shooting, turnovers, offensive rebounding, getting to the free
throw line) explain most of a basketball team's results. Closing prices lean on margins, records
and names; if they miss a team that wins the possession battles (forces turnovers, owns the glass)
or shoots better than its record shows, the side that is better on the four factors should beat
its price, and a dog that is better on them should win more than its price says.
Never tested before (shooting LUCK, pace, three-point reliance and defense style were; the four
factors as a matchup never were).
Per side, from its EARLIER boxed games this season (8+ needed), both ends of the floor:
  shooting   = eFG% for - eFG% against           (eFG = (FGM + 0.5 * 3PM) / FGA)
  turnovers  = TOV% forced - TOV% committed      (TOV% = TOV / possessions)
  rebounding = OREB% for - OREB% against         (OREB% = OREB / (OREB + opponent DREB))
  free throws= FT rate for - FT rate against     (FT rate = FTM / FGA)
Composite = Oliver's weights 0.40 / 0.25 / 0.20 / 0.15 on each factor divided by its tuning-season
spread (so the weights mean what they say). Matchup gap = side minus opponent.
Cuts fixed up front, never tuned: top / bottom 20% of tuning-season gap values.
Spots for the bet side (+100..+220 dog ML, -170..-120 lock-price favorite ML, spread side):
  - better / worse on the composite (top / bottom 20% gap);
  - big edge in each single factor (top 20% gap): shooting, turnovers, rebounding, free throws;
  - dog ML only: the dog is better on the composite at all (gap > 0), i.e. the stats like the dog
    and the price doesn't.
Data: ESPN box scores (data/boxscores/nba, ncaab: 2024-25 season on) joined by game id to ESPN
closing lines (data/lines/espn). Tune on the 2024 season, blind on 2025 and 2026.
Luck control: random tenths of all bets per sport through the same bar.
"""

from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from pathlib import Path

from .linestudies import load, verdict
from .nflhist import Record
from .spotlightstudy import bets

STUDY = "76 basketball four factors matchups"
SPORTS = ("nba", "ncaab")
TUNE_SEASON = 2024
MIN_GAMES = 8
CUT = 0.2
FACTORS = ("shooting", "turnovers", "rebounding", "free throws")
WEIGHTS = {"shooting": 0.40, "turnovers": 0.25, "rebounding": 0.20, "free throws": 0.15}
_NEED = ("fga", "fgm", "tpm", "ftm", "fta", "oreb", "dreb", "tov")


def possessions(t: dict) -> float:
    return t["fga"] - t["oreb"] + t["tov"] + 0.44 * t["fta"]


def load_box(folder: Path) -> dict:
    box = {}
    for f in sorted(Path(folder).glob("*.json")):
        box.update(json.loads(f.read_text()))
    # Every input must be a number, the game must have real possessions and shots, and each
    # side needs a rebound to rebound (OREB + opponent DREB > 0).
    return {k: v for k, v in box.items()
            if all(isinstance((v.get(s) or {}).get(x), (int, float)) for s in ("home", "away") for x in _NEED)
            and all(possessions(v[s]) > 20 and v[s]["fga"] > 0 for s in ("home", "away"))
            and all(v[s]["oreb"] + v[o]["dreb"] > 0 for s, o in (("home", "away"), ("away", "home")))}


def game_factors(own: dict, opp: dict) -> dict:
    """One team's four factors in one game (its offense only)."""
    return {"efg": (own["fgm"] + 0.5 * own["tpm"]) / own["fga"],
            "tov": own["tov"] / possessions(own),
            "orb": own["oreb"] / (own["oreb"] + opp["dreb"]),
            "ftr": own["ftm"] / own["fga"]}


def profile(hist: list[tuple[dict, dict]]) -> dict:
    """Season-to-date factor differentials from (own offense, opponent offense) per game."""
    n = len(hist)
    avg = lambda side, k: sum(h[side][k] for h in hist) / n  # noqa: E731
    return {"shooting": avg(0, "efg") - avg(1, "efg"),
            "turnovers": avg(1, "tov") - avg(0, "tov"),
            "rebounding": avg(0, "orb") - avg(1, "orb"),
            "free throws": avg(0, "ftr") - avg(1, "ftr")}


def features(games, box) -> dict:
    """gid -> {side: factor profile from EARLIER boxed games this season (None under MIN_GAMES)}."""
    hist: dict = defaultdict(list)
    season_of: dict = {}
    out = {}
    for g in sorted(games, key=lambda x: (x.start, x.gid)):
        feat = {}
        for side, team in (("home", g.home), ("away", g.away)):
            if season_of.get(team) != g.season:
                hist[team] = []
                season_of[team] = g.season
            h = hist[team]
            feat[side] = profile(h) if len(h) >= MIN_GAMES else None
        out[g.gid] = feat
        b = box.get(g.gid)
        if b:  # this game counts only for LATER games
            fh, fa = game_factors(b["home"], b["away"]), game_factors(b["away"], b["home"])
            hist[g.home].append((fh, fa))
            hist[g.away].append((fa, fh))
    return out


def _q(vals, q):
    vals = sorted(vals)
    return vals[min(len(vals) - 1, max(0, int(q * len(vals))))] if vals else 0.0


def scales(games, feats) -> dict:
    """Tuning-season spread of each factor differential across sides (for the composite)."""
    out = {}
    for k in FACTORS:
        vals = [f[s][k] for g in games if g.season <= TUNE_SEASON
                for f in [feats.get(g.gid, {})] for s in ("home", "away") if f.get(s)]
        if len(vals) < 2:
            out[k] = 1.0
            continue
        m = sum(vals) / len(vals)
        sd = math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1))
        out[k] = sd if sd > 0 else 1.0
    return out


def composite(p: dict, sc: dict) -> float:
    return sum(WEIGHTS[k] * p[k] / sc[k] for k in FACTORS)


def gaps(feat: dict, sc: dict) -> dict | None:
    """Home-minus-away gaps per factor and on the composite (None if a side is short of games)."""
    h, a = feat.get("home"), feat.get("away")
    if not h or not a:
        return None
    out = {k: h[k] - a[k] for k in FACTORS}
    out["composite"] = composite(h, sc) - composite(a, sc)
    return out


def cutoffs(games, feats, sc) -> dict:
    """Top / bottom 20% of tuning-season gaps, from both sides' point of view (symmetric)."""
    cut = {}
    for k in (*FACTORS, "composite"):
        vals = []
        for g in games:
            if g.season > TUNE_SEASON:
                continue
            gp = gaps(feats.get(g.gid, {}), sc)
            if gp:
                vals += [gp[k], -gp[k]]
        cut[k] = {"lo": _q(vals, CUT), "hi": _q(vals, 1 - CUT)}
    return cut


def spots_for(g, feat: dict, sc: dict, cut: dict) -> tuple[list, list]:
    spots, every = [], []
    gp = gaps(feat, sc)
    for side in ("home", "away"):
        sign = 1 if side == "home" else -1
        for kind, price, res in bets(g, side):
            every.append((price, res))
            if gp is None:
                continue
            c = sign * gp["composite"]
            if c >= cut["composite"]["hi"]:
                spots.append((f"{kind}: better on four factors", price, res))
            elif c <= cut["composite"]["lo"]:
                spots.append((f"{kind}: worse on four factors", price, res))
            for k in FACTORS:
                if sign * gp[k] >= cut[k]["hi"]:
                    spots.append((f"{kind}: big {k} edge", price, res))
            if kind == "dog ML" and c > 0:
                spots.append(("dog ML: dog better on four factors at all", price, res))
    return spots, every


def study(games, box, sport, recs, control, n_random=100, seed=76) -> None:
    games = [g for g in games if g.season >= TUNE_SEASON]
    feats = features(games, box)
    sc = scales(games, feats)
    cut = cutoffs(games, feats, sc)
    rng = random.Random(f"{seed}:{sport}")

    def put(book, key, season, price, res):
        arm = "blind" if season > TUNE_SEASON else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for g in sorted(games, key=lambda x: (x.start, x.gid)):
        spots, every = spots_for(g, feats.get(g.gid, {}), sc, cut)
        for k in range(n_random):
            if rng.random() < 0.1:
                for price, res in every:
                    put(control, (sport, k), g.season, price, res)
        for variant, price, res in spots:
            put(recs, (sport, variant), g.season, price, res)


def run(lines_dir: Path, box_dir: Path, sports=SPORTS, random_n: int = 100) -> dict:
    recs: dict = {}
    control: dict = {}
    for sport in sports:
        folder = Path(lines_dir) / sport
        if not any(folder.glob("*.csv.gz")):
            continue
        study(load(folder, sport), load_box(Path(box_dir) / sport), sport, recs, control, random_n)
    rows = [{"study": STUDY, "sport": k[0], "variant": k[1], "verdict": verdict(r, k[1]),
             **{a: r[a].to_dict() for a in r}} for k, r in sorted(recs.items())]
    fakes = [verdict(r) for r in control.values()]
    return {"rows": rows, "control": {"spots": len(fakes), "proven": sum(1 for x in fakes if x),
                                      "strong": fakes.count("STRONG")}}
