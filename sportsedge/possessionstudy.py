"""Hockey possession: does the market under-price a team that controls the puck? (study of 2026-12-14)

Idea: in hockey, shot share (a team's shots / both teams' shots) predicts future results better
than goals do, and faceoff wins mean starting with the puck. If prices lean on goals and
records, a team that out-shoots its opponents but hasn't been finishing (or a dog that wins
the faceoff battle) should win more often than its price says, and a favorite getting
out-shot should win less often. The PDO study (2026-11-28) tested the luck side (goals vs
shots); this tests the skill side (shot and faceoff share), which was never tested.
Per side, from its last WINDOW earlier boxed games this season (MIN_GAMES+ needed):
  - shot share = own shots / (own + opponents' shots);
  - faceoff share = own faceoff wins / (own + opponents' faceoff wins).
Cuts: top / bottom 20% of tuning-season values (fixed up front, never tuned).
Spots for the bet side, +100..+220 dog ML and -170..-120 favorite ML (the shared bet helper
prices no puck lines):
  - high / low shot share; high / low faceoff share;
  - "possession dog": a dog whose shot share beats the favorite's by GAP+ points
    (and the favorite's side of the same game).
Totals are not tested: shot share is relative, so two high-share teams meeting is a wash.
All at the real closing price. Data: data/boxscores/nhl (2024-25 on, ESPN: shots and faceoff
wins) joined by ESPN game id to data/lines/espn/nhl. Tune on 2024, blind on 2025 and 2026.
Luck control: random tenths of all bets through the same bar.
"""

from __future__ import annotations

import json
import random
from collections import defaultdict, deque
from pathlib import Path

from .linestudies import load, verdict
from .nflhist import Record
from .spotlightstudy import bets

STUDY = "72 hockey possession (shot and faceoff share)"
SPORTS = ("nhl",)
TUNE_SEASON = 2024
WINDOW, MIN_GAMES = 10, 5
CUT = 0.2
GAP = 0.04  # possession dog: dog's shot share 4+ points above the favorite's (fixed up front)
KINDS = ("shot", "faceoff")
_KEY = {"shot": "shots", "faceoff": "fow"}


def load_box(folder: Path) -> dict:
    box = {}
    for f in sorted(Path(folder).glob("*.json")):
        box.update(json.loads(f.read_text()))
    return {k: v for k, v in box.items()
            if all(isinstance((v.get(s) or {}).get(x), (int, float)) for s in ("home", "away") for x in ("shots", "fow"))
            and v["home"]["shots"] + v["away"]["shots"] > 0 and v["home"]["fow"] + v["away"]["fow"] > 0}


def share(b: dict, side: str, kind: str) -> float:
    k = _KEY[kind]
    other = "away" if side == "home" else "home"
    return b[side][k] / (b[side][k] + b[other][k])


def features(games, box) -> dict:
    """gid -> {side: {kind: average share over the team's last WINDOW boxed games BEFORE this one}
    or None under MIN_GAMES}. Resets each season."""
    hist: dict = defaultdict(lambda: deque(maxlen=WINDOW))
    season_of: dict = {}
    out = {}
    for g in sorted(games, key=lambda x: (x.start, x.gid)):
        feat = {}
        for side, team in (("home", g.home), ("away", g.away)):
            if season_of.get(team) != g.season:
                hist[team].clear()
                season_of[team] = g.season
            h = list(hist[team])
            feat[side] = ({k: sum(x[k] for x in h) / len(h) for k in KINDS} if len(h) >= MIN_GAMES else None)
        out[g.gid] = feat
        b = box.get(g.gid)
        if b:  # this game's own box score counts only for LATER games
            hist[g.home].append({k: share(b, "home", k) for k in KINDS})
            hist[g.away].append({k: share(b, "away", k) for k in KINDS})
    return out


def _q(vals, q):
    vals = sorted(vals)
    return vals[min(len(vals) - 1, max(0, int(q * len(vals))))] if vals else 0.5


def cutoffs(games, feats) -> dict:
    vals = {k: [] for k in KINDS}
    for g in games:
        if g.season > TUNE_SEASON:
            continue
        for s in ("home", "away"):
            f = feats.get(g.gid, {}).get(s)
            if f:
                for k in KINDS:
                    vals[k].append(f[k])
    return {k: (_q(v, CUT), _q(v, 1 - CUT)) for k, v in vals.items()}


def spots_for(g, feat: dict, cut: dict) -> tuple[list, list]:
    spots, every = [], []
    for side, other in (("home", "away"), ("away", "home")):
        f, fo = feat.get(side), feat.get(other)
        for kind, price, res in bets(g, side):
            every.append((price, res))
            if not f:
                continue
            for k in KINDS:
                lo, hi = cut[k]
                if f[k] >= hi:
                    spots.append((f"{kind}: high {k} share", price, res))
                elif f[k] <= lo:
                    spots.append((f"{kind}: low {k} share", price, res))
            if fo and kind == "dog ML" and f["shot"] - fo["shot"] >= GAP:
                spots.append(("dog ML: possession dog (out-shoots the favorite)", price, res))
            if fo and price is not None and price < 0 and fo["shot"] - f["shot"] >= GAP \
                    and g.ml.get(other) is not None and 100 <= g.ml[other] <= 220 and kind != "spread side":
                spots.append(("fav ML: vs a possession dog", price, res))
    return spots, every


def study(games, box, sport, recs, control, n_random=100, seed=72) -> None:
    games = [g for g in games if g.season >= TUNE_SEASON]
    feats = features(games, box)
    cut = cutoffs(games, feats)
    rng = random.Random(f"{seed}:{sport}")

    def put(book, key, season, price, res):
        arm = "blind" if season > TUNE_SEASON else "in_sample"
        book.setdefault(key, {"in_sample": Record(), "blind": Record()})[arm].add(price, res)

    for g in sorted(games, key=lambda x: (x.start, x.gid)):
        spots, every = spots_for(g, feats.get(g.gid, {}), cut)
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


def report(res: dict) -> str:
    lines = [f"Hockey possession (blind 2025+): {len(res['rows'])} variants, "
             f"luck control {res['control']['proven']} of {res['control']['spots']} random spots passed"]
    for r in res["rows"]:
        b, t = r["blind"], r["in_sample"]
        lines.append(f"  {r['variant']:<52} tune {t['bets']:>4} {t['flat_roi'] or 0:+.1%}  "
                     f"blind {b['bets']:>4} {b['flat_roi'] or 0:+.1%} (se {b['se'] or 0:.1%})  {r['verdict']}")
    return "\n".join(lines)
